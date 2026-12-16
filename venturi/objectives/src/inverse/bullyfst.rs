//! Bully <-> Mario speed transfer ("bully battery", final speed transfer).
//!
//! A port of `transfer_bully_speed` / `init_bully_collision_data`
//! (`mario_step.c`) and `bully_knock_back_mario` / `push_mario_out_of_object`
//! (`interaction.c`), plus the same-frame clamp of
//! `common_ground_knockback_action` (`mario_actions_moving.c`):
//!
//! * the components along the centre line are **exchanged**: Mario receives
//!   `radius * 3 / 53` of the bully's, the bully `53 / radius` of Mario's;
//!   the product is 3 for every bully size ([`BATTERY_GAIN`]);
//! * the knockback action runs in the same `execute_mario_action` call as the
//!   interaction, so a grounded Mario is clamped to `+-32` and scaled by 0.9
//!   before the frame ends; an airborne one is reset to `-+16`.
//!
//! [`bind`] is the zero-A receiver bound from an atlas as
//! `Inverse::EnemyLure` + `Contact { mode: Launch }` on a bully: stand on the
//! line from the bully to the launch target and take its charge.
use super::solver;
use obrrt_core::{
    ButtonConstraints, Eta, GamePad, Mem, Obj, ObjId, Objective, PadPolicy, St, frames_for,
    target::{BoundDirective, Point},
};

pub const SMALL_BULLY_RADIUS: f32 = 73.;
pub const BIG_BULLY_RADIUS: f32 = 115.;
/// Mario's hitbox radius (`bhvMario`).
pub const MARIO_RADIUS: f32 = 37.;
/// `push_mario_out_of_object(m, o, 5.0f)`.
pub const PUSH_PADDING: f32 = 5.;
/// Mario -> bully -> Mario multiplies the centre-line speed by this.
pub const BATTERY_GAIN: f32 = 3.;
/// `common_ground_knockback_action` clamp and `apply_landing_accel` factor.
pub const KB_CLAMP: f32 = 32.;
pub const KB_FRICTION: f32 = 0.9;
/// `common_air_knockback_step` overwrites the speed with this magnitude.
pub const AIR_KB_SPEED: f32 = 16.;
/// `bully_act_chase_mario`: small bully run speed and `oFriction`.
pub const SMALL_CHASE_SPEED: f32 = 20.;
pub const SMALL_FRICTION: f32 = 0.91;
pub const BULLY_ACT_CHASE: i32 = 1;
pub const BULLY_ACT_KNOCKBACK: i32 = 2;

pub const SOFT_BACKWARD_GROUND_KB: u32 = 0x0002_0464;
pub const SOFT_FORWARD_GROUND_KB: u32 = 0x0002_0465;
pub const BACKWARD_AIR_KB: u32 = 0x0102_08b0;
pub const FORWARD_AIR_KB: u32 = 0x0102_08b1;

const RAD: f32 = std::f32::consts::TAU / 65536.;

// --- OOB Bully Battery constants (v17 physics) ---

/// `bully.inc.c:226-230`: `BULLY_ACT_LAVA_DEATH` action code.
pub const BULLY_ACT_LAVA_DEATH: i32 = 100;

/// `oPosY` threshold below which `find_floor` returns `NULL` on the BitFS
/// lava sheet (`y = -3071`), activating zero-gravity/zero-friction OOB mode.
/// Equals `LAVA_Y - 79` (the `78u + 1` snap cutoff from `find_floor`).
pub const OOB_FLOOR_NULL_Y: f32 = -3150.0;

/// BitFS lower lava sheet Y (`collision.inc.c` tris 0-1, spans all XZ).
pub const BITFS_LAVA_Y: f32 = -3071.0;

/// Maximum hitbox top of an OOB bully: `OOB_FLOOR_NULL_Y + sSmallBullyHitbox.height`.
/// `sSmallBullyHitbox.height = 123.0` from `bully.inc.c`.
pub const OOB_BULLY_HITBOX_TOP: f32 = -3150.0 + 123.0;

/// Minimum Mario Y for `GROUND_STEP_LEFT_GROUND` over lava: `-3071 + 100 = -2971`.
pub const SQUISH_LEFT_GROUND_MIN_Y: f32 = -3071.0 + 100.0;

/// The 56u vertical extraction gap: `SQUISH_LEFT_GROUND_MIN_Y - OOB_BULLY_HITBOX_TOP`.
pub const OOB_EXTRACTION_GAP: f32 = -2971.0 - (-3027.0);

/// `transfer_bully_speed` preserves 100% of perpendicular velocity component.
/// For non-attack walking bumps at speed `v_m`, the Mario-to-bully ratio is
/// `53/73 = 0.7260...` for small bullies; Pythagorean addition gives
/// `V_new = sqrt(V_old^2 + (0.726 * v_m)^2)`.
pub const PERPENDICULAR_RATIO: f32 = 53.0 / 73.0;

/// OOB punch activation speed: `3392/73 ≈ 46.466 u/f`.
pub const OOB_ACTIVATE_FV: f32 = 3392.0 / 73.0;

/// BitFS upper deck Y (static geometry).
pub const UPPER_DECK_Y: f32 = -1279.0;

/// `bullyToMarioRatio`.
pub fn bully_to_mario(radius: f32) -> f32 {
    radius * 3. / 53.
}

/// `marioToBullyRatio`.
pub fn mario_to_bully(radius: f32) -> f32 {
    53. / radius
}

/// The speed a bully stores between its updates while running at `chase`:
/// `object_step` applies `oFriction` before moving it.
pub fn charge_speed(chase: f32, friction: f32) -> f32 {
    chase * friction
}

/// Mario's raw speed from a head-on small-bully charge (75.20).
pub fn full_charge_fst() -> f32 {
    charge_speed(SMALL_CHASE_SPEED, SMALL_FRICTION) * bully_to_mario(SMALL_BULLY_RADIUS)
}

/// Complete Mario -> bully -> Mario round trips that take a centre-line
/// speed `from` to at least `to`, were nothing lost between them.
pub fn round_trips(from: f32, to: f32) -> u32 {
    if from <= 0. || to <= from {
        return 0;
    }
    ((to / from).ln() / BATTERY_GAIN.ln()).ceil() as u32
}

fn sins(yaw: i16) -> f32 {
    (f32::from((yaw as u16) >> 4) * 16. * RAD).sin()
}

fn coss(yaw: i16) -> f32 {
    (f32::from((yaw as u16) >> 4) * 16. * RAD).cos()
}

/// `struct BullyCollisionData` in the XZ plane.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Body {
    pub pos: [f32; 2],
    pub vel: [f32; 2],
    pub conv: f32,
}

impl Body {
    /// `init_bully_collision_data`.
    pub fn new(pos: [f32; 2], mut forward_vel: f32, mut yaw: i16, conv: f32) -> Self {
        if forward_vel < 0. {
            forward_vel = -forward_vel;
            yaw = yaw.wrapping_add(i16::MIN);
        }
        Body { pos, vel: [forward_vel * sins(yaw), forward_vel * coss(yaw)], conv }
    }

    pub fn speed(&self) -> f32 {
        self.vel[0].hypot(self.vel[1])
    }
}

/// `transfer_bully_speed(a, b)`: kill each body's speed along the centre line
/// and hand it, scaled by the receiver's ratio, to the other.
pub fn transfer(a: &mut Body, b: &mut Body) {
    let (rx, rz) = (b.pos[0] - a.pos[0], b.pos[1] - a.pos[1]);
    let rr = rx * rx + rz * rz;
    let pa = (rx * a.vel[0] + rz * a.vel[1]) / rr;
    let pb = (-rx * b.vel[0] - rz * b.vel[1]) / rr;
    b.vel[0] += b.conv * pa * rx - pb * -rx;
    b.vel[1] += b.conv * pa * rz - pb * -rz;
    a.vel[0] += -pa * rx + a.conv * pb * -rx;
    a.vel[1] += -pa * rz + a.conv * pb * -rz;
}

/// `push_mario_out_of_object` without the wall and floor queries.
pub fn push_out(mario: [f32; 2], face_yaw: i16, bully: [f32; 2], radius: f32) -> [f32; 2] {
    let min = radius + MARIO_RADIUS + PUSH_PADDING;
    let (dx, dz) = (mario[0] - bully[0], mario[1] - bully[1]);
    let d = dx.hypot(dz);
    if d >= min {
        return mario;
    }
    let yaw = if d == 0. { face_yaw } else { solver::angle(dx, dz) };
    [bully[0] + min * sins(yaw), bully[1] + min * coss(yaw)]
}

/// The state `bully_knock_back_mario` leaves behind.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Hit {
    /// Mario after the push-out.
    pub mario_pos: [f32; 2],
    /// Signed `forwardVel` before any knockback action runs.
    pub raw_fv: f32,
    pub mario_yaw: i16,
    /// `ACT_*_BACKWARD_*_KB` (the transfer turned Mario by more than 90 degrees).
    pub backward: bool,
    pub bully_fv: f32,
    pub bully_yaw: i16,
}

impl Hit {
    /// `forwardVel` once the same-frame knockback action has run.
    pub fn frame_fv(&self, airborne: bool) -> f32 {
        if airborne {
            return if self.backward { -AIR_KB_SPEED } else { AIR_KB_SPEED };
        }
        let fv = self.raw_fv.clamp(-KB_CLAMP, KB_CLAMP) * KB_FRICTION;
        if fv * fv < 1. { 0. } else { fv }
    }

    /// Mario's XZ at the end of the hit frame on level, unobstructed ground.
    /// `apply_landing_accel` copies the clamped speed into `vel` before it
    /// applies the 0.9 factor, so the step itself is not yet slowed.
    pub fn frame_pos(&self) -> [f32; 2] {
        let fv = self.raw_fv.clamp(-KB_CLAMP, KB_CLAMP);
        [self.mario_pos[0] + fv * sins(self.mario_yaw), self.mario_pos[1] + fv * coss(self.mario_yaw)]
    }

    /// What the same-frame clamp discards.
    pub fn clamped_away(&self) -> f32 {
        (self.raw_fv.abs() - KB_CLAMP).max(0.)
    }
}

/// `interact_bully`'s non-attack branch: push-out, then
/// `bully_knock_back_mario`. Yaws are `faceAngle[1]` and `oMoveAngleYaw`.
pub fn knock_back(
    mario_pos: [f32; 2],
    mario_fv: f32,
    mario_yaw: i16,
    bully_pos: [f32; 2],
    bully_fv: f32,
    bully_yaw: i16,
    radius: f32,
) -> Hit {
    let mario_pos = push_out(mario_pos, mario_yaw, bully_pos, radius);
    let mut m = Body::new(mario_pos, mario_fv, mario_yaw, bully_to_mario(radius));
    let mut b = Body::new(bully_pos, bully_fv, bully_yaw, mario_to_bully(radius));
    if mario_fv != 0. {
        transfer(&mut m, &mut b);
    } else {
        transfer(&mut b, &mut m);
    }
    let new_yaw = solver::angle(m.vel[0], m.vel[1]);
    let dyaw = new_yaw.wrapping_sub(mario_yaw);
    let backward = !(-0x4000..=0x4000).contains(&dyaw);
    Hit {
        mario_pos,
        raw_fv: if backward { -m.speed() } else { m.speed() },
        mario_yaw: if backward { new_yaw.wrapping_add(i16::MIN) } else { new_yaw },
        backward,
        bully_fv: b.speed(),
        bully_yaw: solver::angle(b.vel[0], b.vel[1]),
    }
}


/// **Steep-ceiling squish cancel speed preservation (v17 physics).**
///
/// When a bully hit and `INPUT_SQUISHED` land on the same frame,
/// `check_common_moving_cancels` intercepts `INPUT_SQUISHED` before the
/// knockback action's `forwardVel` clamp runs. `act_squished`'s steep-ceiling
/// exit (`ceil->normal.y > -0.5`) sets `vel = 10 * surfAngle` and calls
/// `perform_ground_step`. If `GROUND_STEP_LEFT_GROUND`, Mario transitions to
/// `ACT_IDLE` with `forwardVel` still holding the **raw, unclamped** transfer
/// value (e.g. 75.2 u/f from a full charge).
///
/// Requirements for a live zero-A squish-cancel FST from v16 (`f=6000`):
/// 1. Mario and bully under a pyramid underside ceiling with `ny > -0.5`
///    (`|raw nx| ∈ [0.263..0.40]`, `dy ∈ [101..142]`, `dx ∈ [114..139]`)
/// 2. The bully charges into Mario on the SAME frame the ceiling squishes him
/// 3. The steep-ceiling push leaves the ground → ACT_IDLE with unclamped speed
///
/// The unclamped 75.2 u/f is not enough for a PU jump (needs ~262,144 u/f).
/// Height is the missing link: the release puts Mario in freefall at y ≈ -2970,
/// with lava at y = -3071 reachable in ~8 ticks. No tested launch connects
/// the unclamped speed to the Upper Deck (y = -1279).
pub const SQUISH_CANCEL_UNCLAMPED_FV: f32 = 75.20;

/// Whether a bully hit's raw transfer would survive the squish-cancel path
/// (the clamp is bypassed when `ACT_SQUISHED` replaces the knockback).
pub fn squish_preserves(hit: &Hit) -> bool {
    hit.raw_fv.abs() > KB_CLAMP
}

/// Whether a bully is in OOB zero-gravity/zero-friction state.
/// True when `BULLY_ACT_LAVA_DEATH` or `BULLY_ACT_KNOCKBACK` with `oPosY <= OOB_FLOOR_NULL_Y`.
pub fn is_oob_battery(o: &Obj) -> bool {
    o.pos[1] <= OOB_FLOOR_NULL_Y
        && matches!(o.action, BULLY_ACT_LAVA_DEATH | BULLY_ACT_KNOCKBACK)
}

/// Whether a bully is sinking toward OOB activation (`BULLY_ACT_LAVA_DEATH`
/// with `oPosY` between lava and the floor-null threshold).
pub fn is_sinking_to_oob(o: &Obj) -> bool {
    o.action == BULLY_ACT_LAVA_DEATH && o.pos[1] > OOB_FLOOR_NULL_Y && o.pos[1] <= BITFS_LAVA_Y
}

/// Pythagorean speed after a perpendicular walking bump adds `v_mario` to an
/// OOB bully's existing `fv`. `transfer_bully_speed` preserves 100% of the
/// tangential (perpendicular) component, so:
/// `V_new = sqrt(V_old^2 + (mario_to_bully_ratio * v_mario)^2)`
pub fn oob_charge_speed(current_fv: f32, v_mario: f32) -> f32 {
    let added = mario_to_bully(SMALL_BULLY_RADIUS) * v_mario;
    (current_fv * current_fv + added * added).sqrt()
}

/// Number of perpendicular walking bumps at `v_mario` u/f needed to grow an
/// OOB bully from `from_fv` to at least `target_fv`.
pub fn oob_bumps_needed(from_fv: f32, target_fv: f32, v_mario: f32) -> u32 {
    if from_fv >= target_fv || v_mario <= 0.0 {
        return 0;
    }
    let ratio = mario_to_bully(SMALL_BULLY_RADIUS) * v_mario;
    let mut fv = from_fv;
    let mut bumps = 0u32;
    while fv < target_fv && bumps < 10000 {
        fv = (fv * fv + ratio * ratio).sqrt();
        bumps += 1;
    }
    bumps
}

/// Logarithmic speed tier for OOB bully battery telemetry (0..=5, <= 6v).
/// Tiers: 0 (<20), 1 (20..50), 2 (50..200), 3 (200..2000), 4 (2000..20000), 5 (>=20000).
pub fn oob_speed_tier(fv: f32) -> u8 {
    let abs_fv = fv.abs();
    if abs_fv < 20.0 { 0 }
    else if abs_fv < 50.0 { 1 }
    else if abs_fv < 200.0 { 2 }
    else if abs_fv < 2000.0 { 3 }
    else if abs_fv < 20000.0 { 4 }
    else { 5 }
}

// --- v18b Extraction & Squish-Bonk-Cancel Re-Bounce constants ---

/// Goldilocks knockback band for safe OOB battery charging (v18 live data).
/// Inside `hit_mfv ∈ [GOLDILOCKS_KB_MIN, GOLDILOCKS_KB_MAX]`, the bully gains
/// ~75-99% of its theoretical Pythagorean speed while Mario glides 250-400u
/// uphill to stop safely near Pyramid 1's center (HP = 0x280, zero lava).
pub const GOLDILOCKS_KB_MIN: f32 = -22.0;
pub const GOLDILOCKS_KB_MAX: f32 = -9.0;

/// v18b live extraction Y: `object_step` snaps Bully 27 from `-3161 -> -3083.35 -> -3071`
/// when Pyramid 1's SE rim dips below the bully's `oPosY + 78` test point.
pub const EXTRACT_BULLY_Y: f32 = -3071.0;

/// Hitbox top of an extracted bully at `y = -3071`: `-3071 + 123 = -2948`.
/// This is `+23u` ABOVE the `-2971` `GROUND_STEP_LEFT_GROUND` squish ceiling.
pub const EXTRACT_HITBOX_TOP: f32 = -3071.0 + 123.0;

/// Steep-ceiling unclamped squish release multiplier (`act_squished` exit path).
/// When a bully hit and `INPUT_SQUISHED` coincide under a steep ceiling
/// (`ny > -0.5`), `perform_ground_step` returns `GROUND_STEP_LEFT_GROUND`,
/// and Mario transitions to `ACT_IDLE` -> `ACT_FREEFALL` with `forwardVel`
/// holding the **unclamped** `4.132 * V` transfer value.
pub const STEEP_SQUISH_RELEASE_FACTOR: f32 = 4.132;

/// Exponential re-bounce multiplier per squish-bonk-cancel cycle.
/// Each cycle: bully at speed `V` squish-releases Mario at `4.132 * V`,
/// Mario bumps bully back at `(53/73) * 4.132 * V = 3.00 * V`.
/// `STEEP_SQUISH_RELEASE_FACTOR * PERPENDICULAR_RATIO = 4.132 * (53/73) ≈ 3.00`.
pub const REBOUNCE_MULTIPLIER: f32 = STEEP_SQUISH_RELEASE_FACTOR * PERPENDICULAR_RATIO;

/// Number of squish-bonk-cancel re-bounce cycles needed to grow a bully from
/// `v0` u/f to at least `target` u/f. Each cycle multiplies by [`REBOUNCE_MULTIPLIER`] (3.00x).
/// From v18's live 61.65 u/f: `61.65 * 3^7 ≈ 134,800 u/f` in just 7 cycles.
pub fn cycles_to_pu_speed(v0: f32, target: f32) -> u32 {
    if v0 <= 0.0 || target <= v0 {
        return 0;
    }
    let mut v = v0;
    let mut cycles = 0u32;
    while v < target && cycles < 100 {
        v *= REBOUNCE_MULTIPLIER;
        cycles += 1;
    }
    cycles
}

/// Speed after `n` squish-bonk-cancel re-bounce cycles starting from `v0`.
pub fn speed_after_rebounces(v0: f32, n: u32) -> f32 {
    let mut v = v0;
    for _ in 0..n {
        v *= REBOUNCE_MULTIPLIER;
    }
    v
}

/// Whether a hit_mfv value falls within the Goldilocks knockback band for
/// safe OOB battery charging on Pyramid 1.
pub fn in_goldilocks_band(hit_mfv: f32) -> bool {
    hit_mfv >= GOLDILOCKS_KB_MIN && hit_mfv <= GOLDILOCKS_KB_MAX
}

/// Legacy PU multiplier (v18): `PU(0, +85)` required `22.3M u/f`.
/// Superseded by [`PU_LIFT_OPTIMAL_MULTIPLIER`] (v20: 18 PUs, `4.7x` cheaper).
pub const PU_LIFT_MIN_MULTIPLIER: u32 = 85;

/// PU speed threshold: minimum bully `oForwardVel` for a quarter-step-aligned
/// PU teleport onto Pyramid 1. `65536 / 4 = 16384` quarter-steps per PU.
pub const PU_SPEED_THRESHOLD: f32 = 65536.0;

// --- v20→v21→v30: PU(0, +24) Corner-Tilt Pyramid Lift (Live JP WASM + RTX 4080 Op 11 verified) ---
//
// v21 used Q-step 4 on PU(0, +36) at `M_fv = 2,359,296` (9 PUs/qstep, +46.27 u/PU).
// v30 proves dry-reachable corner tilt `n = (-0.401, 0.682, -0.612)` delivers
// `+73.56 u/PU` (`y: -2939.4 -> -1173.9`, clearing `-1279` Upper Deck by `+105.1u`)
// at `PU(0, +24)` (`6 PUs/qstep` -> `M_fv = 1,572,864 u/f`, `B_fv = 380,647 u/f`),
// `33.3%` cheaper than v21 and saving an entire `3.000×` re-bounce cycle!

/// PU destination at corner tilt: `PU(0, +24)` clears Upper Deck `-1279` by `+105u`.
pub const PU_LIFT_OPTIMAL_MULTIPLIER: u32 = 24;

/// Live-verified dry-reachable corner-tilt normal (`n = (-0.401, 0.682, -0.612)`).
pub const PU_LIFT_PEAK_TILT: [f32; 3] = [-0.401, 0.682, -0.612];

/// Corner-tilt normal after 2-frame latch (unit normal preserved across 2f fall).
pub const PU_LIFT_2F_LATCH_TILT: [f32; 3] = [-0.391, 0.703, -0.594];

/// Upward displacement per PU at corner tilt (`+1765.44 / 24 = 73.56`).
pub const PU_LIFT_UP_PER_PU: f32 = 73.56;

/// Theoretical peak upward carry per PU at corner tilt.
pub const PU_LIFT_PEAK_UP_PER_PU: f32 = 73.56;

/// Minimum bully `oForwardVel` for zero-OOB-hold Pyramid-Top Pull-Through `3×`
/// (`55.0 -> 163.97 u/f` in 3 dry frames; `65.47 -> 195.33` across 24 pockets).
pub const PULLTHROUGH_CRIT_FV: f32 = 55.0;

/// Live JP WASM Pull-Through 3-frame speed gain (`2.984×` dry on Pyramid 1).
pub const PULLTHROUGH_GAIN: f32 = 2.984;

/// Forward velocity for quarter-step-aligned `PU(0, +N)` teleport.
/// Each quarter-step displaces `fv/4`; to land on `PU +N` at quarter-step 1,
/// `fv/4 = N * 65536`, so `fv = N * 262144`.
pub fn pu_lift_target_speed_for_pus(pus: u32) -> f32 {
    pus as f32 * 262_144.0
}

/// Number of squish-bonk-cancel re-bounce cycles to grow bully speed from
/// `v0` to Q-step 1 `PU(0, +24)` Mario lift (`6,291,456 u/f`).
pub fn cycles_to_pu24_speed(v0: f32) -> u32 {
    let mario_target = pu_lift_target_speed_for_pus(PU_LIFT_OPTIMAL_MULTIPLIER);
    let bully_target = mario_target / bully_to_mario(SMALL_BULLY_RADIUS);
    cycles_to_pu_speed(v0, bully_target)
}

/// Backward-compatible alias.
pub fn cycles_to_pu36_speed(v0: f32) -> u32 {
    cycles_to_pu24_speed(v0)
}

/// Backward-compatible alias.
pub fn cycles_to_pu18_speed(v0: f32) -> u32 {
    cycles_to_pu24_speed(v0)
}

// --- v30: Q-step 4 PU(0, +24) Lift (`M_fv = 1,572,864 u/f`, `B_fv = 380,647 u/f`) ---

/// Q-step 4 (`dy0 = 18.0, vy = -25.0`) lands on `PU(0, +24)` at only
/// `6 PUs/qstep`, or `M_fv = 1,572,864 u/f` (`B_fv = 380,647 u/f`). This is
/// `33.3%` cheaper than v21's `2,359,296` and `3.0×` cheaper than Q-step 2 `4,718,592`.
pub const PU_LIFT_QSTEP4_SPEED: f32 = 1_572_864.0;

/// PUs per quarter-step for Q-step 4 `PU(0, +24)` lift (`6 × 4 = 24`).
pub const PU_LIFT_QSTEP4_PUS_PER_QSTEP: u32 = 6;

/// Bully `oForwardVel` threshold feeding Q-step 4 `PU(0, +24)` (`1,572,864 / 4.132`).
pub const PU_LIFT_QSTEP4_BULLY_FV: f32 = 380_647.0;

/// `mario_actions_cutscene.c:1579`: `act_squished` requires
/// **`-0.5f < ceil->normal.y`** (60°) for the steep-ceiling unclamped exit.
/// NOT `-0.866` (30°) — that was a typo in the v18 geo scanner doc.
pub const STEEP_CEIL_NY_THRESHOLD: f32 = -0.5;

/// Minimum `|nx|` for a pyramid underside to present a steep ceiling
/// (`cny > -0.5`) at the raised East rim (`dx ≈ +218`). `ACT_DIVE` from
/// `(dx = -230, fv = 32.0, nx = -0.50)` crosses uphill to `dx = +218.1`
/// at `nx = -0.340`, well above this threshold.
pub const UPHILL_DIVE_MIN_TILT_NX: f32 = 0.263;

/// PU-friction hazard: at `M_fv/4` ≈ `786,500`, Mario's quarter-step
/// lands on `PU(+12, 0)` floor where `0.91` ground friction kills speed.
pub const PU_FRICTION_HAZARD_FV: f32 = 786_500.0;

/// Bully PU-wrap hazard: `72 × 65536 = 4,718,592`, wrapping the bully
/// onto a floor where `0.91` friction applies.
pub const PU_BULLY_WRAP_FV: f32 = 72.0 * 65536.0;

/// Number of squish-bonk-cancel re-bounce cycles from `v0` to reach
/// Q-step 4 `PU(0, +24)` speed (`1,572,864 u/f`).
pub fn cycles_to_qstep4_pu24(v0: f32) -> u32 {
    let mario_target = PU_LIFT_QSTEP4_SPEED;
    let bully_target = mario_target / bully_to_mario(SMALL_BULLY_RADIUS);
    cycles_to_pu_speed(v0, bully_target)
}

/// Backward-compatible alias for `cycles_to_qstep4_pu24`.
pub fn cycles_to_qstep4_pu36(v0: f32) -> u32 {
    cycles_to_qstep4_pu24(v0)
}

/// Whether a bully's `forwardVel` falls on a PU-aligned friction hazard.
/// Either `M_fv/4` lands on a foreign PU floor, or the bully itself wraps.
pub fn is_pu_friction_hazard(b_fv: f32) -> bool {
    let m_fv = b_fv * bully_to_mario(SMALL_BULLY_RADIUS);
    let quarter = (m_fv / 4.0).abs();
    let pu = quarter / 65536.0;
    let frac = pu - pu.floor();
    let mario_aligned = frac < 0.02 || frac > 0.98;
    let bully_aligned = {
        let bp = b_fv.abs() / 65536.0;
        let bf = bp - bp.floor();
        bf < 0.02 || bf > 0.98
    };
    mario_aligned || bully_aligned
}

// --- v22: Open-Air Stomp-Squish & ACT_FREEFALL_LAND OOB-Hold Re-Bounce ---
//
// Neon #2 proved live in JP WASM (`NEON_BITFS_V19_REBOUNCE_PU18.md` §4.1–4.3):
//   1. `push_mario_out_of_object` teleports Mario 115u horizontally IGNORING
//      ceilHeight, bypassing the `y_M + 160 > ceilHeight` entry barrier.
//   2. The stomp branch (`INT_ATTACK_NOT_FROM_BELOW`) leaves `invincTimer = 0`.
//   3. In ACT_FREEFALL_LAND on Pyramid 1 top, Q-step 1 OOB-cancel holds Mario
//      in place for 2 frames (`invincTimer: 2 -> 1 -> 0`), feeding exact 3.000×
//      back to Bully 27.

/// `push_mario_out_of_object(m, o, 5.0f)` minimum separation after push:
/// `bully_radius + mario_radius + push_padding = 73 + 37 + 5 = 115`.
pub const STOMP_PUSH_DIST: f32 = SMALL_BULLY_RADIUS + MARIO_RADIUS + PUSH_PADDING;

/// Stomp branch (`INT_ATTACK_NOT_FROM_BELOW`): `invincTimer` stays 0.
pub const STOMP_INVINC_TIMER: u32 = 0;

/// Grounded bully hit sets `invincTimer = 2` (2-frame cooldown).
pub const GROUNDED_HIT_INVINC_COOLDOWN: u32 = 2;

/// `ACT_FREEFALL_LAND` (`0x0400_0471`): the ground action on Pyramid 1's
/// top face after the stomp-squish release. Q-step 1 OOB-cancel
/// (`GROUND_STEP_HIT_WALL_STOP_QSTEPS`) holds Mario in place (`d = 4.8u`)
/// for the 2-frame `invincTimer` cooldown, then feeds exact 3.000× back.
pub const ACT_FREEFALL_LAND: u32 = 0x0400_0471;

/// Speed after the ACT_FREEFALL_LAND OOB-hold 2f re-bounce. The chain is:
/// bully at `V` → stomp-squish releases Mario at `4.132 × V` →
/// ACT_FREEFALL_LAND OOB-hold (2f invincTimer cooldown) → grounded
/// re-bounce transfers `(53/73) × 4.132 × V = 3.000 × V` back to bully.
/// Avoids PU-friction hazard speeds (`is_pu_friction_hazard`).
pub fn oob_hold_rebounce_speed(bully_fv: f32) -> f32 {
    bully_fv * REBOUNCE_MULTIPLIER
}

/// Number of stomp-squish → OOB-hold re-bounce cycles from initial bully
/// speed `v0` to reach Q-step 4 `PU(0, +36)` Mario speed (`2,359,296 u/f`).
/// Each cycle multiplies by 3.000×.
pub fn stomp_squish_cycles_to_qstep4(v0: f32) -> u32 {
    let mario_target = PU_LIFT_QSTEP4_SPEED;
    let bully_target = mario_target / bully_to_mario(SMALL_BULLY_RADIUS);
    cycles_to_pu_speed(v0, bully_target)
}

// --- v20: Mirror Pyramid 2 (slot 83) × Track 85 Squish Pockets (DISPROVED v21) ---
//
// v21 correction (`NEON_BITFS_V19_REBOUNCE_PU18.md` DIAG 0B): across all
// dry-reachable `PU(0,0)` tilts, `max(ceil_ny) = -0.8643 <= -0.500` over
// Track 85 (`z = -304`). `act_squished` requires `ceil_ny > -0.5` for the
// unclamped exit, so **zero** steep-ceiling release pockets exist on Track 85.
// The constants below are retained for v20 test backward compatibility only.

/// DISPROVED: Pyramid 2 (`slot 83`) west squish pocket X range (at `Z ≈ -304`).
pub const PYR2_SQUISH_WEST_X: [f32; 2] = [-3032.0, -3000.0];

/// DISPROVED: Pyramid 2 east squish pocket X range.
pub const PYR2_SQUISH_EAST_X: [f32; 2] = [-2720.0, -2688.0];

/// DISPROVED: Track 85 floor height under Pyramid 2 squish pockets.
pub const PYR2_SQUISH_FLOOR_H: f32 = -3066.0;

/// DISPROVED: Track 85 global timer phase for Pyramid 2 squish window.
pub const PYR2_SQUISH_TRACK_PHASE: u32 = 294;

/// DISPROVED: Squish gap range at the pockets.
pub const PYR2_SQUISH_GAP_RANGE: [f32; 2] = [78.5, 106.7];

/// DISPROVED: Z coordinate of Pyramid 2 squish pockets.
pub const PYR2_SQUISH_Z: f32 = -304.0;

/// DISPROVED: Pyramid 1 squish window Track 85 phase.
pub const PYR1_SQUISH_TRACK_PHASE: u32 = 408;

/// Hitbox radius of a live bully (`sSmallBullyHitbox` / `sBigBullyHitbox`).
pub fn bully_radius(o: &Obj) -> f32 {
    if o.bhv_name() == "bhvSmallBully" { SMALL_BULLY_RADIUS } else { BIG_BULLY_RADIUS }
}

/// Whether `s` is the frame a bully hit landed: Mario entered a bully
/// knockback action and the bully restarted its knockback act.
pub fn hit_frame(s: &St, bully: &Obj) -> bool {
    matches!(s.action, SOFT_BACKWARD_GROUND_KB | SOFT_FORWARD_GROUND_KB | BACKWARD_AIR_KB | FORWARD_AIR_KB)
        && bully.action == BULLY_ACT_KNOCKBACK
        && bully.timer == 0
}

/// Distance from the bully's home at which the receiver waits: beyond the
/// 115-unit push-out ring, inside one 21-frame charge (382 units).
const LEASH: f32 = 260.;
/// `bully_act_chase_mario`: `oTimer < 10` turns, `oTimer >= 31` restarts.
const TURN_FRAMES: i32 = 10;
const RUN_END: i32 = 31;
/// End-of-frame speed that only a clamped (raw > 32) transfer leaves.
const CLAMPED_FV: f32 = KB_CLAMP * KB_FRICTION - 0.5;

#[derive(Clone, Copy)]
struct BullyTarget {
    kind: &'static str,
    slot: u16,
    id: ObjId,
    toward: Point,
    weight: f64,
}

/// Bind the receiver for `Contact { slot, behavior, mode: Launch, pos }` on a
/// bully: `pos` is the point Mario should be launched toward.
pub(super) fn bind(s: &St, b: &BoundDirective, slot: u16, behavior: &str, toward: Point) -> Option<Box<dyn Objective>> {
    if !s.controllable() || s.holding {
        return None;
    }
    let o = s.objects().iter().find(|o| o.slot == slot && o.bhv_name() == behavior)?;
    // bully_act_chase_mario gives up once Mario is 1000 units from its home.
    if o.action >= 100 || s.hdist([o.home[0], s.pos[1], o.home[2]]) > 1000. || (s.pos[1] - o.pos[1]).abs() > 300. {
        return None;
    }
    Some(Box::new(BullyTarget { kind: b.kind.name(), slot, id: o.id, toward, weight: b.weight }))
}

impl BullyTarget {
    fn live<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        s.objects().iter().find(|o| o.slot == self.slot && o.id == self.id && o.action < 100)
    }

    /// Where to wait, and whether a charge worth taking is already inbound.
    ///
    /// The wait point is `LEASH` from the bully's home on the target side.
    /// `bully_act_chase_mario` only runs while Mario is within 1000 units of
    /// that home, turning toward him for 10 frames at 3 u/f and then running
    /// 21 frames at a locked yaw, so a Mario standing on the target-side rim
    /// is charged from the home side and launched toward the target.
    fn stand(&self, s: &St, o: &Obj) -> ([f32; 2], bool) {
        let (dx, dz) = (self.toward[0] - o.home[0], self.toward[2] - o.home[2]);
        let d = dx.hypot(dz).max(1.);
        let p = [o.home[0] + LEASH * dx / d, o.home[2] + LEASH * dz / d];
        let mut incoming = false;
        if o.action == BULLY_ACT_CHASE && o.timer >= TURN_FRAMES {
            let (sy, cy) = (sins(o.yaw as i16), coss(o.yaw as i16));
            let left = (RUN_END - o.timer).max(0) as f32 * charge_speed(SMALL_CHASE_SPEED, SMALL_FRICTION);
            let (rx, rz) = (s.pos[0] - o.pos[0], s.pos[2] - o.pos[2]);
            let ahead = rx * sy + rz * cy;
            let aside = (rx * cy - rz * sy).abs();
            // Only a run that carries Mario toward the target is worth taking.
            let (tx, tz) = (self.toward[0] - s.pos[0], self.toward[2] - s.pos[2]);
            let good = (sy * tx + cy * tz) / tx.hypot(tz).max(1.) > 0.7;
            incoming = good && ahead > 0. && ahead < left + bully_radius(o) + MARIO_RADIUS && aside < bully_radius(o);
        }
        (p, incoming)
    }
}

impl Objective for BullyTarget {
    fn kind(&self) -> &'static str {
        self.kind
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{}:{}:BullyFst:{:?}", self.kind, self.slot, self.toward)
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn steer_target(&self, s: &St) -> Option<Point> {
        let (p, _) = self.stand(s, self.live(s)?);
        Some([p[0], s.pos[1], p[1]])
    }
    fn eta(&self, s: &St, start: &St, m: &mut Mem) -> Eta {
        if s.zone() != start.zone() || s.health < start.health {
            return Eta::Lost;
        }
        let Some(o) = self.live(s) else { return Eta::Lost };
        // m.f[0] carries the previous frame's |forwardVel| + 1 (0 = unset).
        let braced = m.f[0] == 1.;
        m.f[0] = f64::from(s.forward_vel.abs()) + 1.;
        if hit_frame(s, o) {
            // Done only for a full-speed charge into a standing Mario that
            // launches him toward the target. Anything else is a bump to
            // recover from: the policy walks back and waits again.
            let (dx, dz) = (self.toward[0] - s.pos[0], self.toward[2] - s.pos[2]);
            let along = s.forward_vel * (sins(s.yaw) * dx + coss(s.yaw) * dz) / dx.hypot(dz).max(1.);
            let grounded = matches!(s.action, SOFT_BACKWARD_GROUND_KB | SOFT_FORWARD_GROUND_KB);
            if braced && grounded && s.forward_vel.abs() >= CLAMPED_FV && along > 0.5 * CLAMPED_FV {
                return Eta::Done;
            }
        }
        let (p, _) = self.stand(s, o);
        let walk = (s.pos[0] - p[0]).hypot(s.pos[2] - p[1]);
        Eta::Frames(1. + frames_for(walk) + f64::from(LEASH / charge_speed(SMALL_CHASE_SPEED, SMALL_FRICTION)))
    }
    fn gen0_policies_with_buttons(&self, _: &St, buttons: ButtonConstraints) -> Vec<(usize, PadPolicy)> {
        let me = *self;
        let policy = PadPolicy::new(move |traj, _| {
            let Some(s) = traj.last() else { return GamePad::default() };
            let Some(o) = me.live(s) else { return GamePad::default() };
            let (p, incoming) = me.stand(s, o);
            let (dx, dz) = (p[0] - s.pos[0], p[1] - s.pos[2]);
            let gap = dx.hypot(dz);
            // Brace: a neutral stick lets the walking speed decay to an
            // exact 0, so the whole transfer comes from the bully.
            if incoming || !s.controllable() || gap < 30. {
                return buttons.apply(GamePad::default());
            }
            let (x, y, _) = solver::exact_stick_for_yaw(solver::angle(dx, dz), s.cam_yaw, 32.);
            let scale = if gap < 100. { 0.4 } else { 1. };
            buttons.apply(GamePad::new(0, (f32::from(x) * scale) as i8, (f32::from(y) * scale) as i8))
        });
        vec![(600, policy)]
    }
}

/// Throw on a small bully means drive it to a landing zone. There is no
/// held-object throw. The first blow sets up the run-up for a sliding hit.
pub(super) fn escort(s: &St, b: &BoundDirective, slot: u16, toward: Point, uphill: bool) -> Option<Box<dyn Objective>> {
    if !s.controllable() || s.holding {
        return None;
    }
    let o = s
        .objects()
        .iter()
        .find(|o| o.slot == slot && o.bhv_name() == "bhvSmallBully" && (0..=3).contains(&o.action))?;
    if s.hdist(o.pos) > 900. || (s.pos[1] - o.pos[1]).abs() > 350. {
        return None;
    }
    let target = BullyTarget { kind: b.kind.name(), slot, id: o.id, toward, weight: b.weight };
    if toward == PYR1 {
        if s.zone() != (19, 1) || slot != 27 || o.pos[0] > 0. || s.cam_yaw != -0x4000 {
            return None;
        }
        let t = track(s)?;
        let shelf = s.hdist([-230., -2866., 333.]) < 50. && o.pos[0] >= -306. && o.pos[1] == -2866.;
        let handoff = s.floor_obj == Some(85) && t.pos[0] < t.home[0]
            && ((t.pos[0] + 737.).abs() < 5. || (t.pos[0] + 1407.).abs() < 5.);
        if !shelf && !handoff {
            return None;
        }
        return Some(Box::new(Escort(target, Route::Pyramid)));
    }
    if uphill {
        let route = match toward {
            [x, -2457., z] if (2662. ..=3072.).contains(&x) && (-921. ..=-306.).contains(&z) => {
                if o.pos[0] < 2048. || o.pos[1] >= -2457. {
                    return None;
                }
                Route::Bridge
            }
            [x, -2149., z] if (768. ..=1024.).contains(&x) && (-2211. ..=-1289.).contains(&z) => {
                if o.pos[1] < -2457. {
                    return None;
                }
                Route::Rim
            }
            _ => return None,
        };
        return Some(Box::new(Escort(target, route)));
    }
    let ridge = s.objects().iter().find(|r| {
        r.bhv_name() == "bhvBitfsSinkingPlatforms"
            && (r.pos[1] - toward[1]).abs() < 150.
            && (toward[0] - r.pos[0]) < -400.
            && (toward[0] - r.pos[0]) >= -921.
            && (toward[2] - r.pos[2]).abs() <= 614.
    });
    // Hand off from the first Throw while the bully is settling on the mesh.
    if ridge.is_some_and(|r| {
        (o.pos[0] - r.pos[0]).abs() > 922.
            || (o.pos[1] - r.pos[1]).abs() > 100.
            || (toward[0] <= r.pos[0] - 900. && o.pos[0] > r.pos[0] - 400.)
    }) {
        return None;
    }
    Some(Box::new(Escort(target, ridge.map_or(Route::Home, |r| Route::Ridges(r.id)))))
}

#[derive(Clone, Copy)]
enum Route {
    Pyramid,
    Home,
    Ridges(ObjId),
    Bridge,
    Rim,
}

#[derive(Clone, Copy)]
struct Escort(BullyTarget, Route);

// BitFS slot 84 (called PYRAMID2_PIVOT in the older lip model).
const PYR1: Point = [-1945., -2918., -715.];

fn track(s: &St) -> Option<&Obj> {
    s.objects().iter().find(|o| o.slot == 85 && o.bhv_name() == "bhvPlatformOnTrack")
}

/// Re-synchronize at the eastbound staging pass, Mario's rollout landing
/// and the last level section before the descent. No movie frame, RNG or
/// global timer is involved. Calibrated for the JP shelf camera (-0x4000).
fn pyramid_pad(traj: &[St]) -> GamePad {
    use super::contact::contact_pad;
    use obrrt_core::buttons::{B_BUTTON as B, Z_TRIG as Z};
    for (tick, q) in traj.iter().rev().take(240).enumerate() {
        let Some(t) = track(q) else { continue };
        let x = t.pos[0];
        if q.floor_obj == Some(85) && x < t.home[0] {
            if (x + 1407.).abs() < 5. {
                // A diagonal punch lands the bully on the SE corner before
                // the track sinks. Pass to its west, then brake the bounce.
                return contact_pad(tick, &[
                    (4, 0, -127, 0), (4, 0, -85, -94), (1, B, -85, -94), (24, 0, -115, -54),
                    (1, 0, -82, -97), (1, Z, -82, -97), (1, B, -82, -97), (10, 0, -93, -87),
                    (14, 0, 43, 119), (25, 0, 125, 22),
                ]);
            }
            if (x + 737.).abs() < 5. {
                // The kick hits once in the air and again during the slide.
                return contact_pad(tick, &[
                    (3, 0, 63, -110), (5, 0, -78, -100), (1, Z, 0, -127), (1, B, 0, -127),
                    (20, 0, -67, -108), (37, 0, -90, -90),
                ]);
            }
        }
        if (-2718. ..-2710.).contains(&x) && x > t.home[0] && q.hdist([-230., -2866., 333.]) < 10. {
            // Three body contacts turn the patrol west. Loop on the ramp,
            // graze the bully with a dive and B-roll onto the moving floor.
            return contact_pad(tick, &[
                (22, 0, -127, 0), (7, 0, 0, 0), (13, 0, -9, 53), (44, 0, 0, 0),
                (6, 0, 0, 127), (41, 0, 0, 0), (4, 0, 0, 32), (23, 0, 0, 0),
                (7, 0, 127, 0), (6, 0, 35, -14), (11, 0, 118, -48), (8, 0, 50, 117),
                (8, 0, -114, 56), (8, 0, -65, -109), (3, 0, 0, -127), (1, B, 0, -127),
                (10, 0, 0, -127), (1, B, 20, -125), (16, 0, 20, -125),
            ]);
        }
    }
    GamePad::default()
}

impl Escort {
    const SLIDE: u32 = 0x0480_8459;
    const LAVA: f32 = -3071.;

    /// Face along the desired impulse before punching. Slide into the first
    /// contact at speed, then kick while the bully is still in knockback.
    /// The two bends on the deck require opposite Z offsets to miss the gaps.
    fn uphill(&self, s: &St, o: &Obj) -> GamePad {
        use obrrt_core::buttons::{B_BUTTON, Z_TRIG};
        const NORTH: i16 = i16::MIN;
        const WEST: i16 = -0x4000;
        const WALK: u32 = 0x0400_0440;
        let [x, _, z] = s.pos;
        let [bx, _, bz] = o.pos;
        let gap = s.hdist(o.pos);
        let kb = o.action == BULLY_ACT_KNOCKBACK;
        let run = |yaw| (yaw, 0);
        let punch = |yaw, reach| (yaw, if s.action == WALK && gap < reach { B_BUTTON } else { 0 });
        let slide = |yaw| (yaw, if s.action == WALK && s.forward_vel > 28. && gap < 110. { Z_TRIG } else { 0 });
        let kick = |approach, yaw, speed| {
            if kb && s.forward_vel <= speed { (yaw, B_BUTTON) } else { run(approach) }
        };

        let (yaw, button) = if matches!(self.1, Route::Bridge) {
            // Drive east in two blows, then turn north from the south rail.
            if bx < 2450. {
                if z > 580. { run(-31000) } else { punch(21600, 220.) }
            } else if bx < 2700. {
                if z > 300. { run(26000) } else { punch(18000, 180.) }
            } else if !kb && bz > 0. {
                if x < 2760. { run(14900) } else { slide(NORTH) }
            } else if bz > 70. {
                run(14900)
            } else if s.action == Self::SLIDE {
                kick(NORTH, NORTH, 19.)
            } else if bz < -306. {
                if z > -255. { run(28200) } else { run(-26000) }
            } else if o.action == 3 && z > -80. {
                run(26700)
            } else {
                punch(NORTH, 130.)
            }
        } else if bx > 2900. && bz > -610. {
            punch(-26000, 170.)
        } else if bx > 2050. && s.action == Self::SLIDE {
            kick(-13000, WEST, 13.5)
        } else if bx > 2600. {
            if kb && o.timer < 19 {
                run(-25500)
            } else if kb {
                run(29000)
            } else if z > -695. {
                run(-25000)
            } else if gap < 85. {
                slide(-6000)
            } else {
                run(WEST)
            }
        } else if bx > 2050. {
            // Brake after the kick and angle south for the next notch.
            if kb && o.timer <= 30 {
                run(-15300)
            } else if kb || o.timer < 15 {
                run(16384)
            } else if o.timer < 28 {
                run(WEST)
            } else if z < -738. {
                run(-8400)
            } else {
                punch(-13100, 145.)
            }
        } else if bx > 1750. {
            punch(-13000, 170.)
        } else if bx > 1434. {
            if x > 1920. { run(-10800) } else { punch(-20100, 190.) }
        } else if bz > -610. && s.action != Self::SLIDE {
            // Round the south end of the second bridge.
            if x > 1695. {
                run(-8500)
            } else if x > 1480. {
                run(WEST)
            } else {
                slide(NORTH)
            }
        } else if bz > -920. && s.action == Self::SLIDE {
            // Brake the slide, then follow the bully up with moving punches.
            run(0)
        } else if bz > -900. || (bz > -920. && kb && o.timer > 10) {
            punch(NORTH, 125.)
        } else if bz > -1100. {
            if kb && o.timer < 20 { run(-28600) } else { punch(NORTH, 150.) }
        } else if o.pos[1] < -2170. {
            // Bias the last hit west so one slide lands beside the outer edge.
            if z > -985. { run(NORTH) } else { punch(-28320, 160.) }
        } else if kb && z > -1300. {
            run(30000)
        } else if z > -1330. {
            run(-26000)
        } else {
            slide(WEST)
        };
        let (sx, sy, _) = solver::exact_stick_for_yaw(yaw, s.cam_yaw, 32.);
        GamePad::new(button, sx, sy)
    }

    /// Hold the last crest while the valleys are submerged. A straight attack here
    /// overshoots the mesh. Approach from the north and spend most of
    /// the impulse along the edge, braking Mario after contact.
    fn edge(s: &St, o: &Obj, r: &Obj) -> GamePad {
        use obrrt_core::buttons::Z_TRIG;
        let crest = r.pos[0] - 613.;
        let idle = GamePad::default();
        let west = GamePad::new(0, 0, -80);
        let gap = s.hdist(o.pos);
        if s.action == Self::SLIDE {
            return if o.action == BULLY_ACT_KNOCKBACK { GamePad::new(0, 25, 110) } else { GamePad::new(0, 100, 32) };
        }
        if o.action != 0 || matches!(s.action, SOFT_FORWARD_GROUND_KB | SOFT_BACKWARD_GROUND_KB) {
            return west;
        }
        // Redirect patrol twice instead of letting it walk east off the crest.
        if o.pos[2] > r.pos[2] - 90. {
            if s.pos[2] < r.pos[2] - 100. && o.timer >= 6 {
                return GamePad::new(0, 80, -40);
            }
            return west;
        }
        if o.pos[2] > r.pos[2] - 230. {
            return if o.timer >= 26 { GamePad::new(0, 24, 80) } else { idle };
        }
        // Wait for the mesh to rise, then circle behind the patrol.
        if r.pos[1] < -3082.8 {
            idle
        } else if s.pos[2] > r.pos[2] - 345. {
            GamePad::new(0, -80, 69)
        } else if s.pos[2] > r.pos[2] - 445. && s.pos[0] > crest + 150. {
            GamePad::new(0, -80, -20)
        } else if s.pos[0] > crest + 95. {
            west
        } else if gap > 95. || s.forward_vel < 27. || r.pos[1] <= Self::LAVA {
            GamePad::new(0, 80, -65)
        } else {
            GamePad::new(Z_TRIG, 100, 32)
        }
    }

    /// Keep the bully on the middle crest through the trough, then approach
    /// from the east for a sliding double hit. Distances are local to the
    /// loaded three-ridge mesh. No global timer, RNG or input index.
    fn ridges(&self, traj: &[St], s: &St, o: &Obj, ridge: ObjId) -> GamePad {
        use obrrt_core::buttons::{B_BUTTON, Z_TRIG};
        const WALK: u32 = 0x0400_0440;
        const PUNCH: u32 = 0x0080_0457;
        let Some(r) = s.objects().iter().find(|r| r.id == ridge) else { return GamePad::default() };
        if self.0.toward[0] <= r.pos[0] - 900. {
            return Self::edge(s, o, r);
        }
        let x = o.pos[0] - r.pos[0];
        let z = o.pos[2] - r.pos[2];
        let gap = s.hdist(o.pos);
        let west = |button| GamePad::new(button, 0, -80);
        let idle = GamePad::default();
        let high = r.pos[1] > Self::LAVA;
        // The first blow takes about twelve ticks to reach the valley.
        if x > 450. && s.action != PUNCH {
            if o.action != BULLY_ACT_CHASE || o.timer < TURN_FRAMES - 3 || r.pos[1] < -3080. {
                return idle;
            }
            return west(if s.action == WALK && gap < 160. { B_BUTTON } else { 0 });
        }
        if x > 180. {
            return west(if high && s.action == WALK && gap < 200. { B_BUTTON } else { 0 });
        }
        // The diagonal punch crosses the crest. Use the last punch's
        // position to distinguish the run-up from the hold on the middle crest.
        let launched = traj.iter().rev().find(|p| p.action == PUNCH).is_some_and(|p| p.pos[2] > r.pos[2]);
        if launched || x < -200. || s.action == Self::SLIDE {
            let lateral = s.pos[2] - o.pos[2];
            if x > -200. && s.action != Self::SLIDE && lateral > 185. {
                return GamePad::new(0, -80, 42);
            }
            if x > -200. && s.action != Self::SLIDE && lateral > 120. {
                return GamePad::new(0, -80, -22);
            }
            let button = if high && s.action == WALK && gap < 85. && s.forward_vel > 27. {
                Z_TRIG
            } else if high && s.action == Self::SLIDE && gap < 120. && s.forward_vel >= 10. && x < -300. {
                B_BUTTON
            } else {
                0
            };
            return west(button);
        }
        // Outside the chase leash, patrol curves back home. Intercept
        // sideways with ordinary contact instead of punching into lava.
        if s.pos[2] < r.pos[2] && s.action != SOFT_FORWARD_GROUND_KB {
            return west(0);
        }
        if o.action != 0 || matches!(s.action, SOFT_FORWARD_GROUND_KB | SOFT_BACKWARD_GROUND_KB) {
            return idle;
        }
        if z < 0. || (gap < 80. && s.action != WALK) {
            return if o.timer >= 5 && gap > 190. { GamePad::new(0, -80, 38) } else { idle };
        }
        if z < 100. {
            return if o.timer >= 9 { GamePad::new(0, -80, -30) } else { idle };
        }
        if z < 190. {
            return if o.timer >= 7 { GamePad::new(0, -80, 40) } else { idle };
        }
        if r.pos[1] < -3092.5 || o.timer < 9 {
            idle
        } else if gap > 195. {
            GamePad::new(0, -80, 0)
        } else if gap > 130. {
            GamePad::new(0, -80, -70)
        } else {
            west(B_BUTTON)
        }
    }

    // Stage behind the bully on the home side of the ridge. Keep enough
    // lateral separation to accelerate before turning through the target.
    fn aim(&self, s: &St, o: &Obj) -> ([f32; 2], bool) {
        let [tx, _, tz] = self.0.toward;
        let dir = (tx - o.home[0]).signum();
        if (tx - o.pos[0]) * dir >= 500. {
            return ([o.pos[0] + dir * 12., o.pos[2]], false);
        }
        let side = (o.home[2] - tz).signum();
        if (o.pos[2] - s.pos[2]) * side > 60. && s.hdist(o.pos) > 270. {
            return ([o.pos[0] - dir * 380., o.pos[2] + side * 80.], true);
        }
        ([tx, tz], true)
    }
}

impl Objective for Escort {
    fn fixed(&self) -> Option<obrrt_core::Budget> {
        if !matches!(self.1, Route::Pyramid) {
            return None;
        }
        Some(obrrt_core::Budget::Policy {
            limit: 1300,
            policy: PadPolicy::new(|traj, _| pyramid_pad(traj)),
        })
    }

    fn kind(&self) -> &'static str {
        self.0.kind
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{}:{}:Escort:{:?}", self.kind(), self.0.slot, self.0.toward)
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.0.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        matches!(self.eta(s, s, &mut Mem::default()), Eta::Frames(_))
    }
    fn steer_target(&self, s: &St) -> Option<Point> {
        let o = self.0.live(s)?;
        if !matches!(self.1, Route::Home) {
            return Some(o.pos);
        }
        let ([x, z], _) = self.aim(s, o);
        Some([x, s.pos[1], z])
    }
    fn eta(&self, s: &St, start: &St, _: &mut Mem) -> Eta {
        let Some(o) = self.0.live(s) else {
            return Eta::Lost;
        };
        if s.zone() != start.zone() || s.health < start.health || !(0..=3).contains(&o.action) {
            return Eta::Lost;
        }
        let t = self.0.toward;
        let d = (t[0] - o.pos[0]).hypot(t[2] - o.pos[2]);
        // Don't accept a flyover. Recovery requires 18 slow, grounded ticks.
        let (radius, height) = match self.1 {
            Route::Pyramid => {
                let Some(track) = track(s) else { return Eta::Lost };
                let [x, y, z] = o.pos;
                if y <= Self::LAVA || x > 0. || s.health < 0x100 {
                    return Eta::Lost;
                }
                if s.floor_obj == Some(84) && s.pos[1] == s.floor_y && s.forward_vel == 0.
                    && o.action == 0 && matches!(s.action, 0x0c40_0205 | 0x0c40_0201)
                {
                    let Some(p) = s.objects().iter().find(|p| p.slot == 84
                        && p.bhv_name() == "bhvBitfsTiltingInvertedPyramid") else { return Eta::Lost };
                    // An XZ box around a level pyramid misses the tilted edge.
                    let surfaces = super::lipsquish::Ceilings::new(p.pyramid_normal, p.pos);
                    if surfaces.floor(x, y, z).is_some_and(|h| (h - y).abs() < 2.) {
                        return Eta::Done;
                    }
                }
                let remaining = if x >= -306. && z >= -306. {
                    200. + (-track.pos[0] - 609.).max(0.) / 10.
                } else if z <= -408. {
                    frames_for(s.hdist(t)) as f32 + s.forward_vel.abs() / 3.
                } else if x > -1400. {
                    80. + (x + 1400.) / 10.
                } else {
                    d / 20.
                };
                return Eta::Frames(1. + f64::from(remaining));
            }
            Route::Ridges(id) => {
                let Some(r) = s.objects().iter().find(|r| r.id == id) else {
                    return Eta::Lost;
                };
                (if t[0] <= r.pos[0] - 900. { 25. } else { 140. }, 60.)
            }
            Route::Home => (140., 60.),
            Route::Bridge | Route::Rim => (32., 1.),
        };
        if d < radius && (t[1] - o.pos[1]).abs() < height && o.action == BULLY_ACT_CHASE {
            return Eta::Done;
        }
        Eta::Frames(1. + frames_for(s.hdist(o.pos)) + f64::from(d / SMALL_CHASE_SPEED))
    }
    fn gen0_policies_with_buttons(&self, _: &St, buttons: ButtonConstraints) -> Vec<(usize, PadPolicy)> {
        use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};
        if matches!(self.1, Route::Pyramid) || buttons.hold & A_BUTTON != 0 {
            return vec![];
        }
        let me = *self;
        let policy = PadPolicy::new(move |traj, _| {
            let neutral = buttons.apply(GamePad::default());
            let Some(s) = traj.last() else { return neutral };
            let Some(o) = me.0.live(s) else {
                return neutral;
            };
            if matches!(me.1, Route::Bridge | Route::Rim) {
                return buttons.apply(me.uphill(s, o));
            }
            if let Route::Ridges(ridge) = me.1 {
                // The calibrated stick basis is camera yaw -0x4000.
                let pad = me.ridges(traj, s, o, ridge);
                if s.cam_yaw == -0x4000 || pad == GamePad::default() {
                    return buttons.apply(pad);
                }
                let (yaw, _) = solver::intended_yaw_for_stick(pad.stick_x, pad.stick_y, -0x4000).unwrap();
                let (x, y, _) = solver::exact_stick_for_yaw(yaw, s.cam_yaw, 32.);
                return buttons.apply(GamePad::new(pad.button, x, y));
            }
            if o.action == BULLY_ACT_KNOCKBACK && o.timer < 10 {
                return neutral;
            }
            let ([x, z], sliding) = me.aim(s, o);
            let mut yaw = solver::angle(x - s.pos[0], z - s.pos[2]);
            if sliding && s.forward_vel > 16. {
                // Avoid triggering ACT_TURNING_AROUND during the run-up.
                yaw = s.yaw.wrapping_add(yaw.wrapping_sub(s.yaw).clamp(-12000, 12000));
            }
            let (x, y, _) = solver::exact_stick_for_yaw(yaw, s.cam_yaw, 32.);
            let d = s.hdist(o.pos);
            let button = if sliding && d < 100. && s.forward_vel > 26. {
                // A fast crouch slide attacks while preserving slide velocity.
                Z_TRIG
            } else if !sliding && d < 210. && s.prev_button & B_BUTTON == 0 {
                B_BUTTON
            } else {
                0
            };
            buttons.apply(GamePad::new(button, x, y))
        });
        vec![(if matches!(me.1, Route::Home) { 150 } else { 512 }, policy)]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ratios_multiply_to_three_for_every_bully() {
        for r in [SMALL_BULLY_RADIUS, BIG_BULLY_RADIUS] {
            assert!((bully_to_mario(r) * mario_to_bully(r) - BATTERY_GAIN).abs() < 1e-5);
        }
        assert!((full_charge_fst() - 75.20).abs() < 0.01);
        // 32 u/f to a quarter-step-aligned parallel universe (4 * 65536 u/f).
        assert_eq!(round_trips(32., 262_144.), 9);
        assert_eq!(round_trips(32., 32.), 0);
    }

    #[test]
    fn head_on_charge_into_idle_mario_is_a_pure_exchange() {
        // Bully runs +x at its stored charge speed into a standing Mario.
        let hit = knock_back([200., 0.], 0., -0x4000, [100., 0.], 18.2, 0x4000, SMALL_BULLY_RADIUS);
        assert!((hit.mario_pos[0] - 215.).abs() < 1e-3 && hit.mario_pos[1].abs() < 1e-3);
        assert!((hit.raw_fv.abs() - full_charge_fst()).abs() < 1e-3, "{hit:?}");
        // Mario faced the bully, so he flies backward along +x.
        assert!(hit.backward && hit.raw_fv < 0. && hit.mario_yaw == -0x4000);
        assert!(hit.bully_fv.abs() < 1e-4);
        assert!((hit.frame_fv(false) + 28.8).abs() < 1e-4);
        assert!((hit.clamped_away() - 43.20).abs() < 0.01);
        assert_eq!(hit.frame_fv(true), -AIR_KB_SPEED);
        assert!((hit.frame_pos()[0] - 247.).abs() < 1e-3);
    }

    #[test]
    fn slow_phase_bump_matches_the_v6_power_on_hit() {
        // v6_bully_recovery f3812 -> f3813: bully in the 3 u/f turn phase.
        let hit = knock_back([2058., 169.7], 0., 16384, [2111.7449, 199.1339], 2.73, -21619, SMALL_BULLY_RADIUS);
        assert!(hit.raw_fv.abs() < 2.73 * bully_to_mario(SMALL_BULLY_RADIUS) + 1e-3);
        assert!(hit.raw_fv.abs() > 10.5, "{hit:?}");
        assert_eq!(hit.clamped_away(), 0.);
    }

    #[test]
    fn moving_mario_charges_the_battery() {
        // Mario dives at 48 u/f into a resting bully: it stores 53/73 of it.
        let hit = knock_back([0., 0.], 48., 0x4000, [100., 0.], 0., 0, SMALL_BULLY_RADIUS);
        assert!((hit.bully_fv - 48. * mario_to_bully(SMALL_BULLY_RADIUS)).abs() < 1e-3);
        assert!(hit.raw_fv.abs() < 1e-3);
        // Handing it back to a standing Mario completes the x3 round trip.
        let back = knock_back([0., 0.], 0., 0x4000, [-100., 0.], hit.bully_fv, 0x4000, SMALL_BULLY_RADIUS);
        assert!((back.raw_fv.abs() - 48. * BATTERY_GAIN).abs() < 1e-2, "{back:?}");
        assert!((back.frame_fv(false).abs() - 28.8).abs() < 1e-4);
    }

    #[test]
    fn squish_cancel_preserves_full_charge_speed() {
        let hit = knock_back([200., 0.], 0., -0x4000, [100., 0.], 18.2, 0x4000, SMALL_BULLY_RADIUS);
        assert!(squish_preserves(&hit));
        assert!((hit.raw_fv.abs() - SQUISH_CANCEL_UNCLAMPED_FV).abs() < 0.01);
        assert!(hit.raw_fv.abs() > KB_CLAMP);
        assert!((hit.frame_fv(false).abs() - KB_CLAMP * KB_FRICTION).abs() < 1e-3);
        // 75.2 u/f is 2.35x the clamped 32 u/f, but 3,484x short of a QPU.
        assert!(hit.raw_fv.abs() < 262_144. / 3484.);
    }

    #[test]
    fn glancing_contact_keeps_the_tangential_component() {
        let hit = knock_back([100., 100.], 30., 0, [100., 215.], 0., 0, SMALL_BULLY_RADIUS);
        assert!(hit.raw_fv.abs() < 1e-3 && (hit.bully_fv - 30. * mario_to_bully(SMALL_BULLY_RADIUS)).abs() < 1e-3);
        let side = knock_back([0., 0.], 30., 0, [115., 0.], 0., 0, SMALL_BULLY_RADIUS);
        assert!((side.raw_fv - 30.).abs() < 1e-3 && side.bully_fv.abs() < 1e-3 && !side.backward);
    }

    #[test]
    fn oob_battery_constants_consistent() {
        assert!((OOB_FLOOR_NULL_Y - (-3150.0)).abs() < 1e-3);
        assert!((BITFS_LAVA_Y - (-3071.0)).abs() < 1e-3);
        assert!((OOB_BULLY_HITBOX_TOP - (-3027.0)).abs() < 1e-3);
        assert!((SQUISH_LEFT_GROUND_MIN_Y - (-2971.0)).abs() < 1e-3);
        assert!((OOB_EXTRACTION_GAP - 56.0).abs() < 1e-3);
        assert!((OOB_ACTIVATE_FV - 46.466).abs() < 0.001);
        assert!((PERPENDICULAR_RATIO - mario_to_bully(SMALL_BULLY_RADIUS)).abs() < 1e-6);
    }

    #[test]
    fn oob_pythagorean_charging_matches_v17_live_data() {
        let expected = [30.653, 38.463, 44.935, 50.586, 55.666, 60.320];
        let mut fv = 20.0f32;
        for &exp in &expected {
            fv = oob_charge_speed(fv, 32.0);
            assert!((fv - exp).abs() < 0.01, "expected {exp}, got {fv}");
        }
    }

    #[test]
    fn oob_activation_speed_matches_v17() {
        assert!((OOB_ACTIVATE_FV - 3392.0 / SMALL_BULLY_RADIUS).abs() < 0.01);
    }

    #[test]
    fn oob_bumps_needed_sanity() {
        let bumps = oob_bumps_needed(OOB_ACTIVATE_FV, 50.0, 32.0);
        assert_eq!(bumps, 1);
        let bumps = oob_bumps_needed(20.0, 60.0, 32.0);
        assert_eq!(bumps, 6);
        assert_eq!(oob_bumps_needed(100.0, 50.0, 32.0), 0);
    }

    #[test]
    fn oob_speed_tiers_cover_full_range() {
        assert_eq!(oob_speed_tier(0.0), 0);
        assert_eq!(oob_speed_tier(19.9), 0);
        assert_eq!(oob_speed_tier(20.0), 1);
        assert_eq!(oob_speed_tier(49.9), 1);
        assert_eq!(oob_speed_tier(50.0), 2);
        assert_eq!(oob_speed_tier(199.9), 2);
        assert_eq!(oob_speed_tier(200.0), 3);
        assert_eq!(oob_speed_tier(1999.9), 3);
        assert_eq!(oob_speed_tier(2000.0), 4);
        assert_eq!(oob_speed_tier(19999.9), 4);
        assert_eq!(oob_speed_tier(20000.0), 5);
        assert_eq!(oob_speed_tier(100000.0), 5);
    }

    #[test]
    fn v18b_extraction_constants() {
        assert!((EXTRACT_BULLY_Y - BITFS_LAVA_Y).abs() < 1e-3);
        assert!((EXTRACT_HITBOX_TOP - (-2948.0)).abs() < 1e-3);
        assert!(EXTRACT_HITBOX_TOP > SQUISH_LEFT_GROUND_MIN_Y,
            "extracted hitbox top {} must be above squish ceiling {}",
            EXTRACT_HITBOX_TOP, SQUISH_LEFT_GROUND_MIN_Y);
        assert!((EXTRACT_HITBOX_TOP - SQUISH_LEFT_GROUND_MIN_Y - 23.0).abs() < 1e-3);
    }

    #[test]
    fn goldilocks_band_covers_live_v18_hits() {
        let live_hits = [-12.48f32, -25.04, -11.80, -11.33, -12.64, -6.38, -13.87];
        for &h in &live_hits {
            if h >= GOLDILOCKS_KB_MIN && h <= GOLDILOCKS_KB_MAX {
                assert!(in_goldilocks_band(h), "hit {h} should be in Goldilocks band");
            }
        }
        assert!(in_goldilocks_band(-15.0));
        assert!(!in_goldilocks_band(-25.0));
        assert!(!in_goldilocks_band(-5.0));
    }

    #[test]
    fn rebounce_multiplier_is_three() {
        assert!((REBOUNCE_MULTIPLIER - 3.0).abs() < 0.01,
            "rebounce = {REBOUNCE_MULTIPLIER}");
        assert!((STEEP_SQUISH_RELEASE_FACTOR * PERPENDICULAR_RATIO - 3.0).abs() < 0.01);
    }

    #[test]
    fn cycles_to_pu_from_v18_live_speed() {
        let v0 = 61.65f32;
        let target = 134_800.0;
        let cycles = cycles_to_pu_speed(v0, target);
        assert_eq!(cycles, 7, "need {cycles} cycles from {v0} to {target}");
        let final_v = speed_after_rebounces(v0, 7);
        assert!(final_v >= target, "after 7 cycles: {final_v} < {target}");
        let before = speed_after_rebounces(v0, 6);
        assert!(before < target, "6 cycles should not reach target: {before}");
    }

    #[test]
    fn steep_squish_release_unclamped() {
        for v in [51.53f32, 100.0, 500.0, 200_000.0] {
            let released = v * STEEP_SQUISH_RELEASE_FACTOR;
            assert!((released / v - 4.132).abs() < 1e-3,
                "release factor at V={v}: {}", released / v);
        }
    }

    #[test]
    fn pu_lift_constants() {
        assert_eq!(PU_LIFT_MIN_MULTIPLIER, 85);
        assert!((PU_SPEED_THRESHOLD - 65536.0).abs() < 1e-3);
    }

    #[test]
    fn pu24_constants_match_v30_live_verified() {
        assert_eq!(PU_LIFT_OPTIMAL_MULTIPLIER, 24);
        assert_eq!(PU_LIFT_PEAK_TILT, [-0.401, 0.682, -0.612]);
        assert!((PU_LIFT_UP_PER_PU - 73.56).abs() < 0.01);
        assert!((PU_LIFT_PEAK_UP_PER_PU - 73.56).abs() < 0.01);
        let fv24 = pu_lift_target_speed_for_pus(24);
        assert!((fv24 - 6_291_456.0).abs() < 1.0, "PU(0,+24) fv = {fv24}");
        let dy = PU_LIFT_UP_PER_PU * PU_LIFT_OPTIMAL_MULTIPLIER as f32;
        assert!((dy - 1765.44).abs() < 0.1, "total dy = {dy:.1}");
        assert!((PULLTHROUGH_CRIT_FV - 55.0).abs() < 1e-3);
        assert!((PULLTHROUGH_GAIN - 2.984).abs() < 1e-3);
    }

    #[test]
    fn pu36_fewer_cycles_than_pu85() {
        let v0 = 61.65f32;
        let c24 = cycles_to_pu24_speed(v0);
        let target_85 = pu_lift_target_speed_for_pus(85) / bully_to_mario(SMALL_BULLY_RADIUS);
        let c85 = cycles_to_pu_speed(v0, target_85);
        assert!(c24 < c85, "PU(0,+24) {c24} cycles vs PU(0,+85) {c85}");
        assert!(c24 >= 8 && c24 <= 10, "PU(0,+24) = {c24} cycles");
        assert!(c85 >= 10 && c85 <= 12, "PU(0,+85) = {c85} cycles");
    }

    #[test]
    fn pu24_dy_clears_upper_deck() {
        let dy = PU_LIFT_UP_PER_PU * PU_LIFT_OPTIMAL_MULTIPLIER as f32;
        let start_y = -2939.4f32;
        let final_y = start_y + dy;
        assert!(final_y > UPPER_DECK_Y + 100.0,
            "PU(0,+24) dy={dy:.1} from y={start_y} -> y={final_y:.1}, deck={UPPER_DECK_Y}");
    }

    #[test]
    fn qstep4_speed_is_1_57m_cheaper() {
        assert!((PU_LIFT_QSTEP4_SPEED - 1_572_864.0).abs() < 1.0);
        assert_eq!(PU_LIFT_QSTEP4_PUS_PER_QSTEP, 6);
        assert_eq!(PU_LIFT_QSTEP4_PUS_PER_QSTEP * 4, PU_LIFT_OPTIMAL_MULTIPLIER);
        let old_fv = pu_lift_target_speed_for_pus(18);
        let ratio = old_fv / PU_LIFT_QSTEP4_SPEED;
        assert!((ratio - 3.0).abs() < 0.01, "Q-step 4 PU(0,+24) is {ratio:.2}x cheaper");
    }

    #[test]
    fn qstep4_fewer_cycles_from_v18_live_speed() {
        let v0 = 61.65f32;
        let c_q4 = cycles_to_qstep4_pu24(v0);
        let c_q2 = cycles_to_pu24_speed(v0);
        assert!(c_q4 < c_q2, "Q-step 4 ({c_q4}) should save a cycle vs Q-step 2 ({c_q2})");
        let final_v = speed_after_rebounces(v0, c_q4);
        let bully_target = PU_LIFT_QSTEP4_SPEED / bully_to_mario(SMALL_BULLY_RADIUS);
        assert!(final_v >= bully_target, "after {c_q4} cycles: {final_v} < {bully_target}");
    }

    #[test]
    fn steep_ceil_threshold_exact_minus_0_5() {
        assert!((STEEP_CEIL_NY_THRESHOLD - (-0.5)).abs() < 1e-6);
        assert!(-0.432 > STEEP_CEIL_NY_THRESHOLD, "cny=-0.432 should be steep (> -0.5)");
        assert!(-0.864 < STEEP_CEIL_NY_THRESHOLD, "cny=-0.864 should NOT be steep (< -0.5)");
        assert!(UPHILL_DIVE_MIN_TILT_NX > 0.0 && UPHILL_DIVE_MIN_TILT_NX < 0.3);
    }

    #[test]
    fn pu_friction_hazard_detects_aligned_speeds() {
        assert!(is_pu_friction_hazard(PU_BULLY_WRAP_FV / bully_to_mario(SMALL_BULLY_RADIUS)));
        assert!(!is_pu_friction_hazard(790_000.0), "790k should be safe (non-aligned)");
    }

    #[test]
    fn v22_stomp_push_dist_matches_decomp() {
        assert!((STOMP_PUSH_DIST - 115.0).abs() < 1e-3,
            "push_mario_out_of_object min = bully_r + mario_r + padding = 73+37+5 = 115");
        assert_eq!(STOMP_INVINC_TIMER, 0, "stomp leaves invincTimer = 0");
        assert_eq!(GROUNDED_HIT_INVINC_COOLDOWN, 2);
    }

    #[test]
    fn v22_oob_hold_rebounce_at_diag2_speeds() {
        for &(b_fv, expected_m_fv, expected_rb_fv) in &[
            (51.5f32, 212.8, 140.2),
            (500.0, 2066.0, 1495.6),
            (50_000.0, 206_603.8, 149_994.2),
            (790_000.0, 3_264_339.8, 2_369_994.0),
        ] {
            let m_fv = b_fv * STEEP_SQUISH_RELEASE_FACTOR;
            assert!((m_fv - expected_m_fv).abs() / expected_m_fv < 0.01,
                "b_fv={b_fv}: m_fv={m_fv}, expected {expected_m_fv}");
            if !is_pu_friction_hazard(b_fv) {
                let rb = oob_hold_rebounce_speed(b_fv);
                assert!((rb - expected_rb_fv).abs() / expected_rb_fv < 0.01,
                    "b_fv={b_fv}: rebounce={rb}, expected {expected_rb_fv}");
            }
        }
    }

    #[test]
    fn v22_stomp_squish_speed_chain_to_qstep4() {
        let v0 = 51.5f32;
        let cycles = stomp_squish_cycles_to_qstep4(v0);
        assert!(cycles >= 7 && cycles <= 9,
            "from v0={v0}: {cycles} cycles to Q-step 4 speed");
        let final_bully = speed_after_rebounces(v0, cycles);
        let mario_target = PU_LIFT_QSTEP4_SPEED;
        let bully_needed = mario_target / bully_to_mario(SMALL_BULLY_RADIUS);
        assert!(final_bully >= bully_needed,
            "after {cycles} cycles: bully_fv={final_bully:.0} >= needed {bully_needed:.0}");
    }

    #[test]
    fn pyr2_squish_pockets_match_neon_scan() {
        assert!(PYR2_SQUISH_GAP_RANGE[0] >= 78.0, "gap min must exceed 78u floor-snap");
        assert!(PYR2_SQUISH_GAP_RANGE[1] <= 150.0, "gap max must be <= 150u for INPUT_SQUISHED");
        assert!(PYR2_SQUISH_TRACK_PHASE < PYR1_SQUISH_TRACK_PHASE,
            "Pyramid 2 opens earlier (t_ph={}) than Pyramid 1 (t_ph={})",
            PYR2_SQUISH_TRACK_PHASE, PYR1_SQUISH_TRACK_PHASE);
        assert!(PYR2_SQUISH_FLOOR_H > BITFS_LAVA_Y,
            "squish floor {} must be above lava {}", PYR2_SQUISH_FLOOR_H, BITFS_LAVA_Y);
        assert!(PYR2_SQUISH_WEST_X[0] < PYR2_SQUISH_EAST_X[0],
            "west pocket is further west");
        let width_west = PYR2_SQUISH_WEST_X[1] - PYR2_SQUISH_WEST_X[0];
        let width_east = PYR2_SQUISH_EAST_X[1] - PYR2_SQUISH_EAST_X[0];
        assert!((width_west - 32.0).abs() < 1.0, "west pocket ~32u wide");
        assert!((width_east - 32.0).abs() < 1.0, "east pocket ~32u wide");
    }
}

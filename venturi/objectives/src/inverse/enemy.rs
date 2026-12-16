//! Inverses for dry coin drops and Mario-directed enemy chase branches.
//! Collision, attacks and action transitions are checked by the real rollout.
use super::{
    Collision,
    resolve::{object_address, word},
    solver,
};
use obrrt_core::layout::*;
use obrrt_core::target::{BoundDirective, BoundKind, Point, TargetVolume, Volume, add, sub};
use obrrt_core::{Eta, GamePad, Mem, Obj, ObjId, Objective, St, dist, frames_for, geo, rng};

// bhv_coin_loop deletes the object when its timer reaches 443.
const LAST_COIN_UPDATE: u16 = 443;

/// Exact lookup tables from the restored ROM. SM64 truncates movement headings
/// to 12 bits, but uses full s16 headings to clamp turns.
#[derive(Clone, Copy)]
pub struct ObjectAngles<'a> {
    sine: &'a [u8],
    arctan: &'a [u8],
}

impl<'a> ObjectAngles<'a> {
    pub fn from_memory(mem: &'a [u8]) -> Option<Self> {
        let a = addrs();
        let (sine, arctan) = (a.gSineTable as usize, a.gArctanTable as usize);
        Some(Self {
            sine: mem.get(sine..sine + 0x5000)?,
            arctan: mem.get(arctan..arctan + 0x802)?,
        })
    }

    fn direction(self, yaw: u16) -> [f32; 2] {
        let i = usize::from(yaw >> 4) * 4;
        let read = |i| f32::from_le_bytes(self.sine[i..i + 4].try_into().unwrap());
        [read(i), read(i + 0x1000)]
    }

    pub fn bearing(self, from: Point, to: Point) -> u16 {
        let [x, _, z] = sub(to, from);
        let (ax, az) = (x.abs(), z.abs());
        let (small, big) = (ax.min(az), ax.max(az));
        let i = if big == 0. {
            0
        } else {
            (small / big * 1024. + 0.5) as usize * 2
        };
        let acute = u16::from_le_bytes(self.arctan[i..i + 2].try_into().unwrap());
        let angle = if ax <= az { acute } else { 0x4000 - acute };
        let angle = if z < 0. { 0x8000 - angle } else { angle };
        if x < 0. { angle.wrapping_neg() } else { angle }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CoinLaunch {
    pub pos: Point,
    pub forward_vel: f32,
    pub vel_y: f32,
    pub yaw: u16,
}

#[derive(Clone, Debug, PartialEq)]
pub struct CoinPreimage {
    pub launch: CoinLaunch,
    /// gRandomSeed16 immediately before bhv_coin_init's three draws.
    pub prev_rng: Vec<u16>,
}

#[derive(Clone, Copy)]
pub struct CoinDrop {
    /// Known spawn site, e.g. the enemy pose where the loot appears.
    pub pos: Point,
    /// oCoinUnk110 adds to the initial vertical velocity.
    pub extra_vel_y: f32,
    /// Constant floor height throughout the dry, unobstructed drop.
    pub floor: f32,
}

impl CoinDrop {
    /// Find all launches from this site whose positions can be grabbed after
    /// exactly `frames` movement updates. Reverse the three RNG calls from the
    /// launch yaw before evaluating the finite preimage against the grab volume.
    /// The forward check retains float rounding and the many-to-one floor clamp.
    pub fn preimages(
        self,
        angles: ObjectAngles<'_>,
        grab: &Volume,
        frames: u16,
    ) -> Vec<CoinPreimage> {
        if frames > LAST_COIN_UPDATE
            || !self.extra_vel_y.is_finite()
            || !self.floor.is_finite()
            || self.pos.iter().any(|v| !v.is_finite())
        {
            return vec![];
        }
        let mut out = Vec::new();
        for yaw in 0..=u16::MAX {
            for speed_seed in rng::previous(yaw) {
                for vertical_seed in rng::previous(speed_seed) {
                    let launch = CoinLaunch {
                        pos: self.pos,
                        forward_vel: coin_random_speed(speed_seed),
                        vel_y: (coin_random_speed(vertical_seed) + 30.) + self.extra_vel_y,
                        yaw,
                    };
                    let (pos, tangible) = coin_position(angles, launch, self.floor, frames);
                    if tangible && grab.contains(pos) {
                        let prev_rng: Vec<_> = rng::previous(vertical_seed).collect();
                        if !prev_rng.is_empty() {
                            out.push(CoinPreimage { launch, prev_rng });
                        }
                    }
                }
            }
        }
        out
    }

    /// Solve the horizontal launch position for an exact point in a grab
    /// volume, given the launch height, floor and pre-init RNG.
    pub fn launch_for_point(
        self,
        angles: ObjectAngles<'_>,
        point: Point,
        frames: u16,
        prev_rng: u16,
    ) -> Option<CoinLaunch> {
        if frames > LAST_COIN_UPDATE
            || point.iter().any(|x| !x.is_finite())
            || [self.pos[1], self.extra_vel_y, self.floor]
                .iter()
                .any(|x| !x.is_finite())
        {
            return None;
        }
        let vertical_seed = rng::random_u16(prev_rng);
        let speed_seed = rng::random_u16(vertical_seed);
        let mut launch = CoinLaunch {
            pos: [0., self.pos[1], 0.],
            forward_vel: coin_random_speed(speed_seed),
            vel_y: (coin_random_speed(vertical_seed) + 30.) + self.extra_vel_y,
            yaw: rng::random_u16(speed_seed),
        };
        let direction = angles.direction(launch.yaw);
        let mut speed = launch.forward_vel;
        let velocity: Vec<_> = (0..frames)
            .map(|_| coin_velocity(direction, &mut speed))
            .collect();
        launch.pos[0] = inverse_translation(point[0], &velocity, 0)?;
        launch.pos[2] = inverse_translation(point[2], &velocity, 1)?;
        let (end, tangible) = coin_position(angles, launch, self.floor, frames);
        (end == point && tangible).then_some(launch)
    }
}

fn inverse_translation(goal: f32, velocity: &[[f32; 2]], axis: usize) -> Option<f32> {
    let forward = |start| velocity.iter().fold(start, |p, step| p + step[axis]);
    let approximate = velocity.iter().rev().fold(goal, |p, step| p - step[axis]);
    if approximate.abs() <= 8192. && forward(approximate) == goal {
        return Some(approximate);
    }
    // Rounded additions can erase bits. Find a representable preimage in
    // the main universe using the monotonic forward map on ordered floats.
    let order = |f: f32| {
        let b = f.to_bits();
        if f.is_sign_negative() {
            !b
        } else {
            b ^ (1 << 31)
        }
    };
    let value = |b: u32| f32::from_bits(if b < (1 << 31) { !b } else { b ^ (1 << 31) });
    let (mut lo, mut hi) = (order(-8192.), order(8192.));
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if forward(value(mid)) < goal {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    let start = value(lo);
    (forward(start) == goal).then_some(start)
}

fn coin_random_speed(seed: u16) -> f32 {
    f32::from(seed) * (10. / 65536.)
}

fn coin_velocity([sx, sz]: [f32; 2], speed: &mut f32) -> [f32; 2] {
    let drag = |v: f32| {
        let decel = (f64::from(v * v) * (10_f64 * 0.0001)) as f32;
        let speed = v.abs() - decel;
        if speed < 0.001 { 0. } else { speed.copysign(v) }
    };
    let (vx, vz) = (drag(*speed * sx), drag(*speed * sz));
    *speed = (vx * vx + vz * vz).sqrt();
    [vx, vz]
}

// bhv_coin_loop calls cur_obj_move_standard(-62). The similarly named
// cur_obj_move_using_fvel_and_gravity has no floor response or fall-speed cap.
fn coin_position(
    angles: ObjectAngles<'_>,
    launch: CoinLaunch,
    floor: f32,
    frames: u16,
) -> (Point, bool) {
    let mut pos = launch.pos;
    let (mut speed, mut vy) = (launch.forward_vel, launch.vel_y);
    let direction = angles.direction(launch.yaw);
    let (mut landed, mut grounded, mut tangible) = (false, false, false);
    let mut bounce = -0.7;
    for _ in 0..frames {
        let [vx, vz] = coin_velocity(direction, &mut speed);
        pos[0] += vx;
        pos[2] += vz;
        vy = (vy - 4.).max(-78.);
        pos[1] += vy;
        if pos[1] < floor {
            if !grounded {
                grounded = landed;
                landed = !landed;
            }
            pos[1] = floor;
            if vy < 0. {
                vy *= bounce;
            }
        } else {
            landed = false;
            grounded = false;
        }
        if grounded {
            bounce = 0.;
        }
        tangible |= vy < 0.;
    }
    (pos, tangible)
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Enemy {
    Goomba,
    Bobomb,
    Bully,
    Boo,
    Spindrift,
}

impl Enemy {
    fn from_behavior(name: &str) -> Option<Self> {
        Some(match name {
            "bhvGoomba" => Self::Goomba,
            "bhvBobomb" => Self::Bobomb,
            "bhvSmallBully" | "bhvBigBully" | "bhvBigChillBully" => Self::Bully,
            "bhvBoo"
            | "bhvGhostHuntBoo"
            | "bhvMerryGoRoundBoo"
            | "bhvGhostHuntBigBoo"
            | "bhvBalconyBigBoo"
            | "bhvMerryGoRoundBigBoo" => Self::Boo,
            "bhvSpindrift" => Self::Spindrift,
            _ => return None,
        })
    }
}

/// One collision-free chase update. The caller supplies the displacement
/// speed after drag and the vertical change for this branch. A zero turn rate
/// represents a locked yaw (e.g. the running phase of a Bully).
#[derive(Clone, Copy, Debug)]
pub struct ChaseStep {
    pub yaw: u16,
    pub turn_rate: u16,
    pub speed: f32,
    pub dy: f32,
}

/// Mario's allowed engine bearings for a fixed turn from an incoming yaw.
/// Endpoint saturation admits an entire arc, including the -0x8000 tie.
#[derive(Clone, Copy, Debug)]
pub struct TurnCone {
    pub incoming: u16,
    pub outgoing: u16,
    pub rate: u16,
}

impl TurnCone {
    fn reachable(self) -> bool {
        self.rate < 0x8000
            && self
                .outgoing
                .wrapping_sub(self.incoming)
                .cast_signed()
                .unsigned_abs()
                <= self.rate
    }

    pub fn contains(self, bearing: u16) -> bool {
        if !self.reachable() {
            return false;
        }
        let rate = self.rate as i16;
        let delta = bearing.wrapping_sub(self.incoming).cast_signed();
        self.incoming.wrapping_add_signed(delta.clamp(-rate, rate)) == self.outgoing
    }

    fn headings(self) -> [u16; 3] {
        let delta = self.outgoing.wrapping_sub(self.incoming).cast_signed();
        let extra = if delta.unsigned_abs() == self.rate && self.rate != 0 {
            delta.signum() * ((0x7fff - i32::from(self.rate)) as i16 / 3)
        } else {
            0
        };
        [
            self.outgoing,
            self.outgoing.wrapping_add_signed(extra),
            self.outgoing.wrapping_add_signed(extra * 2),
        ]
    }
}

#[derive(Clone, Copy, Debug)]
pub struct EnemyPose {
    pub pos: Point,
    pub yaw: u16,
}

/// Backward constraint on Mario during one chase update.
#[derive(Clone, Copy, Debug)]
pub struct LureWindow {
    pub enemy: Enemy,
    pub pose: EnemyPose,
    pub turn_origin: Point,
    pub home: Point,
    pub load_radius: f32,
    pub cone: TurnCone,
}

impl LureWindow {
    pub fn contains(self, angles: ObjectAngles<'_>, mario: Point) -> bool {
        let home_xz = dist(mario, [self.home[0], mario[1], self.home[2]]);
        let active = match self.enemy {
            Enemy::Goomba => dist(mario, self.pose.pos) < 500.,
            Enemy::Bobomb => true, // the 400u home gate applies to patrol -> chase
            Enemy::Bully => dist(mario, [self.home[0], self.pose.pos[1], self.home[2]]) < 1000.,
            Enemy::Boo => home_xz <= 1500., // visible chase branch
            Enemy::Spindrift => home_xz <= 1000. && dist(mario, self.pose.pos) > 300.,
        };
        active
            && dist(mario, self.home) < self.load_radius
            && self.cone.contains(angles.bearing(self.turn_origin, mario))
    }

    /// When visible, Boo only keeps chasing if Mario's bearing or facing
    /// passes its gaze test. The caller supplies the visible chase phase.
    pub fn contains_facing(self, angles: ObjectAngles<'_>, mario: Point, facing: u16) -> bool {
        let angle_diff = |heading: u16| {
            heading
                .wrapping_sub(self.cone.incoming)
                .cast_signed()
                .unsigned_abs()
        };
        self.contains(angles, mario)
            && (self.enemy != Enemy::Boo
                || angle_diff(angles.bearing(self.turn_origin, mario)) > 0x1568
                || angle_diff(facing) < 0x6b58)
    }

    fn volumes(
        self,
        angles: ObjectAngles<'_>,
        mem: &[u8],
        mario: Point,
        fits: impl Fn(Point) -> bool,
    ) -> Vec<Volume> {
        let mut volumes = Vec::new();
        let radii = if self.enemy == Enemy::Spindrift {
            [325., 425., 600.]
        } else {
            [170., 260., 400.]
        };
        let samples = self.cone.headings().into_iter().flat_map(|yaw| {
            let [x, z] = angles.direction(yaw);
            radii.map(|r| add(self.turn_origin, [x * r, 0., z * r]))
        });
        for mut p in std::iter::once(mario).chain(samples) {
            let Some(floor) = geo::floor_at(mem, p[0], p[1] + 200., p[2]) else {
                continue;
            };
            p[1] = floor.y;
            if fits(p) {
                // A snapped heading can have a very narrow bearing preimage.
                // Use a verified point if even a small box crosses its edge.
                let half = [2., 2., 2.];
                let interior = (0..8).all(|signs| {
                    let corner = std::array::from_fn(|i| {
                        p[i] + if signs & (1 << i) != 0 { 2. } else { -2. }
                    });
                    fits(corner)
                });
                volumes.push(Volume::cuboid(p, if interior { half } else { [0.; 3] }));
            }
        }
        volumes
    }
}

/// Invert a known chase branch back from its requested terminal pose. Each
/// step specifies the post-frame yaw. The windows are returned in input order.
pub fn invert_chase(
    angles: ObjectAngles<'_>,
    enemy: Enemy,
    home: Point,
    load_radius: f32,
    start_yaw: u16,
    end: EnemyPose,
    steps: &[ChaseStep],
) -> Option<Vec<LureWindow>> {
    if steps.last()?.yaw != end.yaw
        || !load_radius.is_finite()
        || load_radius <= 0.
        || end.pos.into_iter().chain(home).any(|v| !v.is_finite())
    {
        return None;
    }
    let mut post = end.pos;
    let mut windows = Vec::with_capacity(steps.len());
    for (index, step) in steps.iter().enumerate().rev() {
        let incoming = index.checked_sub(1).map_or(start_yaw, |i| steps[i].yaw);
        let cone = TurnCone {
            incoming,
            outgoing: step.yaw,
            rate: step.turn_rate,
        };
        if !cone.reachable() || !step.speed.is_finite() || !step.dy.is_finite() {
            return None;
        }
        // object_step precedes obj_turn_toward_object only in Bob-omb chase.
        let after_move = enemy == Enemy::Bobomb;
        let [x, z] = angles.direction(if after_move { incoming } else { step.yaw });
        let pos = sub(post, [x * step.speed, step.dy, z * step.speed]);
        windows.push(LureWindow {
            enemy,
            pose: EnemyPose { pos, yaw: incoming },
            turn_origin: if after_move { post } else { pos },
            home,
            load_radius,
            cone,
        });
        post = pos;
    }
    windows.reverse();
    Some(windows)
}

fn chase_step(enemy: Enemy, o: &Obj, mem: &[u8], frame: u16) -> Option<(u16, f32)> {
    let addr = object_address(o);
    let w = |off| word(mem, addr + off);
    let timer = (w(OBJ_oTimer)? as i32).saturating_add(i32::from(frame));
    Some(match (enemy, o.action) {
        (Enemy::Goomba, 0) if w(0x108)? == 0 && f32::from_bits(w(0x10c)?) > 2. => {
            (0x200, f32::from_bits(w(OBJ_oForwardVel)?))
        }
        (Enemy::Bobomb, 2) => (0x800, 20.),
        (Enemy::Bully, 1) => {
            let small = o.bhv_name() == "bhvSmallBully";
            let limit = if small { 31 } else { 36 };
            let phase = if timer <= limit {
                timer
            } else {
                1 + (timer - 1) % limit
            };
            if phase < 10 {
                (0x1000, 3.)
            } else {
                (0, if small { 20. } else { 30. })
            }
        }
        (Enemy::Boo, 1) if timer > 0 && o.interact_type != 0 => (
            0x180 + (w(0x1b0)? as u16).min(127),
            f32::from_bits(w(OBJ_oForwardVel)?),
        ),
        (Enemy::Spindrift, 0) => {
            let speed = f32::from_bits(w(OBJ_oForwardVel)?);
            let step = f32::from(frame) + 1.;
            (0x400, speed + (4. - speed).clamp(-step, step))
        }
        _ => return None,
    })
}

struct EnemyLure {
    zone: (u16, u8),
    id: ObjId,
    slot: u16,
    target: EnemyPose,
    volumes: Vec<Volume>,
    collision: Collision,
    weight: f64,
    hold_frames: usize,
}

impl EnemyLure {
    fn live<'a>(&self, st: &'a St) -> Option<&'a Obj> {
        st.objects()
            .iter()
            .find(|o| o.id == self.id && o.slot == self.slot && o.held_state == 0)
    }
}

impl Objective for EnemyLure {
    fn kind(&self) -> &'static str {
        "Inverse::EnemyLure"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("EnemyLure {} {:?}", self.id, self.target)
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn base_criteria(&self, st: &St) -> bool {
        matches!(self.eta(st, st, &mut Mem::default()), Eta::Frames(_))
    }
    fn eta(&self, st: &St, _: &St, _: &mut Mem) -> Eta {
        if st.zone() != self.zone {
            return Eta::Lost;
        }
        let Some(o) = self.live(st) else {
            return Eta::Lost;
        };
        let position_error = dist(o.pos, self.target.pos);
        let yaw_error = self
            .target
            .yaw
            .wrapping_sub(o.yaw as u16)
            .cast_signed()
            .unsigned_abs();
        if position_error <= 12. && yaw_error <= 0x100 {
            Eta::Done
        } else {
            let approach = self.steer_target(st).map_or(0., |p| dist(st.pos, p));
            Eta::Frames(
                frames_for(position_error)
                    + frames_for(approach) * 0.5
                    + f64::from(yaw_error) / 512.
                    + 0.01,
            )
        }
    }
    fn steer_target(&self, st: &St) -> Option<Point> {
        self.volumes
            .iter()
            .map(|v| v.project(st.pos))
            .min_by(|a, b| dist(st.pos, *a).total_cmp(&dist(st.pos, *b)))
    }
    fn gen0_seeds(&self, st: &St) -> Vec<Vec<GamePad>> {
        self.gen0_seeds_with_buttons(st, Default::default())
    }
    fn gen0_seeds_with_buttons(&self, st: &St, buttons: obrrt_core::ButtonConstraints) -> Vec<Vec<GamePad>> {
        let mut seeds = Vec::new();
        let hold = || std::iter::repeat_n(buttons.apply(GamePad::default()), self.hold_frames);
        if self.volumes.iter().any(|v| v.contains(st.pos)) {
            seeds.push(hold().collect());
        }
        seeds.extend(
            self.volumes
                .iter()
                .take(3)
                .flat_map(|v| solver::constrained(st, v.center(), &self.collision, BoundKind::InverseGoTo, buttons))
                .map(|mut pads| {
                    pads.extend(hold());
                    pads
                }),
        );
        seeds
    }
}

use std::sync::atomic::{AtomicU64, Ordering};

/// Process-wide diagnostic counters for `Inverse::EnemyLure` bindings, surfacing
/// why an `EnemyPose` binding failed to bind (especially `divergence > 100.0`!).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct EnemyLureBindStats {
    pub attempts: u64,
    pub bound: u64,
    pub rejected_divergence: u64,
    pub rejected_no_actor: u64,
    pub rejected_other: u64,
    /// Minimum rejected divergence in tenths of a unit (`u64::MAX` when none rejected).
    pub min_rejected_divergence_tenths: u64,
}

impl EnemyLureBindStats {
    pub fn min_rejected_divergence(&self) -> Option<f32> {
        (self.min_rejected_divergence_tenths != u64::MAX)
            .then_some(self.min_rejected_divergence_tenths as f32 / 10.0)
    }
}

static ENEMY_LURE_ATTEMPTS: AtomicU64 = AtomicU64::new(0);
static ENEMY_LURE_BOUND: AtomicU64 = AtomicU64::new(0);
static ENEMY_LURE_REJECT_DIV: AtomicU64 = AtomicU64::new(0);
static ENEMY_LURE_REJECT_NO_ACTOR: AtomicU64 = AtomicU64::new(0);
static ENEMY_LURE_REJECT_OTHER: AtomicU64 = AtomicU64::new(0);
static ENEMY_LURE_MIN_DIV_TENTHS: AtomicU64 = AtomicU64::new(u64::MAX);

pub fn bind_stats() -> EnemyLureBindStats {
    EnemyLureBindStats {
        attempts: ENEMY_LURE_ATTEMPTS.load(Ordering::Relaxed),
        bound: ENEMY_LURE_BOUND.load(Ordering::Relaxed),
        rejected_divergence: ENEMY_LURE_REJECT_DIV.load(Ordering::Relaxed),
        rejected_no_actor: ENEMY_LURE_REJECT_NO_ACTOR.load(Ordering::Relaxed),
        rejected_other: ENEMY_LURE_REJECT_OTHER.load(Ordering::Relaxed),
        min_rejected_divergence_tenths: ENEMY_LURE_MIN_DIV_TENTHS.load(Ordering::Relaxed),
    }
}

pub fn reset_bind_stats() {
    ENEMY_LURE_ATTEMPTS.store(0, Ordering::Relaxed);
    ENEMY_LURE_BOUND.store(0, Ordering::Relaxed);
    ENEMY_LURE_REJECT_DIV.store(0, Ordering::Relaxed);
    ENEMY_LURE_REJECT_NO_ACTOR.store(0, Ordering::Relaxed);
    ENEMY_LURE_REJECT_OTHER.store(0, Ordering::Relaxed);
    ENEMY_LURE_MIN_DIV_TENTHS.store(u64::MAX, Ordering::Relaxed);
}

pub(super) fn bind(st: &St, mem: &[u8], binding: &BoundDirective) -> Option<Box<dyn Objective>> {
    if !st.controllable() {
        return None;
    }
    let TargetVolume::EnemyPose {
        behavior,
        pos,
        yaw,
        frames,
    } = &binding.target
    else {
        return None;
    };
    ENEMY_LURE_ATTEMPTS.fetch_add(1, Ordering::Relaxed);
    let target = EnemyPose {
        pos: *pos,
        yaw: *yaw,
    };
    let Some(enemy) = Enemy::from_behavior(behavior) else {
        ENEMY_LURE_REJECT_OTHER.fetch_add(1, Ordering::Relaxed);
        return None;
    };
    let Some(angles) = ObjectAngles::from_memory(mem) else {
        ENEMY_LURE_REJECT_OTHER.fetch_add(1, Ordering::Relaxed);
        return None;
    };
    let mut saw_actor = false;
    let mut div_rejected: Option<f32> = None;
    let found = st
        .objects()
        .iter()
        .filter(|o| o.bhv_name() == behavior && o.held_state == 0 && binding.actor_slot.is_none_or(|slot| slot == o.slot))
        .filter_map(|o| {
            saw_actor = true;
            let addr = object_address(o);
            let flags = word(mem, addr + OBJ_activeFlags)? as u16;
            if flags & (0x0002 | 0x0008) != 0 {
                // far away or in a different room
                return None;
            }
            let mut yaw = word(mem, addr + OBJ_oMoveAngleYaw)? as u16;
            let start_yaw = yaw;
            let steps: Vec<_> = (0..*frames)
                .map(|f| {
                    let (rate, speed) = chase_step(enemy, o, mem, f)?;
                    let delta = target.yaw.wrapping_sub(yaw).cast_signed();
                    let rate_signed = rate as i16;
                    yaw = yaw.wrapping_add_signed(delta.clamp(-rate_signed, rate_signed));
                    Some(ChaseStep {
                        yaw,
                        turn_rate: rate,
                        speed,
                        dy: (target.pos[1] - o.pos[1]) / f32::from(*frames),
                    })
                })
                .collect::<Option<_>>()?;
            let mut windows =
                invert_chase(angles, enemy, o.home, 4000., start_yaw, target, &steps)?;
            let divergence = dist(windows[0].pose.pos, o.pos);
            if divergence > 100. {
                div_rejected = Some(div_rejected.map_or(divergence, |d| d.min(divergence)));
                return None;
            }
            let drift = sub(o.pos, windows[0].pose.pos);
            for window in &mut windows {
                window.turn_origin = add(window.turn_origin, drift);
                window.pose.pos = add(window.pose.pos, drift);
            }
            let mut volumes = windows[0].volumes(angles, mem, st.pos, |p| {
                windows
                    .iter()
                    .all(|w| w.contains_facing(angles, p, st.yaw as u16))
            });
            volumes.sort_by(|a, b| dist(a.center(), st.pos).total_cmp(&dist(b.center(), st.pos)));
            (!volumes.is_empty()).then_some((o.id, o.slot, volumes, divergence))
        })
        .min_by(|a, b| a.3.total_cmp(&b.3))
        .map(|(id, slot, v, _)| (id, slot, v));
    let Some((id, slot, volumes)) = found else {
        if let Some(d) = div_rejected {
            ENEMY_LURE_REJECT_DIV.fetch_add(1, Ordering::Relaxed);
            let tenths = (d * 10.0).round().clamp(0.0, (u64::MAX - 1) as f32) as u64;
            ENEMY_LURE_MIN_DIV_TENTHS.fetch_min(tenths, Ordering::Relaxed);
        } else if !saw_actor {
            ENEMY_LURE_REJECT_NO_ACTOR.fetch_add(1, Ordering::Relaxed);
        } else {
            ENEMY_LURE_REJECT_OTHER.fetch_add(1, Ordering::Relaxed);
        }
        return None;
    };
    ENEMY_LURE_BOUND.fetch_add(1, Ordering::Relaxed);
    geo::want_static_floors();
    geo::observe_floors(mem, st);
    Some(Box::new(EnemyLure {
        zone: st.zone(),
        id,
        slot,
        target,
        volumes,
        collision: Collision::from_memory(st, mem),
        weight: binding.weight,
        hold_frames: usize::from(*frames),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    fn tables() -> (Vec<u8>, Vec<u8>) {
        use std::f64::consts::TAU;
        let sine = (0..5120)
            .flat_map(|i| (((i % 4096) as f64 * (TAU / 4096.)).sin() as f32).to_le_bytes())
            .collect();
        let arctan = (0..=1024)
            .flat_map(|i| {
                (((i as f64 / 1024.).atan() * (65536. / TAU)).round() as u16).to_le_bytes()
            })
            .collect();
        (sine, arctan)
    }

    #[test]
    fn position_and_rng_match_a_jp_loot_coin_through_its_first_bounce() {
        // THI V077, spawn at 98,124. The post-bounce sample was observed
        // after frame 98,153 on the 129,993-input JP master.
        let (sine, arctan) = tables();
        let angles = ObjectAngles {
            sine: &sine,
            arctan: &arctan,
        };
        let drop = CoinDrop {
            pos: [
                f32::from_bits(0xc55d742f),
                -511.,
                f32::from_bits(0x452e0e79),
            ],
            extra_vel_y: 20.,
            floor: -511.,
        };
        let launch = CoinLaunch {
            pos: drop.pos,
            yaw: 48097,
            forward_vel: 9.402771,
            vel_y: 59.028473,
        };
        let first = [
            f32::from_bits(0xc55e0875),
            f32::from_bits(0xc3e3fc5b),
            f32::from_bits(0x452dff48),
        ];
        assert_eq!(coin_position(angles, launch, drop.floor, 1), (first, false));
        assert!(
            drop.preimages(angles, &Volume::cuboid(first, [0.; 3]), 1)
                .is_empty()
        );
        let bounce = [-3782.2925, -511., 2760.4377];
        let after_bounce = [-3789.5981, -475.11993, 2759.6907];
        assert_eq!(
            coin_position(angles, launch, drop.floor, 29),
            (bounce, true)
        );
        assert_eq!(
            coin_position(angles, launch, drop.floor, 30),
            (after_bounce, true)
        );
        let grab = Volume::cuboid(after_bounce, [0.; 3]);
        assert_eq!(
            drop.launch_for_point(angles, after_bounce, 30, 0xb80e),
            Some(launch)
        );
        let preimages = drop.preimages(angles, &grab, 30);
        assert!(
            preimages
                .iter()
                .any(|p| p.launch == launch && p.prev_rng == [0xb80e])
        );
        assert!(drop.preimages(angles, &grab, 29).is_empty());
    }

    #[test]
    fn one_update_can_invert_a_tangible_drop_and_recover_reset_preimages() {
        let (sine, arctan) = tables();
        let angles = ObjectAngles {
            sine: &sine,
            arctan: &arctan,
        };
        let drop = CoinDrop {
            pos: [100., 20., 30.],
            extra_vel_y: -40.,
            floor: 0.,
        };
        let vertical = rng::random_u16(0);
        let speed = rng::random_u16(vertical);
        let launch = CoinLaunch {
            pos: drop.pos,
            yaw: rng::random_u16(speed),
            forward_vel: coin_random_speed(speed),
            vel_y: (coin_random_speed(vertical) + 30.) + drop.extra_vel_y,
        };
        let (pos, tangible) = coin_position(angles, launch, 0., 1);
        assert!(tangible);
        let preimages = drop.preimages(angles, &Volume::cuboid(pos, [0.; 3]), 1);
        assert!(
            preimages.iter().any(|p| p.launch == launch
                && p.prev_rng.contains(&0)
                && p.prev_rng.contains(&22026))
        );
    }

    #[test]
    fn backward_chase_windows_capture_order_aggro_load_and_wrapped_turns() {
        let (sine, arctan) = tables();
        let angles = ObjectAngles {
            sine: &sine,
            arctan: &arctan,
        };
        for (enemy, distance) in [
            (Enemy::Goomba, 250.),
            (Enemy::Bobomb, 500.),
            (Enemy::Bully, 250.),
            (Enemy::Boo, 250.),
            (Enemy::Spindrift, 450.),
        ] {
            let steps = [ChaseStep {
                yaw: 0,
                turn_rate: 0x200,
                speed: 20.,
                dy: 0.,
            }; 3];
            let start_yaw = 0xff00;
            let [x, z] = angles.direction(start_yaw);
            let end = EnemyPose {
                pos: if enemy == Enemy::Bobomb {
                    [20. * x, 0., 40. + 20. * z]
                } else {
                    [0., 0., 60.]
                },
                yaw: 0,
            };
            let windows =
                invert_chase(angles, enemy, [0.; 3], 4000., start_yaw, end, &steps).unwrap();
            assert!(dist(windows[0].pose.pos, [0.; 3]) < 0.001);
            for window in windows {
                let target = add(window.turn_origin, [0., 0., distance]);
                assert!(window.contains(angles, target), "{enemy:?}");
                assert!(window.contains_facing(angles, target, 0));
                assert_eq!(
                    window.contains_facing(angles, target, 0x8000),
                    enemy != Enemy::Boo
                );
                assert!(!window.contains(angles, add(target, [1., 0., 0.])));
                assert!(!window.contains(angles, add(window.turn_origin, [0., 0., 4100.])));
                if enemy == Enemy::Spindrift {
                    assert!(!window.contains(angles, add(window.turn_origin, [0., 0., 250.])));
                }
            }
        }
        let saturated = TurnCone {
            incoming: 0xff00,
            outgoing: 0x100,
            rate: 0x200,
        };
        assert!(saturated.contains(0x100) && saturated.contains(0x4000));
        assert!(!saturated.contains(0x00ff) && !saturated.contains(0x7f00));
        let negative = TurnCone {
            incoming: 0,
            outgoing: 0xfe00,
            rate: 0x200,
        };
        assert!(negative.contains(0x8000));
        assert!(
            !TurnCone {
                outgoing: 0xfdff,
                ..negative
            }
            .reachable()
        );
    }

    #[test]
    fn bound_lure_seeds_hold_only_while_the_live_enemy_can_reach_the_pose() {
        let a = addrs();
        let mut memory = vec![
            0;
            a.gObjectPool
                .max(a.gStaticSurfacePartition)
                .max(a.gDynamicSurfacePartition) as usize
                + 65536
        ];
        let (sine, arctan) = tables();
        memory[a.gSineTable as usize..a.gSineTable as usize + sine.len()].copy_from_slice(&sine);
        memory[a.gArctanTable as usize..a.gArctanTable as usize + arctan.len()]
            .copy_from_slice(&arctan);
        let put = |memory: &mut [u8], at: usize, word: u32| {
            memory[at..at + 4].copy_from_slice(&word.to_le_bytes())
        };
        let head = a.gStaticSurfacePartition as usize + (8 * 16 + 8) * SPATIAL_PARTITION_CELL_SIZE;
        put(&mut memory, head, 0x2000);
        put(&mut memory, 0x2004, 0x3000);
        put(&mut memory, 0x3000 + SURFACE_normal_y, 1_f32.to_bits());
        for (i, value) in [-1000i16, 0, -1000, 0, 0, 1200, 1000, 0, -1000]
            .into_iter()
            .enumerate()
        {
            let at = 0x300a + 2 * i;
            memory[at..at + 2].copy_from_slice(&value.to_le_bytes());
        }

        let bhv = obrrt_core::bhv_addr("bhvBobomb").unwrap();
        let mut enemy = Obj {
            id: ObjId { bhv, home: [0; 3] },
            slot: 1,
            bhv,
            pos: [0.; 3],
            home: [0.; 3],
            action: 2,
            interact_type: 0,
            interact_status: 0,
            health: 0,
            value: 0,
            loot_coins: 1,
            beh_params: 0,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        };
        let mut state = St {
            level: 9,
            area: 1,
            action: ACT_IDLE,
            dialog: -1,
            menu_mode: -1,
            pos: [0., 0., 260.],
            objects: Some(Arc::new(vec![enemy.clone()])),
            ..Default::default()
        };
        let binding = BoundDirective {
            kind: BoundKind::EnemyLure,
            weight: 2.,
            next_target: None,
            min_speed: None,
            target_yaw: None,
            actor_slot: None,
            required_action: None,
            target: TargetVolume::EnemyPose {
                behavior: "bhvBobomb".into(),
                pos: [0., 0., 60.],
                yaw: 0,
                frames: 3,
            },
        };
        let objective = super::super::bind(&state, &memory, &binding, None).unwrap();
        assert_eq!(objective.kind(), "Inverse::EnemyLure");
        assert_eq!(objective.steer_target(&state), Some(state.pos));
        assert_eq!(objective.gen0_seeds(&state)[0], vec![GamePad::default(); 3]);
        let mask = obrrt_core::ButtonConstraints::new(obrrt_core::buttons::A_BUTTON, 0).unwrap();
        let plans = objective.gen0_seeds_with_buttons(&state, mask);
        assert!(!plans.is_empty() && plans.iter().flatten().all(|p| p.button & mask.forbid == 0));
        let wrong_slot = BoundDirective { actor_slot: Some(27), ..binding.clone() };
        assert!(super::super::bind(&state, &memory, &wrong_slot, None).is_none());
        assert!(!objective.eta(&state, &state, &mut Mem::default()).done());
        enemy.pos[2] = 60.;
        state.objects = Some(Arc::new(vec![enemy]));
        assert!(objective.eta(&state, &state, &mut Mem::default()).done());
        state.objects = None;
        assert!(matches!(
            objective.eta(&state, &state, &mut Mem::default()),
            Eta::Lost
        ));
        assert!(super::super::bind(&state, &memory, &binding, None).is_none());
    }

    #[test]
    fn big_boo_behaviors_map_to_boo_enemy_and_bind_lure() {
        for name in [
            "bhvGhostHuntBigBoo",
            "bhvBalconyBigBoo",
            "bhvMerryGoRoundBigBoo",
        ] {
            assert_eq!(Enemy::from_behavior(name), Some(Enemy::Boo));
        }

        // Verify bhvGhostHuntBigBoo can be bound with Inverse::EnemyLure.
        let a = addrs();
        let mut memory = vec![
            0;
            a.gObjectPool
                .max(a.gStaticSurfacePartition)
                .max(a.gDynamicSurfacePartition) as usize
                + 65536
        ];
        let (sine, arctan) = tables();
        memory[a.gSineTable as usize..a.gSineTable as usize + sine.len()].copy_from_slice(&sine);
        memory[a.gArctanTable as usize..a.gArctanTable as usize + arctan.len()]
            .copy_from_slice(&arctan);
        let put = |memory: &mut [u8], at: usize, word: u32| {
            memory[at..at + 4].copy_from_slice(&word.to_le_bytes())
        };
        let head = a.gStaticSurfacePartition as usize + (8 * 16 + 8) * SPATIAL_PARTITION_CELL_SIZE;
        put(&mut memory, head, 0x2000);
        put(&mut memory, 0x2004, 0x3000);
        put(&mut memory, 0x3000 + SURFACE_normal_y, 1_f32.to_bits());
        for (i, value) in [-1000i16, 0, -1000, 0, 0, 1200, 1000, 0, -1000]
            .into_iter()
            .enumerate()
        {
            let at = 0x300a + 2 * i;
            memory[at..at + 2].copy_from_slice(&value.to_le_bytes());
        }

        let bhv = obrrt_core::bhv_addr("bhvGhostHuntBigBoo").unwrap();
        let enemy = Obj {
            id: ObjId { bhv, home: [0; 3] },
            slot: 1,
            bhv,
            pos: [0., 60., 0.],
            home: [0., 60., 0.],
            action: 1,
            interact_type: 1,
            interact_status: 0,
            health: 1,
            value: 0,
            loot_coins: 0,
            beh_params: 0,
            held_state: 0,
            intangible_timer: 0, timer: 0,
            yaw: 0,
            pitch_roll: [0; 2],
            pyramid_normal: [0., 1., 0.], pyramid_mario_on_platform: 0, forward_vel: 0.,
            raw_1ac: [0; 4],
        };
        let obj_addr = object_address(&enemy);
        memory[obj_addr + OBJ_oTimer..obj_addr + OBJ_oTimer + 4]
            .copy_from_slice(&10u32.to_le_bytes());
        memory[obj_addr + OBJ_oForwardVel..obj_addr + OBJ_oForwardVel + 4]
            .copy_from_slice(&6.0f32.to_bits().to_le_bytes());
        let state = St {
            level: 4,
            area: 1,
            action: ACT_IDLE,
            dialog: -1,
            menu_mode: -1,
            pos: [0., 60., 300.],
            yaw: 0, // facing away from Big Boo so it chases
            objects: Some(Arc::new(vec![enemy])),
            ..Default::default()
        };
        // Forward-simulate 3 frames of Boo chase to get an exact reachable target pose.
        let binding = BoundDirective {
            kind: BoundKind::EnemyLure,
            weight: 3.,
            next_target: None,
            min_speed: None,
            target_yaw: None,
            actor_slot: None,
            required_action: None,
            target: TargetVolume::EnemyPose {
                behavior: "bhvGhostHuntBigBoo".into(),
                pos: [0., 60., 18.],
                yaw: 0,
                frames: 3,
            },
        };
        let obj = super::super::bind(&state, &memory, &binding, None);
        assert!(obj.is_some(), "bhvGhostHuntBigBoo should bind via Enemy::Boo");
        assert_eq!(obj.unwrap().kind(), "Inverse::EnemyLure");

        // Verify divergence > 100.0 rejection counter increments cleanly when target is far away!
        let before = bind_stats();
        let far_binding = BoundDirective {
            target: TargetVolume::EnemyPose {
                behavior: "bhvGhostHuntBigBoo".into(),
                pos: [500., 60., 500.],
                yaw: 0,
                frames: 3,
            },
            ..binding
        };
        assert!(super::super::bind(&state, &memory, &far_binding, None).is_none());
        let after = bind_stats();
        assert!(after.attempts > before.attempts);
        assert!(after.rejected_divergence > before.rejected_divergence);
        assert!(after.min_rejected_divergence().is_some_and(|d| d > 100.0));
    }
}

//! `Tech::ShellRejump` (`shellrejump`): preserve `> 64.0 u/f` Koopa Shell air speed
//! across landings by firing a 1-frame `A_BUTTON` press on the exact landing frame
//! into `ACT_RIDING_SHELL_GROUND` (`0x2081_0446`).
//!
//! Physics (`mario_actions_moving.c:1214-1230`, `update_shell_speed:386-388`):
//! - In `act_riding_shell_ground`, `if (m->input & INPUT_A_PRESSED)` transitions
//!   immediately to `ACT_RIDING_SHELL_JUMP` **before** `update_shell_speed` clamps
//!   `m->forwardVel` down to `64.0f`.
//! - Missing that single 1-frame `A` press drops Mario from `66–72 u/f` back to
//!   `64.0` (e.g. `LLL:100c` `f=67231` / `f=67777`, worth `~18f`).
//! - Because `INPUT_A_PRESSED` requires a rising edge, the overlay clears `A_BUTTON`
//!   during descent / approach in `ACT_RIDING_SHELL_JUMP` / `ACT_RIDING_SHELL_FALL`,
//!   forces fresh `A_BUTTON` on `ACT_RIDING_SHELL_GROUND` (and suppresses accidental
//!   `Z_TRIG` dismount), while leaving stick steering and `C-Up` / camera buttons
//!   completely free for the GA to route through coin lines at `66–72 u/f`.

use std::f32::consts::TAU;
use std::sync::Arc;

use obrrt_core::buttons::{A_BUTTON, Z_TRIG};
use obrrt_core::layout::INTERACT_COIN;
use obrrt_core::{DenseKeep, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, Precision, St, dist};

/// `ACT_RIDING_SHELL_GROUND` (include/sm64.h).
pub const ACT_RIDING_SHELL_GROUND: u32 = 0x2081_0446;
/// `ACT_RIDING_SHELL_JUMP` (include/sm64.h).
pub const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;
/// `ACT_RIDING_SHELL_FALL` (include/sm64.h).
pub const ACT_RIDING_SHELL_FALL: u32 = 0x0081_089B;

/// Minimum forward speed required to offer `Tech::ShellRejump` (avoids slow-start noise).
pub const MIN_SHELL_SPEED: f32 = 50.0;
/// `update_shell_speed` ground speed clamp (u/frame).
pub const SHELL_GROUND_CAP: f32 = 64.0;

#[inline]
pub fn is_shell_rejump_action(action: u32) -> bool {
    matches!(action, ACT_RIDING_SHELL_GROUND | ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL)
}

/// Apply the 1-frame shell rejump overlay to `g`:
/// - Outside shell actions: pure passthrough `(g, false)`.
/// - On `ACT_RIDING_SHELL_GROUND`: press fresh `A_BUTTON` (`!prev_a_held`) before
///   `update_shell_speed` clamps `fv -> 64.0`, clear `Z_TRIG` (no accidental dismount).
/// - On `ACT_RIDING_SHELL_JUMP` / `ACT_RIDING_SHELL_FALL`: clear `A_BUTTON` when
///   descending (`vel[1] <= 0`) or within `80u` of `floor_y` so landing is guaranteed
///   a clean rising edge for `INPUT_A_PRESSED`; while rising high, preserve genome `A`
///   for hop-height control. Always preserve stick + C-buttons + R/B!
#[inline]
pub fn shell_rejump_pad(s: &St, prev_a_held: bool, g: GamePad) -> (GamePad, bool) {
    if !is_shell_rejump_action(s.action) {
        return (g, false);
    }
    let mut button = g.button & !Z_TRIG;
    match s.action {
        ACT_RIDING_SHELL_GROUND => {
            button &= !A_BUTTON;
            if !prev_a_held {
                button |= A_BUTTON;
            }
        }
        ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL => {
            let near_ground = s.floor_y > -10000.0 && (s.pos[1] - s.floor_y) <= 80.0;
            if s.vel[1] <= 0.0 || near_ground {
                button &= !A_BUTTON;
            }
        }
        _ => {}
    }
    (GamePad::new(button, g.stick_x, g.stick_y), true)
}

/// Reusable `PadOverlay` implementing the 1-frame shell rejump cadence while preserving
/// free stick + C-Up camera steering.
pub fn shell_rejump_overlay() -> PadOverlay {
    PadOverlay::keyed(|traj, played, g| {
        let Some(s) = traj.last() else {
            return (g, false);
        };
        let prev_a_held = played.last().is_some_and(|p| p.button & A_BUTTON != 0);
        shell_rejump_pad(s, prev_a_held, g)
    })
}

pub struct ShellRejump {
    zone: (u16, u8),
    target: [f32; 3],
    start_frame: u32,
    /// Optional incumbent coin curve (`ref_coins[dt]` = incumbent coins at `start_frame + dt`)
    /// so coin-losing rejumps are penalized and the GA stays on the 100-coin line.
    ref_coins: Option<Vec<i16>>,
    key: String,
}

impl ShellRejump {
    pub fn applies(b: &St) -> bool {
        b.alive() && b.controllable() && is_shell_rejump_action(b.action) && b.forward_vel >= MIN_SHELL_SPEED
    }

    fn pick_target(b: &St) -> [f32; 3] {
        // Project 1200u ahead along current shell heading, biasing gently toward a nearby
        // coin line within ±35° ahead if coins are loaded.
        let yaw = b.yaw as f32 * TAU / 65536.0;
        let (fx, fz) = (yaw.sin(), yaw.cos());
        let coin_ahead = b
            .objects()
            .iter()
            .filter(|o| (o.interact_type & INTERACT_COIN) != 0)
            .filter_map(|o| {
                let dx = o.pos[0] - b.pos[0];
                let dz = o.pos[2] - b.pos[2];
                let d = dx.hypot(dz);
                if !(400.0..=1800.0).contains(&d) || (o.pos[1] - b.pos[1]).abs() > 350.0 {
                    return None;
                }
                let cos = (dx * fx + dz * fz) / d;
                (cos >= 0.82).then_some((d, o.pos))
            })
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .map(|(_, p)| p);
        if let Some(p) = coin_ahead {
            return p;
        }
        [b.pos[0] + 1200.0 * fx, b.pos[1], b.pos[2] + 1200.0 * fz]
    }

    pub fn new(b: &St) -> Self {
        let target = Self::pick_target(b);
        let q = |v: f32| (v / 256.0).round() as i32 * 256;
        let key = format!("Tech::ShellRejump ({},{},{})", q(target[0]), q(target[1]), q(target[2]));
        ShellRejump { zone: b.zone(), target, start_frame: b.frame, ref_coins: None, key }
    }

    /// Attach an incumbent reference coin-count curve (`ref_coins[dt]` = incumbent coins at
    /// `start_frame + dt`) so fast rejumps that skip coins on a 100c line are penalized.
    pub fn with_ref_coins(mut self, ref_coins: Vec<i16>) -> Self {
        if !ref_coins.is_empty() {
            self.ref_coins = Some(ref_coins);
        }
        self
    }

    fn coin_delta_vs_ref(&self, s: &St, dt: usize) -> Option<(i16, i16)> {
        let rc = self.ref_coins.as_ref()?;
        if rc.is_empty() {
            return None;
        }
        let exp = rc[dt.min(rc.len() - 1)];
        let deficit = (exp - s.coins).max(0);
        let surplus = (s.coins - exp).max(0);
        Some((deficit, surplus))
    }
}

impl Objective for ShellRejump {
    fn kind(&self) -> &'static str {
        "Tech::ShellRejump"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        self.key.clone()
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        16.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && Self::applies(s)
    }
    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() || !is_shell_rejump_action(s.action) || s.forward_vel < 35.0 {
            return Eta::Lost;
        }
        const SAW_AIR: u32 = 1;
        const REJUMPED_FAST: u32 = 2;
        if matches!(s.action, ACT_RIDING_SHELL_JUMP | ACT_RIDING_SHELL_FALL) {
            mem.flags |= SAW_AIR;
        }
        if (mem.flags & SAW_AIR) != 0
            && s.action == ACT_RIDING_SHELL_JUMP
            && s.prev_action == ACT_RIDING_SHELL_GROUND
            && s.forward_vel > SHELL_GROUND_CAP
        {
            mem.flags |= REJUMPED_FAST;
        }

        let d = dist(s.pos, self.target);
        let start_d = dist(start.pos, self.target);
        let traveled = (start_d - d).max(0.0);
        let dt_u = s.frame.saturating_sub(start.frame) as usize;
        let dt = dt_u as f32;
        let ref_delta = self.coin_delta_vs_ref(s, dt_u);
        let coin_ok_for_done = ref_delta.is_none_or(|(def, _)| def <= 1);

        if (d <= 180.0 && coin_ok_for_done)
            || (traveled >= 750.0
                && coin_ok_for_done
                && s.forward_vel > SHELL_GROUND_CAP
                && (mem.flags & REJUMPED_FAST) != 0
                && dt <= traveled / SHELL_GROUND_CAP + 4.0)
        {
            return Eta::Done;
        }

        // Smooth ETA rewarding distance, preserved speed above 64.0, and 100c coin-line preservation.
        let dist_eta = (d / 68.0) as f64;
        let over_cap = (s.forward_vel - SHELL_GROUND_CAP).max(0.0) as f64;
        let coin_gain = (s.coins - start.coins).max(0) as f64;
        let coin_term = if let Some((deficit, surplus)) = ref_delta {
            (deficit as f64) * 3.5 - (surplus as f64) * 1.5 - coin_gain * 0.5
        } else {
            let dry_streak = if start.coins >= 10
                && (1..=15).contains(&s.course)
                && !s.has_star(s.course, 6)
                && dt >= 25.0
                && s.coins <= start.coins
            {
                ((dt - 25.0) as f64) * 0.08
            } else {
                0.0
            };
            dry_streak - coin_gain * 1.5
        };
        let rejump_bonus = if (mem.flags & REJUMPED_FAST) != 0 { 2.5 } else { 0.0 };
        let eta = (dist_eta - over_cap * 0.45 + coin_term - rejump_bonus).max(0.25);
        Eta::Frames(eta)
    }
    fn done_frames(&self, s: &St, _mem: &Mem) -> f64 {
        let dt = s.frame.saturating_sub(self.start_frame) as usize;
        match self.coin_delta_vs_ref(s, dt) {
            Some((deficit, _)) if deficit > 0 => (deficit as f64) * 4.0,
            _ => 0.0,
        }
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.target)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        Some(shell_rejump_overlay())
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 24, generations: 6, horizon: 120 })
    }
    fn dense_keep(&self) -> DenseKeep {
        DenseKeep::Every { n: 8, air: true }
    }
    fn precision(&self) -> Precision {
        Precision::Precise
    }
    fn kinship(&self) -> u32 {
        16
    }
}

pub fn generate_level(b: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if ShellRejump::applies(b) {
        out.push(Arc::new(ShellRejump::new(b)));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::tech::testkit::{ACT_WALKING, st};
    use obrrt_core::buttons::U_CBUTTONS;
    use obrrt_core::layout::LEVEL_LLL;

    #[test]
    fn shell_rejump_overlay_forces_fresh_a_on_landing_frame_and_preserves_steer_and_cup() {
        let ov = shell_rejump_overlay();
        // Genome holds C-Up (0x0008), Z (accidental dismount), and stick steering.
        let genome = GamePad::new(U_CBUTTONS | Z_TRIG | A_BUTTON, -54, 118);

        // 1. Rising high in ACT_RIDING_SHELL_JUMP: keeps genome A + C-Up + stick, strips Z.
        let mut s_rise = st(LEVEL_LLL, 1, [0.0, 260.0, 0.0], ACT_RIDING_SHELL_JUMP);
        s_rise.floor_y = 0.0;
        s_rise.vel = [0.0, 22.0, 68.0];
        s_rise.forward_vel = 68.0;
        let (p_rise, k_rise) = ov.pad_keyed(&[s_rise.clone()], &[], genome);
        assert!(k_rise);
        assert_ne!(p_rise.button & A_BUTTON, 0, "rising high preserves genome A");
        assert_ne!(p_rise.button & U_CBUTTONS, 0, "must preserve C-Up (0x0008)");
        assert_eq!(p_rise.button & Z_TRIG, 0, "must suppress accidental Z dismount");
        assert_eq!((p_rise.stick_x, p_rise.stick_y), (-54, 118));

        // 2. Descending in ACT_RIDING_SHELL_JUMP: clears A to arm clean rising edge!
        let mut s_desc = s_rise.clone();
        s_desc.pos[1] = 40.0;
        s_desc.vel[1] = -18.0;
        let (p_desc, k_desc) = ov.pad_keyed(&[s_desc.clone()], &[p_rise], genome);
        assert!(k_desc);
        assert_eq!(p_desc.button & A_BUTTON, 0, "descent must release A so landing gets INPUT_A_PRESSED");
        assert_ne!(p_desc.button & U_CBUTTONS, 0, "C-Up stays active during descent");
        assert_eq!((p_desc.stick_x, p_desc.stick_y), (-54, 118));

        // 3. First ACT_RIDING_SHELL_GROUND frame after descent: forces fresh A (0x8008 with C-Up)!
        let mut s_land = s_desc.clone();
        s_land.action = ACT_RIDING_SHELL_GROUND;
        s_land.prev_action = ACT_RIDING_SHELL_JUMP;
        s_land.pos[1] = 0.0;
        s_land.vel[1] = 0.0;
        let genome_no_a = GamePad::new(U_CBUTTONS, -54, 118); // like master's missed 0x0008!
        let (p_land, k_land) = ov.pad_keyed(&[s_land.clone()], &[p_rise, p_desc], genome_no_a);
        assert!(k_land);
        assert_eq!(
            p_land.button,
            A_BUTTON | U_CBUTTONS,
            "landing frame must inject fresh A_BUTTON (0x8008 with C-Up), got {:#06x}",
            p_land.button
        );
        assert_eq!((p_land.stick_x, p_land.stick_y), (-54, 118));

        // 4. If prev frame already held A on ACT_RIDING_SHELL_GROUND: releases 1f to arm rising edge.
        let (p_rearm, _) = ov.pad_keyed(&[s_land.clone()], &[GamePad::new(A_BUTTON, 0, 0)], genome_no_a);
        assert_eq!(p_rearm.button & A_BUTTON, 0);

        // 5. Off shell (walking): pure passthrough!
        let dry = st(LEVEL_LLL, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        let (p_dry, k_dry) = ov.pad_keyed(&[dry], &[], genome);
        assert!(!k_dry);
        assert_eq!(p_dry, genome);
    }

    #[test]
    fn shell_rejump_non_shell_and_slow_non_spam_gate_and_eta_rewards_over_64() {
        // Non-shell walking -> never generates.
        let walk = st(LEVEL_LLL, 1, [0.0, 0.0, 0.0], ACT_WALKING);
        let mut out = Vec::new();
        generate_level(&walk, &mut out);
        assert!(out.is_empty());

        // Slow shell (< 50 u/f) -> does not spam.
        let mut slow_shell = st(LEVEL_LLL, 1, [0.0, 0.0, 0.0], ACT_RIDING_SHELL_GROUND);
        slow_shell.forward_vel = 42.0;
        generate_level(&slow_shell, &mut out);
        assert!(out.is_empty());

        // Fast shell (>= 50 u/f) -> generates and rewards speed > 64.0 + coin gain!
        let mut fast = st(LEVEL_LLL, 1, [0.0, 0.0, 0.0], ACT_RIDING_SHELL_JUMP);
        fast.forward_vel = 68.0;
        generate_level(&fast, &mut out);
        assert_eq!(out.len(), 1);
        let dir = &out[0];
        assert_eq!(dir.kind(), "Tech::ShellRejump");

        let mut capped = fast.clone();
        capped.pos = [0.0, 0.0, 300.0];
        capped.forward_vel = 64.0;
        let mut preserved = capped.clone();
        preserved.forward_vel = 70.0;
        preserved.coins = 2;

        let mut m1 = Mem::default();
        let mut m2 = Mem::default();
        let (Eta::Frames(e_cap), Eta::Frames(e_fast)) =
            (dir.eta(&capped, &fast, &mut m1), dir.eta(&preserved, &fast, &mut m2))
        else {
            panic!("expected finite frame ETAs");
        };
        assert!(
            e_fast < e_cap - 4.0,
            "preserved 70 u/f + 2 coins ({e_fast:.2}) must beat capped 64 u/f ({e_cap:.2})"
        );
    }

    #[test]
    fn shell_rejump_coin_line_preservation_penalizes_coin_loss_vs_incumbent() {
        let mut start = st(LEVEL_LLL, 1, [4641.6, 15.5, -3583.8], ACT_RIDING_SHELL_GROUND);
        start.prev_action = ACT_RIDING_SHELL_JUMP;
        start.forward_vel = 66.08;
        start.coins = 71;
        start.frame = 67712;

        // Incumbent coin curve rises from 71 -> 75 over 20 frames.
        let mut ref_coins = vec![71i16; 21];
        for i in 5..=20 {
            ref_coins[i] = 71 + ((i - 1) / 5) as i16;
        }
        let dir = ShellRejump::new(&start).with_ref_coins(ref_coins);

        let mut on_line = start.clone();
        on_line.frame = 67732;
        on_line.action = ACT_RIDING_SHELL_JUMP;
        on_line.pos[2] += 400.0;
        on_line.forward_vel = 66.5;
        on_line.coins = 75;

        let mut coin_poor = on_line.clone();
        coin_poor.forward_vel = 70.0; // faster, but skipped 4 coins!
        coin_poor.coins = 71;

        let (Eta::Frames(e_line), Eta::Frames(e_poor)) =
            (dir.eta(&on_line, &start, &mut Mem::default()), dir.eta(&coin_poor, &start, &mut Mem::default()))
        else {
            panic!("expected finite ETAs");
        };
        assert!(
            e_line < e_poor - 8.0,
            "coin-preserving rejump ({e_line:.2}) must strictly beat coin-poor faster rejump ({e_poor:.2})"
        );
        assert_eq!(dir.done_frames(&on_line, &Mem::default()), 0.0);
        assert!(dir.done_frames(&coin_poor, &Mem::default()) >= 12.0);
    }
}

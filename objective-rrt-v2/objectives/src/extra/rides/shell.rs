//! `Shell::Ride(id)`: get on a Koopa shell (`bhvKoopaShell`,
//! `INTERACT_KOOPA_SHELL`). interact_koopa_shell (interaction.c) mounts Mario
//! (ACT_RIDING_SHELL_GROUND) when he lands on it from above or touches it
//! while in ACT_WALKING / ACT_HOLD_WALKING; otherwise it just pushes him.
//! Riding crosses lava (LLL, BitFS) and quicksand (SSL) safely. The
//! underwater shell (`bhvKoopaShellUnderwater`) is grabbable: `Object::Grab`.

use std::sync::Arc;

use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::*;
use obrrt_core::{Eta, GaBudget, Mem, Obj, Objective, St, dist, frames_for};

use super::common::Ident;

/// Touching the shell to riding it: landing on it from a jump, or walking
/// into it (~1/3 s).
const MOUNT_FRAMES: f64 = 10.0;
/// `ACT_RIDING_SHELL_JUMP` (0x0281089A): on JP (`A2=3`), wall contact zeroes `fv -> 0`.
const ACT_RIDING_SHELL_JUMP: u32 = 0x0281_089A;

pub fn generate(b: &St, o: &Obj, out: &mut Vec<Arc<dyn Objective>>) {
    if o.bhv_name() != "bhvKoopaShell" {
        return;
    }
    // oAction 0: lying free; 1: ridden (koopa_shell.inc.c).
    if o.action == 0 {
        // No SET_HOME in bhvKoopaShell and it slides around: found by slot.
        out.push(Arc::new(Ride { ident: Ident::of(o, true), zone: b.zone(), level: b.level as u32 }));
    } else if o.action == 1 && riding(b) {
        out.push(Arc::new(Drive { zone: b.zone(), level: b.level as u32 }));
    }
}

pub struct Ride {
    ident: Ident,
    zone: (u16, u8),
    level: u32,
}

impl Ride {
    fn shell<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        if s.zone() != self.zone {
            return None;
        }
        self.ident.find(s)
    }
}

fn riding(s: &St) -> bool {
    s.action_has(ACT_FLAG_RIDING_SHELL)
}

impl Objective for Ride {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): collecting and fighting: a state every 15 frames, none mid-arc.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 15, air: false }
    }
    fn kind(&self) -> &'static str {
        "Shell::Ride"
    }
    fn key(&self) -> String {
        format!("Shell {:?} {}", self.zone, self.ident.key())
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        // Where a shell gets Mario across something deadly.
        match self.level {
            LEVEL_LLL | LEVEL_SSL | LEVEL_BITFS => 4.0,
            _ => 2.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        !riding(s) && self.shell(s).is_some_and(|o| o.action == 0)
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone {
            return Eta::Lost;
        }
        if riding(s) {
            return Eta::Done;
        }
        self.shell(s).map_or(Eta::Lost, |o| Eta::Frames(frames_for(dist(s.pos, o.pos)) + MOUNT_FRAMES))
    }
    fn success_value(&self) -> f64 {
        1.0
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 16, generations: 5, horizon: 150 })
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        self.shell(s).map(|o| o.pos)
    }
    fn exists_in(&self, s: &St) -> bool {
        self.shell(s).is_some_and(|o| o.action == 0)
    }
}

/// `Shell::Drive`: active while Mario is riding a Koopa Shell (`ACT_FLAG_RIDING_SHELL`),
/// steering toward the nearest uncollected red coin / coin cluster / star / LLL lava target
/// with JP wall-clearance penalty (`ACT_RIDING_SHELL_JUMP` wall contact zeroes `fv -> 0`)
/// and `A_BUTTON` slope-jump hops!
pub struct Drive {
    zone: (u16, u8),
    level: u32,
}

impl Drive {
    fn target_pos(&self, s: &St) -> Option<[f32; 3]> {
        let mut best: Option<(u8, f32, [f32; 3])> = None;
        for o in s.objects() {
            let prio = match o.bhv_name() {
                "bhvRedCoin" => 0u8,
                _ if o.interact_type == INTERACT_STAR_OR_KEY => 0,
                "bhvBlueCoin" | "bhvHiddenBlueCoin" if o.action != 1 => 1,
                "bhvCoinFormation" | "bhvYellowCoin" | "bhvMovingYellowCoin" => 2,
                _ => continue,
            };
            let d = dist(s.pos, o.pos);
            if d < 80.0 || (o.pos[1] - s.pos[1]).abs() > 700.0 {
                continue;
            }
            if best.is_none_or(|(bp, bd, _)| (prio, d) < (bp, bd)) {
                best = Some((prio, d, o.pos));
            }
        }
        if let Some((_, _, p)) = best {
            return Some(p);
        }
        // Fallback: LLL volcano entrance / SSL oasis center when no nearby coin objects are loaded.
        if self.level == LEVEL_LLL {
            Some([0.0, 200.0, 0.0])
        } else {
            None
        }
    }
}

impl Objective for Drive {
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::Every { n: 10, air: true }
    }
    fn precision(&self) -> obrrt_core::Precision {
        obrrt_core::Precision::Precise
    }
    fn kind(&self) -> &'static str {
        "Shell::Drive"
    }
    fn key(&self) -> String {
        format!("ShellDrive {:?}", self.zone)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        match self.level {
            LEVEL_LLL | LEVEL_SSL => 14.0,
            _ => 8.0,
        }
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.zone() == self.zone && riding(s) && self.target_pos(s).is_some()
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget { population: 20, generations: 5, horizon: 180 })
    }
    fn eta(&self, s: &St, start: &St, _mem: &mut Mem) -> Eta {
        if s.zone() != self.zone || !s.alive() {
            return Eta::Lost;
        }
        if s.stars > start.stars || s.red_coins > start.red_coins || s.coins >= start.coins + 5 {
            return Eta::Done;
        }
        if !riding(s) {
            return Eta::Lost;
        }
        let Some(tgt) = self.target_pos(s) else { return Eta::Lost };
        let d = dist(s.pos, tgt);
        if d <= 140.0 {
            return Eta::Done;
        }
        // JP wall-clearance penalty: wall contact or zeroed airborne shell speed loses momentum.
        let wall_pen = if s.wall_normal.is_some() || (s.action == ACT_RIDING_SHELL_JUMP && s.forward_vel < 12.0) {
            15.0
        } else {
            0.0
        };
        let speed = s.forward_vel.max(45.0) as f64;
        Eta::Frames(d as f64 / speed + wall_pen)
    }
    fn success_value(&self) -> f64 {
        3.0
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        let tgt = self.target_pos(s)?;
        if let Some(wn) = s.wall_normal {
            // Bias ±25° clear away from the wall normal when grazing a wall on the shell!
            let dx = tgt[0] - s.pos[0];
            let dz = tgt[2] - s.pos[2];
            let cross = dx * wn[2] - dz * wn[0];
            let sign = if cross >= 0.0 { -1.0f32 } else { 1.0f32 };
            let ang = dx.atan2(dz) + sign * 0.44;
            let r = dx.hypot(dz).max(200.0);
            return Some([s.pos[0] + r * ang.sin(), tgt[1], s.pos[2] + r * ang.cos()]);
        }
        Some(tgt)
    }
    fn steer_button(&self, s: &St) -> u16 {
        let Some(tgt) = self.target_pos(s) else { return 0 };
        if (tgt[1] > s.pos[1] + 60.0 || s.floor_normal[1] < 0.92) && s.action != ACT_RIDING_SHELL_JUMP {
            A_BUTTON
        } else {
            0
        }
    }
    fn exists_in(&self, s: &St) -> bool {
        s.zone() == self.zone && riding(s)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::extra::testkit::{obj, st};

    #[test]
    fn shell_drive_penalizes_wall_contact_and_finishes_on_red_coin() {
        let rc = obj("bhvRedCoin", 2, [1000.0, 0.0, 0.0], 0, 0);
        let mut s = st(LEVEL_LLL, [0.0, 0.0, 0.0], vec![rc]);
        s.action = ACT_FLAG_RIDING_SHELL;
        s.forward_vel = 60.0;
        let drv = Drive { zone: (LEVEL_LLL as u16, 1), level: LEVEL_LLL };
        assert!(drv.base_criteria(&s));
        let e_clean = drv.eta(&s, &s, &mut Mem::default()).frames();
        let mut s_wall = s.clone();
        s_wall.wall_normal = Some([0.0, 0.0, 1.0]);
        let e_wall = drv.eta(&s_wall, &s, &mut Mem::default()).frames();
        assert!(e_wall >= e_clean + 14.0, "wall contact must penalize shell drive ETA: {e_clean} vs {e_wall}");
        let mut s_done = s.clone();
        s_done.red_coins = 1;
        assert_eq!(drv.eta(&s_done, &s, &mut Mem::default()), Eta::Done);
    }
}

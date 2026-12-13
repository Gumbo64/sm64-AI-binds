//! Reactive pause objectives. Phase targets come from active PauseGtLens keys.
use super::pausebuf::*;
use obrrt_core::{
    ButtonConstraints, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, St,
    buttons::{A_BUTTON, B_BUTTON, START_BUTTON},
};
use std::sync::Arc;

#[derive(Debug, Clone, Copy)]
pub enum Pause {
    DiveRecover,
    GtPhase { gt_mod: u32, target_rem: u32 },
    HolpFreeze,
}

pub fn generate_level(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
    for d in [Pause::DiveRecover, Pause::HolpFreeze] {
        if d.base_criteria(s) {
            out.push(Arc::new(d));
        }
    }
}

impl Objective for Pause {
    fn kind(&self) -> &'static str {
        match self {
            Self::DiveRecover => "Pause::DiveRecover",
            Self::GtPhase { .. } => "Pause::GtPhase",
            Self::HolpFreeze => "Pause::HolpFreeze",
        }
    }

    fn key(&self) -> String {
        format!("Pause::{self:?}")
    }

    fn obj_weight(&self, _: &St) -> f64 {
        match *self {
            Self::GtPhase { gt_mod, .. } => 1. / gt_mod.saturating_sub(1).max(1) as f64,
            Self::DiveRecover => 0.3,
            Self::HolpFreeze => 2.,
        }
    }

    fn base_criteria(&self, s: &St) -> bool {
        s.controllable()
            && s.alive()
            && s.prev_button & START_BUTTON == 0
            && match *self {
                Self::DiveRecover => can_dive(s) && s.prev_button & B_BUTTON == 0,
                Self::GtPhase { gt_mod, target_rem } => {
                    (2..=16).contains(&gt_mod)
                        && target_rem < gt_mod
                        && s.global_timer % gt_mod != target_rem
                }
                Self::HolpFreeze => {
                    s.invinc_timer >= 4
                        && s.global_timer & 1 == 1
                        && (s.holding || s.action == ACT_PICKING_UP)
                }
            }
    }

    fn pad_overlay(&self) -> Option<PadOverlay> {
        self.pad_overlay_with_buttons(Default::default())
    }

    fn pad_overlay_with_buttons(&self, buttons: ButtonConstraints) -> Option<PadOverlay> {
        let locked = buttons.forbid | buttons.hold;
        if locked & START_BUTTON != 0
            || (matches!(self, Self::DiveRecover)
                && (locked & B_BUTTON != 0 || buttons.hold & A_BUTTON != 0))
        {
            return None;
        }
        let steer = PadOverlay::new(|_, _, mut g| {
            g.button &= !START_BUTTON;
            g
        });
        let overlay = match *self {
            Self::DiveRecover => wrap_b_dive_recover(PadOverlay::new(|_, p, g| {
                GamePad::new(
                    if p.is_empty() { B_BUTTON } else { 0 },
                    g.stick_x,
                    g.stick_y,
                )
            })),
            Self::GtPhase { gt_mod, target_rem } => wrap_gt_pause(steer, gt_mod, target_rem),
            Self::HolpFreeze => wrap_holp_freeze(steer),
        };
        Some(PadOverlay::new(move |t, p, g| {
            buttons.apply(overlay.pad(t, p, g))
        }))
    }

    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 8,
            generations: 2,
            horizon: match self {
                Self::DiveRecover => 6,
                Self::GtPhase { .. } => 20,
                Self::HolpFreeze => 112,
            },
        })
    }

    fn steer_target(&self, s: &St) -> Option<[f32; 3]> {
        matches!(self, Self::HolpFreeze).then(|| {
            [
                2. * s.pos[0] - s.holp[0],
                s.pos[1],
                2. * s.pos[2] - s.holp[2],
            ]
        })
    }

    fn eta(&self, s: &St, start: &St, mem: &mut Mem) -> Eta {
        if s.zone() != start.zone() || !s.alive() {
            return Eta::Lost;
        }
        match *self {
            Self::DiveRecover => {
                if s.play_mode == 0 && s.action == ACT_FORWARD_ROLLOUT && s.frame == start.frame + 5
                {
                    Eta::Done
                } else if s.frame >= start.frame + 5
                    || (s.frame > start.frame && s.action != ACT_DIVE_SLIDE)
                {
                    Eta::Lost
                } else {
                    Eta::Frames((start.frame + 5 - s.frame) as f64)
                }
            }
            Self::GtPhase { gt_mod, target_rem } => {
                let m = gt_mod.clamp(2, 16);
                let rem = (target_rem % m + m - s.global_timer % m) % m;
                if s.play_mode == 0 && rem == 0 {
                    Eta::Done
                } else {
                    Eta::Frames(if rem == 0 { m } else { rem } as f64)
                }
            }
            Self::HolpFreeze => {
                if s.holp != start.holp {
                    return Eta::Lost;
                }
                // A pickup may start just before heldObj becomes non-null.
                // Accept a remote drop only once its pause tail has closed.
                if s.holding {
                    mem.flags |= 1;
                } else if start.holding || mem.flags & 1 != 0 {
                    return if s.hdist(s.holp) < 200. {
                        Eta::Lost
                    } else if s.play_mode == 0 {
                        Eta::Done
                    } else {
                        Eta::Frames(1.)
                    };
                }
                let left = 200. + start.hdist(start.holp) - s.hdist(s.holp);
                if s.holding && s.play_mode == 0 && left <= 0. {
                    Eta::Done
                } else if s.invinc_timer < 3 {
                    Eta::Lost
                } else {
                    Eta::Frames((left.max(0.) / 12.) as f64 + 1.)
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn eligibility_and_completion_follow_state() {
        let mut s = St {
            health: 0x880,
            action: 0x0100_088c,
            dialog: -1,
            menu_mode: -1,
            global_timer: 7,
            ..Default::default()
        };
        let mut out = vec![];
        generate_level(&s, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Pause::DiveRecover");
        let dive = out[0].pad_overlay().unwrap();
        let pad = dive.pad(
            std::slice::from_ref(&s),
            &[],
            GamePad::new(A_BUTTON, 12, 13),
        );
        assert_eq!(pad.button, B_BUTTON | START_BUTTON);
        let mut mem = Mem::default();
        let mut end = St {
            frame: 5,
            action: ACT_FORWARD_ROLLOUT,
            ..s.clone()
        };
        assert_eq!(Pause::DiveRecover.eta(&end, &s, &mut mem), Eta::Done);
        end.frame += 1;
        assert_eq!(Pause::DiveRecover.eta(&end, &s, &mut mem), Eta::Lost);

        let phase = Pause::GtPhase {
            gt_mod: 8,
            target_rem: 0,
        };
        assert!(phase.base_criteria(&s));
        end.global_timer = 16;
        end.play_mode = 2;
        assert_ne!(phase.eta(&end, &s, &mut mem), Eta::Done);
        end.play_mode = 0;
        assert_eq!(phase.eta(&end, &s, &mut mem), Eta::Done);
        assert!(!phase.base_criteria(&end));

        s.invinc_timer = 12;
        s.holding = true;
        out.clear();
        generate_level(&s, &mut out);
        assert_eq!(out.len(), 1);
        assert_eq!(out[0].kind(), "Pause::HolpFreeze");
        end = s.clone();
        end.pos[2] += 220.;
        assert_eq!(Pause::HolpFreeze.eta(&end, &s, &mut mem), Eta::Done);
        end.holp[2] = 1.;
        assert_eq!(Pause::HolpFreeze.eta(&end, &s, &mut mem), Eta::Lost);
    }
}

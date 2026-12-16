//! Load a BitFS seesaw, then walk uphill before the pitch reverses.
use obrrt_core::{ButtonConstraints, Eta, GaBudget, GamePad, Mem, Objective, PadOverlay, St};
use std::sync::Arc;

pub const KIND: &str = "BitFS::SeesawCrest";
const RISE: f32 = 339.; // JP walking contact at -1887 on the -2226 pivot

struct Crest;

pub fn generate_level(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if Crest.base_criteria(s) {
        out.push(Arc::new(Crest));
    }
}

impl Objective for Crest {
    fn kind(&self) -> &'static str {
        KIND
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn opt_in_only(&self) -> bool {
        true
    }
    fn key(&self) -> String {
        KIND.into()
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn obj_weight(&self, _: &St) -> f64 {
        1.
    }
    fn base_criteria(&self, s: &St) -> bool {
        s.bitfs_seesaw().is_some_and(|o| s.pos[1] - o.pos[1] < RISE)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 16,
            generations: 5,
            horizon: 200,
        })
    }
    fn eta(&self, s: &St, start: &St, _: &mut Mem) -> Eta {
        let Some(o) = s.bitfs_seesaw() else {
            return Eta::Lost;
        };
        if start.floor_obj != Some(o.slot) {
            return Eta::Lost;
        }
        let height = s.pos[1] - o.pos[1];
        if height >= RISE {
            return Eta::Done;
        }
        // While loading, the low side sinks slightly. Reward building
        // pitch up to the crossover, then reward height on the high side.
        let pitch = (o.pitch_roll[0] as i16 as f32).abs();
        let load = (6354. - pitch).max(0.) / 50.;
        Eta::Frames((load + (RISE - height.max(179.)) / 4.) as f64)
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        self.pad_overlay_with_buttons(ButtonConstraints::default())
    }
    fn pad_overlay_with_buttons(&self, buttons: ButtonConstraints) -> Option<PadOverlay> {
        Some(PadOverlay::new(move |traj, _, genome| {
            let mut pad = GamePad::default();
            if let Some(s) = traj.last()
                && let Some(o) = s.bitfs_seesaw()
            {
                let pitch = o.pitch_roll[0] as i16 as f32;
                let dz = s.pos[2] - o.pos[2];
                let threshold = 6354. + 10. * genome.stick_x as f32;
                // Stay on the low half to load it. Once across center,
                // continue uphill even when the pitch starts decreasing.
                if pitch.abs() >= threshold || pitch * dz < 0. || dz.abs() < 12. {
                    let dir = if pitch.abs() < 50. {
                        1.
                    } else {
                        -pitch.signum()
                    };
                    let yaw = s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
                    let mag = 80. + 0.1 * genome.stick_y as f32;
                    pad = GamePad::new(
                        0,
                        (-dir * mag * yaw.sin()).round() as i8,
                        (-dir * mag * yaw.cos()).round() as i8,
                    );
                }
            }
            buttons.apply(pad)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::super::testkit::{ACT_WALKING, obj, st, with};
    use super::*;

    #[test]
    fn load_cross_and_require_same_support() {
        let mut s = st(19, 1, [4007., -2065., 347.], ACT_WALKING);
        s.floor_y = s.pos[1];
        s.cam_yaw = -16384;
        s.floor_obj = Some(73);
        let mut o = obj("bhvSeesawPlatform", 73, [4454., -2226., 266.], 0, 0);
        o.pitch_roll[0] = 6000;
        let start = with(s.clone(), vec![o.clone()]);
        let overlay = Crest.pad_overlay().unwrap();
        let steer = |s: &St| overlay.pad(std::slice::from_ref(s), &[], GamePad::new(0x8000, 0, 0));
        assert!(Crest.base_criteria(&start));
        assert_eq!(steer(&start).stick_x, 0);
        o.pitch_roll[0] = 6600;
        let mut end = with(s, vec![o]);
        assert_eq!(steer(&end).stick_x, -80);
        assert_eq!(steer(&end).button, 0);
        end.pos = [4007., -1887., 160.];
        end.floor_y = end.pos[1];
        assert_eq!(Crest.eta(&end, &start, &mut Mem::default()), Eta::Done);
        end.floor_obj = None;
        assert_eq!(Crest.eta(&end, &start, &mut Mem::default()), Eta::Lost);
    }
}

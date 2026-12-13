//! Zero-A steering across the -X/+Z chord of the second BitFS pyramid.
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{ButtonConstraints, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, St};
use std::sync::Arc;

pub const KIND: &str = "BitFS::PyramidOscillate";
const TARGET: f32 = 0.52;
const CENTER: [f32; 3] = [-1945., -3225., -715.];

struct PyramidOscillate;

fn platform(s: &St) -> Option<&Obj> {
    // The behavior flag reflects the previous contact. Check the current floor
    // too, so a departure with a large residual normal cannot score.
    if s.zone() != (19, 1) || !s.alive() || s.action & ACT_FLAG_AIR != 0 {
        return None;
    }
    s.objects().iter().find(|o| {
        o.pyramid_mario_on_platform == 1
            && s.floor_obj == Some(o.slot)
            && o.pos == CENTER
            && o.bhv_name() == "bhvBitfsTiltingInvertedPyramid"
    })
}

fn tilt(o: &Obj) -> f32 {
    let [nx, _, nz] = o.pyramid_normal;
    nx.hypot(nz)
}

pub fn generate_level(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if PyramidOscillate.base_criteria(s) {
        out.push(Arc::new(PyramidOscillate));
    }
}

// The top face is offset 307 units along its rotated normal. Project the
// stopping point relative to this moving center, not the object's pivot.
fn chord(s: &St, o: &Obj, genome: GamePad) -> [f32; 2] {
    let [nx, ny, nz] = o.pyramid_normal;
    let scale = 307. / nx.hypot(nz).hypot(ny).max(0.5);
    let x = s.pos[0] - o.pos[0];
    let z = s.pos[2] - o.pos[2];
    let [vx, _, vz] = s.vel;
    // Allow mutations to tune braking lead and distance from the pivot.
    let lead = 7. + genome.stick_x as f32 / 64.;
    let px = x + lead * vx - nx * scale;
    let pz = z + lead * vz - nz * scale;
    let along = x + z + lead * (vx + vz);
    let dir = if along < -330. || px.min(pz) < -260. {
        1.
    } else if along > 330. || px.max(pz) > 260. {
        -1.
    } else if (vx + vz).abs() > 2. {
        (vx + vz).signum()
    } else if x + z > 0. {
        -1.
    } else {
        1.
    };
    // During buildup both components must get ahead of the lagging
    // normal. Once loaded, alternate which component gets the longer run.
    let d = (x * x + 250000. + z * z).sqrt();
    let offset = 390. - 0.42 * (x + z).abs() + genome.stick_y as f32 * 0.4;
    let correction = ((offset - (z - x) - 3. * (vz - vx)) / 140.).clamp(-1.5, 1.5);
    let drive = if tilt(o) < 0.26 && (x / d > nx - 0.01 || z / d < nz + 0.01) {
        0.4
    } else {
        1.
    };
    [dir * drive - correction, dir * drive + correction]
}

impl Objective for PyramidOscillate {
    fn kind(&self) -> &'static str {
        KIND
    }
    fn key(&self) -> String {
        KIND.into()
    }
    fn obj_weight(&self, _: &St) -> f64 {
        1.
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn base_criteria(&self, s: &St) -> bool {
        platform(s).is_some_and(|o| tilt(o) < TARGET)
    }
    fn ga_budget(&self) -> Option<GaBudget> {
        Some(GaBudget {
            population: 16,
            generations: 5,
            horizon: 80,
        })
    }
    fn eta(&self, s: &St, _: &St, _: &mut Mem) -> Eta {
        let Some(o) = platform(s) else {
            return Eta::Lost;
        };
        let remaining = TARGET - tilt(o);
        if remaining <= 0. {
            Eta::Done
        } else {
            Eta::Frames((remaining / (0.01 * std::f32::consts::SQRT_2)).ceil() as f64)
        }
    }
    fn pad_overlay(&self) -> Option<PadOverlay> {
        self.pad_overlay_with_buttons(ButtonConstraints::default())
    }
    fn pad_overlay_with_buttons(&self, buttons: ButtonConstraints) -> Option<PadOverlay> {
        Some(PadOverlay::new(move |traj, _, genome| {
            let mut pad = GamePad::default();
            if let Some(s) = traj.last()
                && let Some(o) = platform(s)
            {
                let x = s.pos[0] - o.pos[0];
                let z = s.pos[2] - o.pos[2];
                // Load the corner gently while there is room to turn.
                let build = tilt(o) < 0.39 && z - x < 400. && (x + z).abs() < 130.;
                let [dx, dz] = if build {
                    [-1., 0.35]
                } else {
                    chord(s, o, genome)
                };
                let rel = dx.atan2(dz) - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
                let stick =
                    |v: f32| ((if build { 24. } else { 121. }) * v + 6. * v.signum()).round() as i8;
                pad = GamePad::new(0, stick(rel.sin()), stick(-rel.cos()));
            }
            buttons.apply(pad)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::super::testkit::{ACT_WALKING, obj, st, with};
    use super::*;
    use obrrt_core::buttons::{A_BUTTON, B_BUTTON, Z_TRIG};

    fn sample(nx: f32, nz: f32) -> St {
        let mut s = st(19, 1, [-2115., -2960., -545.], ACT_WALKING);
        let mut o = obj("bhvBitfsTiltingInvertedPyramid", 84, CENTER, 0, 0);
        o.pyramid_normal = [nx, 0.9, nz];
        o.pyramid_mario_on_platform = 1;
        s.floor_obj = Some(84);
        with(s, vec![o])
    }

    #[test]
    fn contact_and_survival_required() {
        let start = sample(-0.2, 0.2);
        let mut cases = vec![sample(-0.5, 0.2); 7];
        cases[0].level = 22;
        cases[1].area = 2;
        cases[2].floor_obj = None;
        cases[3].action |= ACT_FLAG_AIR;
        cases[4].health = 0xff;
        Arc::make_mut(cases[5].objects.as_mut().unwrap())[0].pyramid_mario_on_platform = 0;
        Arc::make_mut(cases[6].objects.as_mut().unwrap())[0].pos[0] = -2866.;
        for s in cases {
            assert_eq!(
                PyramidOscillate.eta(&s, &start, &mut Mem::default()),
                Eta::Lost
            );
        }
    }

    #[test]
    fn tilt_progress_and_completion() {
        let a = sample(0., 0.);
        let b = sample(-0.3, 0.3);
        let c = sample(-0.5, 0.2);
        assert!(PyramidOscillate.base_criteria(&a));
        assert!(
            obrrt_core::start_eta(&PyramidOscillate, &a)
                > obrrt_core::start_eta(&PyramidOscillate, &b)
        );
        assert_eq!(PyramidOscillate.eta(&c, &a, &mut Mem::default()), Eta::Done);
        assert!(!PyramidOscillate.base_criteria(&c));
    }

    #[test]
    fn projected_edge_reversal_and_constraints() {
        let mut s = sample(-0.3, 0.3);
        let genome = GamePad::new(A_BUTTON | B_BUTTON, 0, 0);
        let overlay = PyramidOscillate
            .pad_overlay_with_buttons(ButtonConstraints::new(A_BUTTON | B_BUTTON, Z_TRIG).unwrap())
            .unwrap();
        for dir in [-1., 1.] {
            s.pos[0] = CENTER[0] - 170. + 150. * dir;
            s.pos[2] = CENTER[2] + 170. + 150. * dir;
            s.vel = [20. * dir, 0., 20. * dir];
            let pad = overlay.pad(std::slice::from_ref(&s), &[], genome);
            assert_eq!(pad.button, Z_TRIG);
            assert!(pad.stick_x as f32 * dir < 0. && pad.stick_y as f32 * dir > 0.);
        }
        let ov = PyramidOscillate.pad_overlay().unwrap();
        assert_eq!(ov.pad(&[s], &[], genome).button, 0);
    }

    // Optional replay fixture. Python checks live contact, action and health
    // each tick. Only the state consumed by steering crosses the pipe.
    #[test]
    fn jp_bitfs_pyramid_overlay() {
        use std::io::{BufRead, Write};
        use std::process::{Command, Stdio};
        let Some(movie) = std::env::var_os("BITFS_JP_MOVIE") else {
            return;
        };
        let mut child =
            Command::new("/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python")
                .args(["../tools/gpu_matrix/bitfs_pyramid_gpu_screen.py", "--steer"])
                .arg(movie)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
        let overlay = PyramidOscillate.pad_overlay().unwrap();
        let mut peak = 0f32;
        let mut count = 0;
        for row in std::io::BufReader::new(child.stdout.take().unwrap()).lines() {
            let v: Vec<f32> = row
                .unwrap()
                .split_whitespace()
                .map(|x| x.parse().unwrap())
                .collect();
            let mut s = sample(v[6], v[8]);
            s.pos = v[0..3].try_into().unwrap();
            s.vel = v[3..6].try_into().unwrap();
            s.cam_yaw = v[9] as i16;
            Arc::make_mut(s.objects.as_mut().unwrap())[0].pyramid_normal[1] = v[7];
            peak = peak.max(tilt(&s.objects()[0]));
            if count < 80 {
                let pad = overlay.pad(&[s], &[], GamePad::default());
                assert_eq!(pad.button, 0);
                writeln!(
                    child.stdin.as_mut().unwrap(),
                    "0 {} {}",
                    pad.stick_x,
                    pad.stick_y
                )
                .unwrap();
            }
            count += 1;
        }
        assert!(child.wait().unwrap().success());
        assert_eq!(count, 81);
        eprintln!("JP f3286..3366 overlay peak {peak:.6}");
        assert!(peak >= TARGET);
    }
}

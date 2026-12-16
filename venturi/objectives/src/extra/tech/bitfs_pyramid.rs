//! `BitFS::PyramidOscillate`: zero-A load of BitFS Pyramid 2 toward the
//! **Track-lip squish manifold** (`inverse::lipsquish`).
//!
//! The old directive drove the scalar tilt `hypot(nx, nz) >= 0.52` along the
//! `-X/+Z` chord. That target is the wrong manifold: every clean Track-lip
//! cancel needs **`nz >= ~0.41` and an X load of the opposite sign to the
//! corner where Mario meets the lip** (`docs/OPUS_BITFS_0XA_SQUISH_RUST.md`).
//! A pure `-X/+Z` chord can satisfy `hypot >= 0.52` with `nz ~ 0.2`, and the
//! v9 lip landings reached `nz 0.447` with `nx ~ 0.06`: both miss.
//!
//! The target is now [`LipTarget`] with departure values ([`DEPART_NX`],
//! [`DEPART_NZ`]) on the **lava frontier**: Mario's own loaded corner sinks as
//! the tilt grows and must stay above the lava sheet, which caps a stationary
//! rider at a horizontal tilt of about 0.545 (`lipsquish::lava_frontier_nz`).
use crate::inverse::dyngeo::pyramid_top_offset;
use crate::inverse::lipsquish::{LipCtx, LipTarget, PYRAMID2_PIVOT};
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::{ButtonConstraints, Eta, GaBudget, GamePad, Mem, Obj, Objective, PadOverlay, St};
use std::sync::Arc;

pub const KIND: &str = "BitFS::PyramidOscillate";
/// Departure `side * nx`: `+X`-heavy load on the lava frontier. The crossing
/// to the raised west corner costs `0.01` of `nx` per rider tick and gains
/// `0.01` of `nz`, so the latest clean boarding (`lipsquish::cross_budget`:
/// 20..21 ticks at `(0.505, 0.205)`, against 10 ticks for the old diagonal
/// `(0.41, 0.33)`) starts from as much `nx` as the lava allows. Live JP park
/// at local `(175, 70)`: `~(0.46..0.47, 0.85, 0.25)`, 10+ units above lava.
pub const DEPART_NX: f32 = 0.45;
/// Departure `nz`: paired with [`DEPART_NX`] (`nz` keeps growing
/// `+0.01/frame` while crossing the `+Z` half).
pub const DEPART_NZ: f32 = 0.24;
/// Minimum diagonal tilt sum `side * nx + nz` at departure.
pub const DEPART_SUM: f32 = 0.69;
const CENTER: [f32; 3] = PYRAMID2_PIVOT;

pub struct PyramidOscillate;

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

/// The departure target for the live normal.
pub fn target(normal: [f32; 3]) -> LipTarget {
    let mut t = LipTarget::for_state(normal, CENTER, 0.0);
    t.nx_min = DEPART_NX;
    t.nz_min = DEPART_NZ;
    t
}

/// [`target`] for the live state: once the Track is on (or headed for) its
/// **return pass** the load flips to `-x` (`lipsquish::TrackPass`), so the
/// descending Track can carry Mario under the raised east corner.
pub fn target_for(s: &St, normal: [f32; 3]) -> LipTarget {
    let mut t = LipCtx::read(s).map_or_else(|| LipTarget::for_state(normal, CENTER, 0.0), |c| LipTarget::for_ctx(&c));
    t.nx_min = DEPART_NX;
    t.nz_min = DEPART_NZ;
    t
}

pub fn generate_level(s: &St, out: &mut Vec<Arc<dyn Objective>>) {
    if PyramidOscillate.base_criteria(s) {
        out.push(Arc::new(PyramidOscillate));
    }
}

/// World point of the load corner (`side * 250, +250` on the top face),
/// recomputed from the live normal; the genome nudges it by up to 32 units.
pub fn load_aim(o: &Obj, genome: GamePad) -> [f32; 3] {
    load_aim_for(&target(o.pyramid_normal), o, genome)
}

/// [`load_aim`] for an explicit target (side from the live Track pass).
pub fn load_aim_for(t: &LipTarget, o: &Obj, genome: GamePad) -> [f32; 3] {
    let [lx, lz] = t.load_local();
    let nudge = |v: i8| (v as f32 / 4.0).clamp(-32.0, 32.0);
    let local = [lx + nudge(genome.stick_x), lz + nudge(genome.stick_y)];
    let off = pyramid_top_offset(o.pyramid_normal, local);
    [o.pos[0] + off[0], o.pos[1] + off[1], o.pos[2] + off[2]]
}

/// Camera-relative stick toward `aim`, slow near it so Mario parks on the
/// corner instead of overrunning the edge (raw magnitude 10..48). Walking
/// downhill on the tilted top keeps accelerating, so once the closing speed
/// cannot stop within the remaining distance (`v^2 / 6`, skid decel ~3/f)
/// the stick reverses (turn-around skid) or goes neutral below 6 u/f.
pub fn stick_toward(s: &St, aim: [f32; 3]) -> (i8, i8) {
    let (dx, dz) = (aim[0] - s.pos[0], aim[2] - s.pos[2]);
    let d = dx.hypot(dz);
    if d < 10.0 {
        return (0, 0);
    }
    let closing = (s.vel[0] * dx + s.vel[2] * dz) / d;
    // Coast (ACT_DECELERATING sheds 1 u/f, no slope term) once the closing
    // speed cannot stop in the remaining distance; never reverse (a
    // turn-around ends in ACT_FINISH_TURNING_AROUND moving downhill).
    if closing > 0.0 && closing * closing / 2.0 > d - 10.0 {
        return (0, 0);
    }
    let mag = (6.0 + d / 6.0).clamp(8.0, 32.0);
    let rel = dx.atan2(dz) - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
    let raw = |v: f32| (mag * v + 6.0 * v.signum()).round().clamp(-127.0, 127.0) as i8;
    (raw(rel.sin()), raw(-rel.cos()))
}

impl Objective for PyramidOscillate {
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
    fn obj_weight(&self, _: &St) -> f64 {
        1.
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn base_criteria(&self, s: &St) -> bool {
        platform(s).is_some_and(|o| !target_for(s, o.pyramid_normal).met(o.pyramid_normal))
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
        let t = target_for(s, o.pyramid_normal);
        if t.met(o.pyramid_normal) {
            return Eta::Done;
        }
        // Rate-limited tilt frames plus the walk to the load corner.
        let aim = load_aim_for(&t, o, GamePad::default());
        let walk = (s.hdist(aim) / 24.0) as f64;
        Eta::Frames(f64::from(t.deficit_frames(o.pyramid_normal)).max(walk) + walk.min(4.0) * 0.25)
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
                let (x, y) = stick_toward(s, load_aim_for(&target_for(s, o.pyramid_normal), o, genome));
                pad = GamePad::new(0, x, y);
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
        o.pyramid_normal = [nx, 0.85, nz];
        o.pyramid_mario_on_platform = 1;
        s.floor_obj = Some(84);
        with(s, vec![o])
    }

    #[test]
    fn contact_and_survival_required() {
        let start = sample(0.1, 0.2);
        let mut cases = vec![sample(0.4, 0.45); 7];
        cases[0].level = 22;
        cases[1].area = 2;
        cases[2].floor_obj = None;
        cases[3].action |= ACT_FLAG_AIR;
        cases[4].health = 0xff;
        Arc::make_mut(cases[5].objects.as_mut().unwrap())[0].pyramid_mario_on_platform = 0;
        Arc::make_mut(cases[6].objects.as_mut().unwrap())[0].pos[0] = -2866.;
        for s in cases {
            assert_eq!(PyramidOscillate.eta(&s, &start, &mut Mem::default()), Eta::Lost);
        }
    }

    /// The old scalar target accepted chord tilts that cannot squish on the lip.
    #[test]
    fn needs_both_components_on_one_side() {
        let start = sample(0., 0.);
        assert!(PyramidOscillate.base_criteria(&start));
        // hypot 0.52 along -X/+Z (old Done): not the lip manifold.
        let chord = sample(-0.37, 0.37);
        assert!(matches!(PyramidOscillate.eta(&chord, &start, &mut Mem::default()), Eta::Frames(_)));
        // nz alone (the v9 lip landings).
        let nz_only = sample(0.06, 0.447);
        assert!(matches!(PyramidOscillate.eta(&nz_only, &start, &mut Mem::default()), Eta::Frames(_)));
        // Both components (+x-heavy load, nx + nz >= DEPART_SUM).
        let both = sample(DEPART_NX, DEPART_NZ);
        assert_eq!(PyramidOscillate.eta(&both, &start, &mut Mem::default()), Eta::Done);
        assert!(!PyramidOscillate.base_criteria(&both));
        assert!(DEPART_NX + DEPART_NZ >= DEPART_SUM - 1e-6);
        // Mirror: an existing -x load keeps its side.
        assert_eq!(PyramidOscillate.eta(&sample(-0.46, DEPART_NZ), &start, &mut Mem::default()), Eta::Done);
        // Progress is monotone in the slower component (when deficit dominates walk).
        let e = |s: &St| obrrt_core::start_eta(&PyramidOscillate, s);
        assert!(e(&sample(0.05, 0.15)) > e(&sample(0.15, 0.20)));
        assert!(e(&sample(0.15, 0.20)) > e(&sample(0.25, 0.28)));
    }

    #[test]
    fn steers_to_the_loaded_corner_without_a() {
        let mut s = sample(0.1, 0.1);
        s.pos = [CENTER[0], -2920., CENTER[2]];
        let o = s.objects()[0].clone();
        let aim = load_aim(&o, GamePad::default());
        assert!(aim[0] > CENTER[0] + 150. && aim[2] > CENTER[2] + 60., "{aim:?}");
        let genome = GamePad::new(A_BUTTON | B_BUTTON, 0, 0);
        let overlay = PyramidOscillate
            .pad_overlay_with_buttons(ButtonConstraints::new(A_BUTTON | B_BUTTON, Z_TRIG).unwrap())
            .unwrap();
        let pad = overlay.pad(std::slice::from_ref(&s), &[], genome);
        assert_eq!(pad.button, Z_TRIG);
        // Camera yaw 0: stick (x, -y) maps to world (+x, +z).
        assert!(pad.stick_x > 0 && pad.stick_y < 0, "{pad:?}");
        // Parked on the aim point: neutral.
        s.pos = aim;
        let ov = PyramidOscillate.pad_overlay().unwrap();
        let p = ov.pad(&[s], &[], GamePad::default());
        assert_eq!((p.button, p.stick_x, p.stick_y), (0, 0, 0));
    }
}

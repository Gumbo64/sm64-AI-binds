//! **BitFS Track-lip × Pyramid-2 squish manifold** (JP and US share the code).
//!
//! The only non-burning squish under BitFS Pyramid 2 found so far happens when
//! Mario stands on the **Track platform's lip** (`bhvPlatformOnTrack`, local
//! `z = -306`) while the pyramid's *underside* (its side faces, which are
//! ceilings) hangs 10.1..150 units above the Track top. One tick later the
//! Track has moved `(+8, +6, 0)`, the off-rider pyramid has relaxed by
//! `0.01` per component and the ceiling clears (`> 160`): `act_squished`
//! state 0 releases straight into `ACT_IDLE` with `squishTimer == 0`.
//!
//! Game order per tick (`update_objects`, object_list_processor.c): the Track
//! moves and the pyramid recomputes its normal *before* Mario, using Mario's
//! platform from the previous tick. So the normal Mario's geometry query sees
//! on his first Track tick is the pre-contact normal relaxed once.
//!
//! Why the power-on lip landings so far never squish
//! (`docs/ASTRA_BITFS_TRACK_SQUISH_SIM.md`): a raised pyramid **corner** must
//! overhang the lip. `nz` alone carries the `+z` edge out to `z ~ -300` but
//! keeps it *below* the Track top; one corner only rises above the Track when
//! `|nx|` is large too and Mario is on the corner opposite the X load
//! (`sign(nx) * (x - pivot_x) <= -106`). [`lip_side_ok`] and [`LipTarget`]
//! encode that coupling; [`lip_forecast`] is the exact integer-collision check.
//!
//! The rider cannot load arbitrarily: his own corner sinks as the tilt grows
//! and must stay above the lava sheet, which caps a stationary rider near a
//! horizontal tilt of 0.545 ([`lava_frontier_nz`]). The earliest clean entry
//! (census: about `(0.31, 0.44)` at f3516) sits on that frontier, so the walk
//! from the loaded corner to the raised one (0.01 `nx` per tick) is the open
//! problem (`docs/OPUS_BITFS_0XA_SQUISH_RUST.md`).
use super::dyngeo::{
    DynSurface, SQUISH_MAX_GAP, SurfaceClass, TILT_RATE, approach_by_increment, pyramid_surfaces,
};
use obrrt_core::layout::ACT_FLAG_AIR;
use obrrt_core::target::Point;
use obrrt_core::St;

/// `bhvBitfsTiltingInvertedPyramid` #2 (`levels/bitfs/script.c`).
pub const PYRAMID2_PIVOT: Point = [-1945.0, -3225.0, -715.0];
/// The burning sheet under the pyramids.
pub const LAVA_Y: f32 = -3071.0;
/// `SURFACE_BURNING`.
pub const SURFACE_BURNING: i16 = 0x0001;
/// Track grate top face: local `y = 205`, local `x`/`z` in `-306..=307`.
pub const TRACK_TOP_LOCAL_Y: f32 = 205.0;
pub const TRACK_LOCAL_MIN: f32 = -306.0;
pub const TRACK_LOCAL_MAX: f32 = 307.0;
/// `act_squished`: below this Mario takes crush damage.
pub const CRUSH_GAP: f32 = 10.1;
/// `act_squished` state 0: above this Mario is released to `ACT_IDLE`.
pub const RELEASE_GAP: f32 = 160.0;
/// Truncated Mario `z` window of every verified release (13,858 rows).
pub const LIP_Z: (f32, f32) = (-306.0, -294.0);
/// Smallest pre-update `nz` of every verified release.
pub const LIP_NZ_MIN: f32 = 0.40;
/// Every verified release has Mario this far past the pivot on the side
/// opposite the X load: `sign(nx) * (x - pivot_x) <= -106`.
pub const LIP_OPPOSITE_SIDE: f32 = 106.0;
/// BitFS Track direction near Pyramid 2 (waypoints 14..16 rise 0.75 per x).
pub const TRACK_STEP_NEAR_PYRAMID2: Point = [8.0, 6.0, 0.0];

/// One off-rider `bhv_tilting_inverted_pyramid_loop` update (goal `(0,1,0)`).
pub fn relax(n: [f32; 3]) -> [f32; 3] {
    [
        approach_by_increment(0.0, n[0], TILT_RATE),
        approach_by_increment(1.0, n[1], TILT_RATE),
        approach_by_increment(0.0, n[2], TILT_RATE),
    ]
}

fn s16(v: f32) -> f32 {
    f32::from(v as i32 as i16)
}

/// Height of the Track top for a given `oPosY` (vertices are truncated
/// toward zero by `transform_object_vertices`).
pub fn track_top_y(center_y: f32) -> f32 {
    s16(center_y + TRACK_TOP_LOCAL_Y)
}

/// Whether the truncated `(x, z)` lies on the Track top's integer footprint.
pub fn track_supports(center: Point, x: f32, z: f32) -> bool {
    let (xi, zi) = (s16(x), s16(z));
    (s16(center[0] + TRACK_LOCAL_MIN)..=s16(center[0] + TRACK_LOCAL_MAX)).contains(&xi)
        && (s16(center[2] + TRACK_LOCAL_MIN)..=s16(center[2] + TRACK_LOCAL_MAX)).contains(&zi)
}

/// What Mario's geometry query finds above a Track support point.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Lip {
    /// No pyramid ceiling over the point (the static ceiling is far away).
    NoCeiling,
    /// A pyramid ceiling, but higher than `SQUISH_MAX_GAP`.
    Clear(f32),
    /// `INPUT_SQUISHED` with a survivable gap (`10.1..=150`).
    Squish(f32),
    /// `INPUT_SQUISHED` but below `CRUSH_GAP`: crush damage.
    Crush(f32),
}

impl Lip {
    pub fn gap(self) -> Option<f32> {
        match self {
            Lip::NoCeiling => None,
            Lip::Clear(g) | Lip::Squish(g) | Lip::Crush(g) => Some(g),
        }
    }
    /// `act_squished` state-0 release (`spaceUnderCeil > 160`).
    pub fn releases(self) -> bool {
        self.gap().is_none_or(|g| g > RELEASE_GAP)
    }
}

/// `update_mario_geometry_inputs` for Mario on a floor at `floor_y` under a
/// pyramid whose (post-update) object normal is `normal`.
pub fn lip_contact(normal: [f32; 3], pivot: Point, x: f32, z: f32, floor_y: f32) -> Lip {
    Ceilings::new(normal, pivot).contact(x, z, floor_y)
}

/// The pyramid's ceilings and floors for one normal, in `find_ceil` /
/// `find_floor` list order (same result as `dyngeo::pyramid_ceil`, built once
/// per normal).
pub struct Ceilings(Vec<DynSurface>, Vec<DynSurface>);

impl Ceilings {
    pub fn new(normal: [f32; 3], pivot: Point) -> Self {
        let all = pyramid_surfaces(normal, pivot);
        let mut c: Vec<_> = all.iter().copied().filter(|s| s.class() == SurfaceClass::Ceiling).collect();
        c.sort_by_key(|s| s.v[0][1]);
        let f: Vec<_> = all.into_iter().filter(|s| s.class() == SurfaceClass::Floor).collect();
        Self(c, f)
    }
    pub fn ceil(&self, x: f32, y: f32, z: f32) -> Option<f32> {
        let cast = |v: f32| i32::from(v as i32 as i16);
        self.0.iter().find_map(|s| s.ceil_at(cast(x), cast(y), cast(z)))
    }
    /// Highest pyramid floor `find_floor(x, y, z)` would accept (`<= y + 78`).
    pub fn floor(&self, x: f32, y: f32, z: f32) -> Option<f32> {
        let (x, y, z) = (s16(x) as i32, s16(y) as i32, s16(z) as i32);
        self.1
            .iter()
            .filter_map(|s| {
                let [[x1, _, z1], [x2, _, z2], [x3, _, z3]] = s.v;
                if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) < 0
                    || (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) < 0
                    || (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) < 0
                    || s.n[1] == 0.0
                {
                    return None;
                }
                let h = -(x as f32 * s.n[0] + s.n[2] * z as f32 + s.origin_offset) / s.n[1];
                (y as f32 - (h + -78.0) >= 0.0).then_some(h)
            })
            .reduce(f32::max)
    }
    /// Mario standing on a Track top at `floor_y`: the Track must remain the
    /// selected floor (above the lava sheet, no pyramid top face at or above it).
    pub fn track_is_floor(&self, x: f32, z: f32, floor_y: f32) -> bool {
        floor_y > LAVA_Y && self.floor(x, floor_y, z).is_none_or(|h| h < floor_y)
    }
    pub fn contact(&self, x: f32, z: f32, floor_y: f32) -> Lip {
        classify(self.ceil(x, floor_y + 80.0, z), floor_y)
    }
}

fn classify(ceil: Option<f32>, floor_y: f32) -> Lip {
    match ceil {
        None => Lip::NoCeiling,
        Some(ceil) => {
            let gap = ceil - floor_y;
            if !(0.0..=SQUISH_MAX_GAP).contains(&gap) {
                Lip::Clear(gap)
            } else if gap < CRUSH_GAP {
                Lip::Crush(gap)
            } else {
                Lip::Squish(gap)
            }
        }
    }
}

/// Two-tick forecast of a Track-lip squish cancel.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LipForecast {
    /// The first Track tick: Track already at `track_center`, pyramid relaxed once.
    pub entry: Lip,
    /// The next tick: Track moved by `track_step` carrying Mario, pyramid relaxed again.
    pub next: Lip,
    /// Mario is still on the Track top on both ticks: inside its footprint,
    /// above the lava sheet and not under/onto a pyramid top face.
    pub supported: bool,
}

impl LipForecast {
    /// A clean, damage-free squish cancel on the Track (no lava, no crush).
    pub fn clean_cancel(&self) -> bool {
        matches!(self.entry, Lip::Squish(_)) && self.supported && self.next.releases()
    }
}

/// Exact forecast for Mario arriving at `(x, z)` on the Track whose centre is
/// `track_center` on that tick, with the pyramid's last on-rider (or current
/// off-rider) normal `normal_pre`.
pub fn lip_forecast(
    normal_pre: [f32; 3],
    pivot: Point,
    x: f32,
    z: f32,
    track_center: Point,
    track_step: Point,
) -> LipForecast {
    let n1 = relax(normal_pre);
    let n2 = relax(n1);
    let (c1, c2) = (Ceilings::new(n1, pivot), Ceilings::new(n2, pivot));
    forecast_with(&c1, &c2, x, z, track_center, track_step)
}

fn forecast_with(
    c1: &Ceilings,
    c2: &Ceilings,
    x: f32,
    z: f32,
    track_center: Point,
    track_step: Point,
) -> LipForecast {
    let top1 = track_top_y(track_center[1]);
    let next_center = [
        track_center[0] + track_step[0],
        track_center[1] + track_step[1],
        track_center[2] + track_step[2],
    ];
    let top2 = track_top_y(next_center[1]);
    let (x2, z2) = (x + track_step[0], z + track_step[2]);
    LipForecast {
        entry: c1.contact(x, z, top1),
        next: c2.contact(x2, z2, top2),
        supported: track_supports(track_center, x, z)
            && track_supports(next_center, x2, z2)
            && c1.track_is_floor(x, z, top1)
            && c2.track_is_floor(x2, z2, top2),
    }
}

/// Mario is on the raised corner: opposite the X load by at least
/// [`LIP_OPPOSITE_SIDE`] (only meaningful once `|nx|` is non-trivial).
pub fn lip_side_ok(normal: [f32; 3], pivot: Point, x: f32) -> bool {
    normal[0] != 0.0 && normal[0].signum() * (x - pivot[0]) <= -LIP_OPPOSITE_SIDE
}

/// Whether `z` truncates into the lip window.
pub fn in_lip_z(z: f32) -> bool {
    (LIP_Z.0..=LIP_Z.1).contains(&s16(z))
}

/// A combined tilt target `(s * nx >= nx_min, nz >= nz_min)` for the lip
/// squish: the X component must be loaded on the side **opposite** where
/// Mario will meet the lip.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LipTarget {
    /// Sign of the X load (`+1`: load `+x`, meet the lip at `x < pivot - 106`).
    pub side: f32,
    pub nx_min: f32,
    pub nz_min: f32,
}

impl LipTarget {
    /// Default from the inverse study: pre-update `nz >= 0.40`, and an X
    /// load the exact forecast still accepts after a short traverse.
    pub const fn new(side: f32) -> Self {
        Self { side, nx_min: 0.30, nz_min: LIP_NZ_MIN }
    }
    /// Keep an existing `-x` load only once it already meets the departure
    /// size (`nx <= -0.36`); otherwise load `+x`: the census shows `+x` loads
    /// reach the lip window earlier (f3515+) and with smaller `|nx|` (0.27+)
    /// than `-x` loads (f3520+, `|nx| >= 0.42`).
    pub fn for_state(normal: [f32; 3], _pivot: Point, _x: f32) -> Self {
        let side = if normal[0] <= -0.36 { -1.0 } else { 1.0 };
        Self::new(side)
    }
    pub fn met(&self, n: [f32; 3]) -> bool {
        self.side * n[0] >= self.nx_min && n[2] >= self.nz_min
    }
    /// Rate-limited frames until [`Self::met`] (each component moves 0.01/frame).
    pub fn deficit_frames(&self, n: [f32; 3]) -> f32 {
        let dx = (self.nx_min - self.side * n[0]).max(0.0);
        let dz = (self.nz_min - n[2]).max(0.0);
        // 0.01 is inexact in f32: absorb the representation error before ceil.
        (dx.max(dz) / TILT_RATE - 1e-3).ceil().max(0.0)
    }
    /// The world-space lip aim point for this target: the raised `-side`
    /// corner of the pyramid's `+z` edge, on the Track lip strip (the census
    /// in this module's tests puts every early-phase clean cancel within a
    /// few units of `pivot_x - side * 240`, `z = -306`).
    pub fn lip_point(&self, pivot: Point) -> [f32; 2] {
        [pivot[0] - self.side * 240.0, -305.5]
    }
    /// Track-centre `x` window (on the squish tick) in which the census
    /// finds clean cancels for this side: the Track top must already be above
    /// the lava (`> -3071`) and still low enough to leave `>= 10.1` under the
    /// raised corner. `+x` loads open first (f3515..f3522 phases) and need
    /// the smallest `|nx|`; `-x` loads only from f3520 with `|nx| >= 0.42`.
    pub fn track_window(&self) -> (f32, f32) {
        if self.side > 0.0 { (-1968.0, -1910.0) } else { (-1928.0, -1894.0) }
    }
    /// The top-face local point that loads this target. Mario must stay above
    /// the lava sheet (`y >= -3071`, local height `>= 154`); for a stationary
    /// rider that caps the horizontal tilt near `0.545` ([`lava_frontier_nz`]).
    /// At local `(122, 136)` the steady state is about `(0.32, 0.84, 0.43)`,
    /// a few units above the lava.
    pub fn load_local(&self) -> [f32; 2] {
        [self.side * 122.0, 136.0]
    }
}

/// Live Pyramid-2 / Track context read from the object list (`None` outside
/// BitFS area 1 or while Pyramid 2 is unloaded).
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LipCtx {
    pub pyramid_slot: u16,
    /// Raw `oTiltingPyramidNormal{X,Y,Z}` after this tick's update.
    pub normal: [f32; 3],
    /// Mario is the pyramid's rider (`floor_obj` and the behaviour flag).
    pub on_pyramid: bool,
    /// `(slot, oPos)` of the Track platform while it is within 1500 units.
    pub track: Option<(u16, Point)>,
}

impl LipCtx {
    pub fn read(s: &St) -> Option<Self> {
        if s.zone() != (19, 1) {
            return None;
        }
        let p = s
            .objects()
            .iter()
            .find(|o| o.pos == PYRAMID2_PIVOT && o.bhv_name() == "bhvBitfsTiltingInvertedPyramid")?;
        let track = s
            .objects()
            .iter()
            .find(|o| {
                o.bhv_name() == "bhvPlatformOnTrack" && (o.pos[0] - PYRAMID2_PIVOT[0]).abs() < 1500.0
            })
            .map(|o| (o.slot, o.pos));
        Some(Self {
            pyramid_slot: p.slot,
            normal: p.pyramid_normal,
            on_pyramid: s.floor_obj == Some(p.slot)
                && p.pyramid_mario_on_platform == 1
                && s.action & ACT_FLAG_AIR == 0,
            track,
        })
    }
    pub fn on_track(&self, s: &St) -> bool {
        self.track.is_some_and(|(slot, _)| s.floor_obj == Some(slot))
    }
    /// Forecast for Mario standing still on the Track: next tick the Track
    /// carries him by `TRACK_STEP_NEAR_PYRAMID2` and the off-rider normal relaxes.
    pub fn next_tick(&self, s: &St) -> Option<LipForecast> {
        let (_, c) = self.track.filter(|_| self.on_track(s))?;
        let step = TRACK_STEP_NEAR_PYRAMID2;
        let next = [c[0] + step[0], c[1] + step[1], c[2] + step[2]];
        Some(lip_forecast(self.normal, PYRAMID2_PIVOT, s.pos[0] + step[0], s.pos[2] + step[2], next, step))
    }
}

/// Mario touching the burning sheet (or already lava-boosting): every BitFS
/// squish there costs health, so it can never count as a clean cancel.
pub fn on_lava(s: &St) -> bool {
    s.action == obrrt_core::ACT_LAVA_BOOST
        || (s.floor_type == SURFACE_BURNING && s.action & ACT_FLAG_AIR == 0)
        || (s.floor_type == SURFACE_BURNING && s.pos[1] <= s.floor_y + 1.0)
}

/// **Lava frontier.** Largest steady-state `nz` a stationary rider can hold
/// for a given `|nx|` while standing at or above the lava sheet (local top
/// height `>= 154`): the rider's own corner sinks as the tilt grows. Measured
/// by riding the exact recurrence to rest on a 4-unit grid of top-face points
/// (`frontier_matches_the_rider_recurrence`); linear between samples.
pub fn lava_frontier_nz(nx_abs: f32) -> f32 {
    const T: [(f32, f32); 10] = [
        (0.00, 0.545),
        (0.10, 0.536),
        (0.15, 0.521),
        (0.20, 0.504),
        (0.25, 0.483),
        (0.28, 0.466),
        (0.30, 0.455),
        (0.32, 0.438),
        (0.35, 0.416),
        (0.40, 0.372),
    ];
    let x = nx_abs.clamp(0.0, 0.40);
    T.windows(2)
        .find(|w| x <= w[1].0)
        .map(|w| w[0].1 + (w[1].1 - w[0].1) * (x - w[0].0) / (w[1].0 - w[0].0))
        .unwrap_or(0.372)
}

/// Every pre-update raw normal `(nx, ny, nz)` on a `step` grid whose
/// forecast is a clean cancel for **some** truncated lip point on the Track
/// at `track_center` (`x` scanned every `dx` units across the Track,
/// `z in LIP_Z`). Used to measure the manifold, not inside search loops.
pub fn lip_window(
    pivot: Point,
    track_center: Point,
    track_step: Point,
    ny: &[f32],
    nx_range: (f32, f32),
    nz_range: (f32, f32),
    step: f32,
    dx: f32,
) -> Vec<([f32; 3], [f32; 2])> {
    let mut out = vec![];
    let n = |r: (f32, f32)| ((r.1 - r.0) / step).round() as i32;
    for &y in ny {
        for i in 0..=n(nx_range) {
            let nx = nx_range.0 + i as f32 * step;
            for k in 0..=n(nz_range) {
                let nz = nz_range.0 + k as f32 * step;
                let normal = [nx, y, nz];
                let n1 = relax(normal);
                let (c1, c2) = (Ceilings::new(n1, pivot), Ceilings::new(relax(n1), pivot));
                let lo = track_center[0] + TRACK_LOCAL_MIN;
                let mut x = lo;
                'scan: while x <= track_center[0] + TRACK_LOCAL_MAX {
                    for z in [LIP_Z.0, -300.0, LIP_Z.1] {
                        let f = forecast_with(&c1, &c2, x, z, track_center, track_step);
                        if f.clean_cancel() {
                            out.push((normal, [x, z]));
                            break 'scan;
                        }
                    }
                    x += dx;
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `docs/ASTRA_BITFS_INVERSE_MANIFOLD.md` JP diagnostic: pre-update raw
    /// normal (-0.50, 0.70, 0.42), Mario idle at (-1838, -3052, -306), Track
    /// centre (-1943.6484, -3257.7363) on JP tick 3518 -> ACT_SQUISHED with
    /// gap 77.339111328125, released on tick 3519 at (-1830, -3046, -306).
    #[test]
    fn reproduces_the_jp_lip_squish_diagnostic_exactly() {
        let track = [-1943.6484375f32, -3257.736328125, 0.0];
        assert_eq!(track_top_y(track[1]), -3052.0);
        assert!(track_supports(track, -1838.0, -306.0));
        let f = lip_forecast(
            [-0.50, 0.70, 0.42],
            PYRAMID2_PIVOT,
            -1838.0,
            -306.0,
            track,
            TRACK_STEP_NEAR_PYRAMID2,
        );
        assert_eq!(f.entry, Lip::Squish(77.339111328125), "{f:?}");
        assert!(f.supported);
        assert!(f.next.releases(), "{f:?}");
        assert!(f.clean_cancel());
        // The same normal one wall-radius back (z = -356) is not on the lip.
        assert!(!track_supports(track, -1838.0, -356.0) || !in_lip_z(-356.0));
    }

    /// `docs/ASTRA_BITFS_TRACK_SQUISH_SIM.md`: the four power-on Track-lip
    /// landings reach nz >= 0.40 at z ~ -300 but have no pyramid ceiling.
    #[test]
    fn power_on_lip_landings_have_no_ceiling() {
        // (pre-update raw normal, Mario x, z, Track centre at contact)
        let cases = [
            // angled, f3520 (normal recorded on the contact tick is n1; undo one relax).
            ([0.083891, 0.849203, 0.447467], -1865.458, -295.733, [-1927.6484, -3245.7363, 0.0]),
            // track_lip, f3523.
            ([0.068215, 0.839493, 0.457467], -1896.487, -299.682, [-1903.6484, -3227.7363, 0.0]),
            // cross, f3523.
            ([0.192737, 0.879265, 0.454283], -1977.914, -300.016, [-1903.6484, -3227.7363, 0.0]),
        ];
        for (n, x, z, c) in cases {
            let f = lip_forecast(n, PYRAMID2_PIVOT, x, z, c, TRACK_STEP_NEAR_PYRAMID2);
            assert_eq!(f.entry, Lip::NoCeiling, "{n:?} {x} {z}: {f:?}");
            assert!(!lip_side_ok(n, PYRAMID2_PIVOT, x), "{n:?} {x}");
        }
    }

    #[test]
    fn relax_and_target_frames() {
        assert_eq!(relax([0.5, 0.7, -0.005]), [0.49, 0.71, 0.0]);
        let t = LipTarget::new(1.0);
        assert!(t.met([0.31, 0.8, 0.41]));
        assert!(!t.met([-0.31, 0.8, 0.41]));
        assert_eq!(t.deficit_frames([0.10, 0.9, 0.35]), 20.0);
        assert_eq!(LipTarget::for_state([-0.4, 0.9, 0.3], PYRAMID2_PIVOT, -1600.).side, -1.0);
        assert_eq!(LipTarget::for_state([0.0, 1.0, 0.0], PYRAMID2_PIVOT, -2100.).side, 1.0);
        assert_eq!(LipTarget::for_state([-0.26, 0.9, 0.3], PYRAMID2_PIVOT, -2100.).side, 1.0);
        let p = t.lip_point(PYRAMID2_PIVOT);
        assert!(lip_side_ok([0.3, 0.8, 0.4], PYRAMID2_PIVOT, p[0]));
        assert!(in_lip_z(p[1]));
    }

    /// The lava frontier table agrees with the exact rider recurrence: no
    /// stationary rider above the lava rests beyond it, the load point used by
    /// `PyramidOscillate` rests on it above the lava, and the earliest
    /// census entry normal leaves no margin for a traverse.
    #[test]
    fn frontier_matches_the_rider_recurrence() {
        use super::super::dyngeo::{TiltingPyramid, pyramid_top_offset};
        let rest = |local: [f32; 2]| {
            let mut p = TiltingPyramid::LEVEL;
            for _ in 0..300 {
                p.step(Some(pyramid_top_offset(p.normal, local)));
            }
            (p.normal, pyramid_top_offset(p.normal, local)[1])
        };
        for lx in (0..=300).step_by(20) {
            for lz in (0..=300).step_by(20) {
                let (n, h) = rest([lx as f32, lz as f32]);
                if h >= 154.0 {
                    assert!(n[2] <= lava_frontier_nz(n[0].abs()) + 0.012, "({lx},{lz}) {n:?} h={h}");
                }
            }
        }
        let (n, h) = rest(LipTarget::new(1.0).load_local());
        assert!(h >= 154.0 && n[0] >= 0.31 && n[2] >= 0.42, "{n:?} h={h}");
        // Earliest clean entry (census f3516, ny 0.85): (0.31, 0.44) sits on
        // the frontier, so any traverse decay (0.01/tick) pushes it out.
        assert!(0.44 > lava_frontier_nz(0.31 + 0.05));
    }

    /// Manifold census printed for the report (`--ignored --nocapture`).
    #[test]
    #[ignore]
    fn print_lip_window_census() {
        for k in [-4i32, -2, 0, 1, 2, 3, 4, 6, 8, 10] {
            let c = [
                -1943.6484375 + 8.0 * k as f32,
                -3257.736328125 + 6.0 * k as f32,
                0.0,
            ];
            let w = lip_window(
                PYRAMID2_PIVOT,
                c,
                TRACK_STEP_NEAR_PYRAMID2,
                &[0.70, 0.75, 0.80, 0.85, 0.90],
                (-0.60, 0.60),
                (0.30, 0.60),
                0.01,
                4.0,
            );
            let min_s = w.iter().map(|(n, _)| n[0].abs() + n[2]).fold(f32::INFINITY, f32::min);
            let min_ax = w.iter().map(|(n, _)| n[0].abs()).fold(f32::INFINITY, f32::min);
            let min_nz = w.iter().map(|(n, _)| n[2]).fold(f32::INFINITY, f32::min);
            let sides = w.iter().all(|(n, p)| lip_side_ok(*n, PYRAMID2_PIVOT, p[0]));
            println!(
                "f{} track=({:.1},{:.1}) top={} rows={} min|nx|={min_ax:.2} min nz={min_nz:.2} min S={min_s:.2} all_opposite_side={sides}",
                3518 + k,
                c[0],
                c[1],
                track_top_y(c[1]),
                w.len()
            );
            for ny in [0.70f32, 0.75, 0.80, 0.85, 0.90] {
                let best = w
                    .iter()
                    .filter(|(n, _)| n[1] == ny)
                    .min_by(|a, b| (a.0[0].abs() + a.0[2]).total_cmp(&(b.0[0].abs() + b.0[2])));
                if let Some((n, p)) = best {
                    println!("   ny={ny:.2} smallest-S normal {n:?} at {p:?}");
                }
            }
        }
    }
}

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
//!
//! Whole-lap picture (`docs/FABLE_BITFS_0XA_Z473_FRONTIER.md`): the Track
//! runs on the line `z = 0` ([`BITFS_TRACK_PATH`], [`track_lap`]), so no
//! Track surface exists north of `z = -306`; at `z = -473` the only squish
//! is the pyramid underside over the burning sheet ([`pixel_squish`]). The
//! Track passes Pyramid 2 twice per lap ([`TrackPass`]): the return pass
//! mirrors the outbound one (`-x` load, east corner, `(-8, -6)` carry) and
//! has the same crossing budget ([`cross_budget_tick`]).
use super::dyngeo::{
    DynSurface, SQUISH_MAX_GAP, SurfaceClass, TILT_LEVER, TILT_RATE, TrackPlatform, TrackStep, WAYPOINT_FLAGS_END,
    Waypoint, approach_by_increment, pyramid_surfaces, tilt_goal,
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

/// One pyramid tick before Mario's action. A PU affects the full lever arm,
/// whereas only the later floor query wraps to s16. The platform pointer
/// and the behavior's previous-contact latch are independent.
pub fn pyramid_carry(
    pyramid: &mut super::dyngeo::TiltingPyramid,
    pivot: Point,
    mario_object: Point,
    attached: bool,
) -> Point {
    let dist = std::array::from_fn(|i| mario_object[i] - pivot[i]);
    pyramid.step(attached.then_some(dist))
}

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
    /// The ceiling `find_ceil` selects and its unit normal (for the
    /// `act_squished` steep-ceiling push, `ceil->normal.y > -0.5`).
    pub fn ceil_surf(&self, x: f32, y: f32, z: f32) -> Option<(f32, [f32; 3])> {
        let cast = |v: f32| i32::from(v as i32 as i16);
        self.0.iter().find_map(|s| s.ceil_at(cast(x), cast(y), cast(z)).map(|h| (h, s.n)))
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
    /// Which Track pass the carry is staged for.
    pub pass: TrackPass,
}

/// The Track passes Pyramid 2 twice per lap (`track_lap`): **outbound**
/// rising `(+8, +6)` per tick (f3515.., clean carries only for a `+x` load
/// under the west corner) and, about 270 ticks later, on the **return**
/// descending `(-8, -6)` (f3786..=f3796, clean carries only for a `-x` load
/// under the east corner).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrackPass {
    Outbound,
    Return,
}

/// Track centre `x` past which the outbound pass has no clean carry left
/// (census: none from f3527, centre `-1871.6`).
pub const OUTBOUND_SPENT_X: f32 = -1860.0;

impl TrackPass {
    /// The pass a rider on Pyramid 2 should stage for, from the Track centre
    /// and its direction of travel (`dir_x`): the return pass once the Track
    /// is east of the outbound window or already coming back above the lava.
    pub fn next(center: Point, dir_x: f32) -> Self {
        if (dir_x >= 0.0 && center[0] > OUTBOUND_SPENT_X) || (dir_x < 0.0 && center[0] >= -1975.0) {
            TrackPass::Return
        } else {
            TrackPass::Outbound
        }
    }
    /// X load sign the pass needs.
    pub fn side(self) -> f32 {
        if self == TrackPass::Return { -1.0 } else { 1.0 }
    }
    /// Rider displacement per tick near Pyramid 2 on this pass.
    pub fn step(self) -> Point {
        let [x, y, z] = TRACK_STEP_NEAR_PYRAMID2;
        if self == TrackPass::Return { [-x, -y, z] } else { [x, y, z] }
    }
}

impl LipTarget {
    /// Default from the inverse study: pre-update `nz >= 0.40`, and an X
    /// load the exact forecast still accepts after a short traverse.
    pub const fn new(side: f32) -> Self {
        Self { side, nx_min: 0.30, nz_min: LIP_NZ_MIN, pass: TrackPass::Outbound }
    }
    /// Keep an existing `-x` load only once it already meets the departure
    /// size (`nx <= -0.36`); otherwise load `+x`: the census shows `+x` loads
    /// reach the lip window earlier (f3515+) and with smaller `|nx|` (0.27+)
    /// than `-x` loads (f3520+, `|nx| >= 0.42`).
    pub fn for_state(normal: [f32; 3], _pivot: Point, _x: f32) -> Self {
        let side = if normal[0] <= -0.36 { -1.0 } else { 1.0 };
        Self::new(side)
    }
    /// Target for the return pass: load `-x`, stage east of the raised east
    /// corner, let the descending Track carry Mario `-8` under it.
    pub const fn returning() -> Self {
        Self { side: -1.0, nx_min: 0.30, nz_min: LIP_NZ_MIN, pass: TrackPass::Return }
    }
    /// [`Self::for_state`] on the outbound pass, [`Self::returning`] once
    /// the live Track is on (or headed for) its return pass.
    pub fn for_ctx(ctx: &LipCtx) -> Self {
        match ctx.pass() {
            Some(TrackPass::Return) => Self::returning(),
            _ => Self::for_state(ctx.normal, PYRAMID2_PIVOT, 0.0),
        }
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
    /// Track-carry staging point just west of the raised corner (`side = +1`)
    /// for a boarding Track centre `track_x` (defaulting to the earliest
    /// above-lava boarding tick f3515, `track_x = -1967.6`). Matches the
    /// census staging-box centre across f3515..=f3522 (`-2191..=-2141`,
    /// `z = -306.5`, which truncates to `s16(-306)` on the Track lip).
    /// For `side = -1` (east corner, where Track carry moves away from the
    /// corner), falls back to [`Self::lip_point`].
    ///
    /// On the return pass (`side = -1`) the mirror: just east of the raised
    /// east corner, census boards `x = -1711.5` (Track centre `-1949.7`,
    /// f3796) to `-1782.5` (`-1869.7`, f3786).
    pub fn carry_staging_point(&self, pivot: Point, track_x: Option<f32>) -> [f32; 2] {
        if self.pass == TrackPass::Return {
            let dx = track_x.map_or(0.0, |tx| (tx - (-1949.6797)).clamp(0.0, 80.0));
            return [pivot[0] + 236.0 - 0.85 * dx, -306.5];
        }
        if self.side < 0.0 {
            return self.lip_point(pivot);
        }
        let dx = track_x.map_or(0.0, |tx| (tx - (-1967.6484)).clamp(0.0, 56.0));
        [pivot[0] - 246.0 + 0.9 * dx, -306.5]
    }
    /// Track-centre `x` window (on the boarding tick for `+1` carry: f3515..f3522)
    /// in which the census finds clean cancels for this side: the Track top must
    /// already be above the lava (`> -3071`) and still low enough to leave
    /// `>= 10.1` under the raised corner. `+x` loads open first (f3515..f3522
    /// phases) and need the smallest `|nx|`; on the outbound pass `-x` loads
    /// only squish from f3520 with `|nx| >= 0.42` and never via Track carry
    /// (the Track moves away from the east corner).
    ///
    /// Return pass: centre `-1950..=-1869` (f3796 back to f3786), entered
    /// from the east.
    pub fn track_window(&self) -> (f32, f32) {
        if self.pass == TrackPass::Return {
            return (-1950.0, -1869.0);
        }
        if self.side > 0.0 { (-1968.0, -1910.0) } else { (-1928.0, -1894.0) }
    }
    /// The top-face local point that loads this target on the lava
    /// frontier (rest normal `nx >= 0.47`, `nz >= 0.22`, local height
    /// `>= 154`, i.e. above the lava sheet; `frontier_matches_the_rider_recurrence`).
    /// `+X`-heavy (`175, 70`): [`cross_budget`] shows the clean boarding
    /// window opens latest for `nx ~ 0.50`. During the zero-A traverse across
    /// the `+Z` half to the west corner `nx` trades 1-for-1 into `nz` while
    /// `ny` drops toward `0.79`.
    pub fn load_local(&self) -> [f32; 2] {
        [self.side * 175.0, 70.0]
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
    /// Sign of the Track's travel in `x` (`oHome` trails `oPos` by less
    /// than 300 path units: `platform_on_track_act_move_along_track`).
    pub track_dir: f32,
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
            .map(|o| {
                // `oHome` is re-seated on the path every 300 units travelled.
                let trailing = (o.pos[0] - o.home[0]).abs() <= 310.0 && (o.pos[1] - o.home[1]).abs() <= 310.0;
                (o.slot, o.pos, if trailing && o.pos[0] < o.home[0] { -1.0f32 } else { 1.0 })
            });
        let track_dir = track.map_or(1.0, |t| t.2);
        let track = track.map(|t| (t.0, t.1));
        Some(Self {
            pyramid_slot: p.slot,
            normal: p.pyramid_normal,
            on_pyramid: s.floor_obj == Some(p.slot)
                && p.pyramid_mario_on_platform == 1
                && s.action & ACT_FLAG_AIR == 0,
            track,
            track_dir,
        })
    }
    /// The pass to stage for (`None` while the Track is out of range).
    pub fn pass(&self) -> Option<TrackPass> {
        self.track.map(|(_, c)| TrackPass::next(c, self.track_dir))
    }
    /// Ticks until the returning Track centre reaches `target_x`.
    pub fn frames_until_return_x(&self, target_x: f32) -> Option<u32> {
        let (_, c) = self.track?;
        frames_until_return_x(c, self.track_dir, target_x, 400)
    }
    /// Rider displacement the Track applies on the next tick near Pyramid 2.
    pub fn track_step(&self) -> Point {
        let [x, y, z] = TRACK_STEP_NEAR_PYRAMID2;
        [self.track_dir * x, self.track_dir * y, z]
    }
    pub fn on_track(&self, s: &St) -> bool {
        self.track.is_some_and(|(slot, _)| s.floor_obj == Some(slot))
    }
    /// Forecast for Mario standing still on the Track: next tick the Track
    /// carries him by `TRACK_STEP_NEAR_PYRAMID2` and the off-rider normal relaxes.
    pub fn next_tick(&self, s: &St) -> Option<LipForecast> {
        let (_, c) = self.track.filter(|_| self.on_track(s))?;
        let step = self.track_step();
        let next = [c[0] + step[0], c[1] + step[1], c[2] + step[2]];
        Some(lip_forecast(self.normal, PYRAMID2_PIVOT, s.pos[0] + step[0], s.pos[2] + step[2], next, step))
    }
    /// Multi-tick Track-carry forecast for Mario standing still on the Track
    /// (horizon 4 ticks, 1- or 2-tick entry).
    pub fn carry(&self, s: &St) -> Option<CarryForecast> {
        let (_, c) = self.track.filter(|_| self.on_track(s))?;
        Some(carry_forecast(self.normal, PYRAMID2_PIVOT, [s.pos[0], s.pos[2]], c, self.track_step(), 4))
    }
    /// Live one-tick Track-carry staging box for the current pyramid normal
    /// and Track pose (fast narrow scan around the raised west corner).
    pub fn staging_box(&self) -> Option<StagingBox> {
        let (_, c) = self.track?;
        staging_box_fast(self.normal, PYRAMID2_PIVOT, c, self.track_step())
    }
    /// Live staging aim point: exact [`Self::staging_box`] centre when the
    /// box is already open for the current normal/Track, otherwise the
    /// Track-phase-adjusted west-corner staging point from [`LipTarget`].
    pub fn carry_aim(&self, t: &LipTarget) -> [f32; 2] {
        if let Some(sb) = self.staging_box() {
            return sb.center();
        }
        t.carry_staging_point(PYRAMID2_PIVOT, self.track.map(|(_, c)| c[0]))
    }
}

// ---------------------------------------------------------------------------
// Track carry: board the Track just west of the raised corner, let the
// platform displacement carry Mario under it.
// ---------------------------------------------------------------------------

/// Why only the Track can put Mario into a lip squish pixel: every
/// `perform_ground_quarter_step` refuses a step with `floorHeight + 160 >=
/// ceilHeight`, and an air step into such a pixel lands without moving
/// (`AIR_STEP_LANDED`, `x`/`z` unchanged). `apply_mario_platform_displacement`
/// runs after `update_terrain_objects` and before Mario, with no ceiling
/// check. So Mario stands (or walks off the pyramid corner) on the Track at
/// tick `f` outside the overhang, and on tick `f+1` the Track's `(+8, +6, 0)`
/// carries him under it, where `INPUT_SQUISHED` fires before his own step.
///
/// One tick of the carry model. Tick 0 is the boarding tick `f`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CarryTick {
    pub tick: u32,
    /// Mario's `(x, z)` at `update_mario_geometry_inputs` time (after the carry).
    pub pos: [f32; 2],
    /// Track top (`floorHeight`) on this tick.
    pub top: f32,
    /// Pyramid normal used by this tick's collision (post-update).
    pub normal: [f32; 3],
    pub lip: Lip,
    /// On the Track footprint, above the lava, no pyramid top face within
    /// 78 above (`find_floor` keeps the Track).
    pub supported: bool,
    /// The selected ceiling is steep (`normal.y > -0.5`): `act_squished`
    /// pushes Mario 10 units along it.
    pub steep: bool,
}

/// Outcome of [`carry_forecast`].
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Carry {
    /// `(x0, z0)` is not a valid boarding point at tick 0 (off the Track, on
    /// the lava, under a pyramid top within 78, or already under a ceiling).
    BadBoard,
    /// No `INPUT_SQUISHED` within the horizon (or the Track was lost first).
    NoEntry,
    /// `ACT_SQUISHED` on tick `entry` with `gap`, released by `act_squished`
    /// state 0 (`spaceUnderCeil > 160`, `squishTimer = 0`) on tick `release`
    /// with the Track still the floor: a clean, damage-free squish cancel.
    Clean { entry: u32, gap: f32, release: u32 },
    /// `spaceUnderCeil < 10.1` on tick `tick`: crush damage.
    Crush { entry: u32, tick: u32 },
    /// The Track stopped being Mario's floor while squished (lava, footprint).
    Unsupported { entry: u32, tick: u32 },
}

impl Carry {
    pub fn clean(self) -> bool {
        matches!(self, Carry::Clean { .. })
    }
    pub fn entry(self) -> Option<u32> {
        match self {
            Carry::Clean { entry, .. } | Carry::Crush { entry, .. } | Carry::Unsupported { entry, .. } => Some(entry),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct CarryForecast {
    pub ticks: Vec<CarryTick>,
    pub outcome: Carry,
}

/// Precomputed collision for a relaxing pyramid: `chain[k]` is tick `k`'s
/// geometry (`chain[0]` uses `n_board`, then one off-rider relax per tick).
pub struct CarryChain {
    pub pivot: Point,
    pub normals: Vec<[f32; 3]>,
    pub ceilings: Vec<Ceilings>,
}

impl CarryChain {
    pub fn new(n_board: [f32; 3], pivot: Point, horizon: u32) -> Self {
        let mut normals = vec![n_board];
        for _ in 0..horizon {
            normals.push(relax(*normals.last().unwrap()));
        }
        let ceilings = normals.iter().map(|&n| Ceilings::new(n, pivot)).collect();
        Self { pivot, normals, ceilings }
    }
    pub fn horizon(&self) -> u32 {
        self.normals.len() as u32 - 1
    }
}

fn add(a: Point, b: Point, k: f32) -> Point {
    [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k]
}

/// Track-supported test for tick `k` (footprint, lava, 78u snap-up rule).
fn carry_supported(c: &Ceilings, center: Point, x: f32, z: f32, top: f32) -> bool {
    track_supports(center, x, z) && c.track_is_floor(x, z, top)
}

/// `act_squished`'s steep push: `perform_ground_step` with a 10 u/f velocity
/// along the ceiling's horizontal normal (Track floor `normal.y == 1`, so a
/// quarter step is 2.5 units). Returns the new position, or `None` when a
/// quarter step leaves the Track (Mario would drop onto the lava sheet).
fn steep_push(c: &Ceilings, center: Point, pos: [f32; 2], top: f32, n: [f32; 3]) -> Option<[f32; 2]> {
    let h = n[0].hypot(n[2]);
    if h < 1e-6 {
        return Some(pos);
    }
    let q = [n[0] / h * 2.5, n[2] / h * 2.5];
    let mut p = pos;
    for _ in 0..4 {
        let next = [p[0] + q[0], p[1] + q[1]];
        if c.floor(next[0], top, next[1]).is_some_and(|f| f >= top) {
            // Steps up onto the pyramid top: no ceiling there next tick.
            return Some(next);
        }
        if !track_supports(center, next[0], next[1]) {
            return None;
        }
        if c.ceil(next[0], top + 80.0, next[1]).is_some_and(|ce| top + 160.0 >= ce) {
            break; // GROUND_STEP_HIT_WALL_STOP_QSTEPS
        }
        p = next;
    }
    Some(p)
}

/// **Track-carry forecast.** Mario boards the Track at `board` on tick 0
/// (Track centre `track_board`, pyramid normal `n_board`: the live
/// `oTiltingPyramidNormal` read on the boarding tick) and then stands still.
/// Each later tick the Track moves by `step` carrying him, the off-rider
/// pyramid relaxes 0.01, and his geometry query runs. Once `ACT_SQUISHED`,
/// state 0 releases at `gap > 160`, crushes at `gap < 10.1`, and pushes him
/// 10 units along a steep ceiling (quarter steps blocked at `gap <= 160`).
pub fn carry_forecast(n_board: [f32; 3], pivot: Point, board: [f32; 2], track_board: Point, step: Point, horizon: u32) -> CarryForecast {
    carry_with(&CarryChain::new(n_board, pivot, horizon), board, track_board, step, true, horizon)
}

/// [`carry_forecast`] on a precomputed chain (`trace = false` skips the tick
/// log; no entry by tick `max_entry` ends the forecast as `NoEntry`).
pub fn carry_with(chain: &CarryChain, board: [f32; 2], track_board: Point, step: Point, trace: bool, max_entry: u32) -> CarryForecast {
    let mut ticks = vec![];
    let mut pos = board;
    let mut entry: Option<(u32, f32)> = None;
    for k in 0..=chain.horizon() {
        let c = &chain.ceilings[k as usize];
        let center = add(track_board, step, k as f32);
        if k > 0 {
            pos = [pos[0] + step[0], pos[1] + step[2]];
        }
        let top = track_top_y(center[1]);
        let surf = c.ceil_surf(pos[0], top + 80.0, pos[1]);
        let lip = classify(surf.map(|s| s.0), top);
        let supported = carry_supported(c, center, pos[0], pos[1], top);
        let steep = surf.is_some_and(|s| s.1[1] > -0.5);
        if trace {
            ticks.push(CarryTick { tick: k, pos, top, normal: chain.normals[k as usize], lip, supported, steep });
        }
        let outcome = match entry {
            None if k == 0 => (!supported || !matches!(lip, Lip::NoCeiling | Lip::Clear(_))).then_some(Carry::BadBoard),
            None if !supported => Some(Carry::NoEntry),
            None => match lip {
                Lip::Crush(_) => Some(Carry::Crush { entry: k, tick: k }),
                Lip::Squish(g) => {
                    entry = Some((k, g));
                    None
                }
                _ => (k >= max_entry).then_some(Carry::NoEntry),
            },
            Some((e, g)) => {
                if !supported {
                    Some(Carry::Unsupported { entry: e, tick: k })
                } else if lip.releases() {
                    Some(Carry::Clean { entry: e, gap: g, release: k })
                } else if lip.gap().is_some_and(|g| g < CRUSH_GAP) {
                    Some(Carry::Crush { entry: e, tick: k })
                } else {
                    None
                }
            }
        };
        if let Some(outcome) = outcome {
            return CarryForecast { ticks, outcome };
        }
        // Squished this tick (entry or still pinned): steep-ceiling push.
        if entry.is_some()
            && let Some((_, n)) = surf.filter(|_| steep)
        {
            match steep_push(c, center, pos, top, n) {
                Some(p) => pos = p,
                None => {
                    let e = entry.unwrap().0;
                    return CarryForecast { ticks, outcome: Carry::Unsupported { entry: e, tick: k } };
                }
            }
        }
    }
    let outcome = match entry {
        // Still pinned at the horizon: not a usable cancel.
        Some((e, _)) => Carry::Crush { entry: e, tick: chain.horizon() + 1 },
        None => Carry::NoEntry,
    };
    CarryForecast { ticks, outcome }
}

/// A clean Track-carry boarding point for one boarding-tick normal.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CarryBoard {
    pub board: [f32; 2],
    pub entry: u32,
    pub gap: f32,
    pub release: u32,
}

/// Every integer boarding pixel on the Track lip strip (`z` in `z_range`,
/// `x` across the Track footprint) whose carry forecast is clean with the
/// squish entered on a tick in `1..=max_entry` (tick 1 is the one-tick carry
/// that needs no waiting on the Track). Pixel centres `+0.5` are used so the
/// truncation matches a float position inside that pixel.
pub fn carry_boards(chain: &CarryChain, track_board: Point, step: Point, z_range: (i32, i32), max_entry: u32) -> Vec<CarryBoard> {
    let mut out = vec![];
    // The tilted top face never reaches 480 units past the pivot.
    let lo = (s16(track_board[0] + TRACK_LOCAL_MIN) as i32).max(chain.pivot[0] as i32 - 480);
    let hi = (s16(track_board[0] + TRACK_LOCAL_MAX) as i32).min(chain.pivot[0] as i32 + 480);
    for zi in z_range.0..=z_range.1 {
        for xi in lo..=hi {
            // Truncation toward zero: negative pixel `xi` holds (xi - 1, xi].
            let p = [xi as f32 + 0.5 * (xi as f32).signum(), zi as f32 + 0.5 * (zi as f32).signum()];
            if let Carry::Clean { entry, gap, release } = carry_with(chain, p, track_board, step, false, max_entry).outcome {
                out.push(CarryBoard { board: p, entry, gap, release });
            }
        }
    }
    out
}

/// The Track-carry staging box for one boarding normal: the bounding box of
/// [`carry_boards`] with a one-tick entry, or `None` when no pixel works.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct StagingBox {
    pub x: (f32, f32),
    pub z: (f32, f32),
    pub pixels: usize,
    pub best_gap: f32,
}

impl StagingBox {
    pub fn of(boards: &[CarryBoard]) -> Option<Self> {
        let first = boards.first()?;
        let mut b = Self { x: (first.board[0], first.board[0]), z: (first.board[1], first.board[1]), pixels: 0, best_gap: first.gap };
        for c in boards {
            b.x = (b.x.0.min(c.board[0]), b.x.1.max(c.board[0]));
            b.z = (b.z.0.min(c.board[1]), b.z.1.max(c.board[1]));
            b.best_gap = b.best_gap.max(c.gap);
            b.pixels += 1;
        }
        Some(b)
    }
    pub fn center(&self) -> [f32; 2] {
        [(self.x.0 + self.x.1) / 2.0, (self.z.0 + self.z.1) / 2.0]
    }
}

/// Fast one-tick Track-carry staging box around the raised west corner
/// (`z in -306..=-304`, `x` within `pivot_x - 280..=pivot_x - 180`, horizon 3),
/// or around the raised east corner when `step` points `-x` (return pass).
/// Returns `None` when the Track is below lava or no pixel yields a clean
/// one-tick carry. Safe to call per-step inside objective `eta`/`pad_overlay`.
pub fn staging_box_fast(n_board: [f32; 3], pivot: Point, track_board: Point, step: Point) -> Option<StagingBox> {
    // The carry runs toward the raised corner: `+x` (outbound) under the
    // west corner with a `+x` load, `-x` (return) under the east corner with
    // a `-x` load (`x` within `pivot_x + 140..=pivot_x + 300`).
    let side = if step[0] < 0.0 { -1.0 } else { 1.0 };
    if side * n_board[0] < 0.20 || n_board[2] < 0.34 || track_top_y(track_board[1]) <= LAVA_Y {
        return None;
    }
    let chain = CarryChain::new(n_board, pivot, 3);
    let (near, far) = if side > 0.0 { (pivot[0] as i32 - 280, pivot[0] as i32 - 180) } else { (pivot[0] as i32 + 140, pivot[0] as i32 + 300) };
    let lo = (s16(track_board[0] + TRACK_LOCAL_MIN) as i32).max(near);
    let hi = (s16(track_board[0] + TRACK_LOCAL_MAX) as i32).min(far);
    if lo > hi {
        return None;
    }
    let mut boards = Vec::new();
    for zi in -306..=-304 {
        for xi in lo..=hi {
            let p = [xi as f32 + 0.5 * (xi as f32).signum(), zi as f32 + 0.5 * (zi as f32).signum()];
            if let Carry::Clean { entry, gap, release } = carry_with(&chain, p, track_board, step, false, 1).outcome {
                boards.push(CarryBoard { board: p, entry, gap, release });
            }
        }
    }
    StagingBox::of(&boards)
}

/// Track centre on JP/US tick `f` near Pyramid 2 (v8/v9/v10 Track lap:
/// `(-1959.6484, -3269.7363)` on f3516, `(+8, +6)` per tick).
pub fn track_center_at(frame: u32) -> Point {
    let k = frame as f32 - 3516.0;
    [-1959.6484375 + 8.0 * k, -3269.736328125 + 6.0 * k, 0.0]
}

/// The first clean carry board (west to east, `z` rows ascending), if any.
pub fn first_carry_board(chain: &CarryChain, track_board: Point, step: Point, z_range: (i32, i32), max_entry: u32) -> Option<CarryBoard> {
    let lo = (s16(track_board[0] + TRACK_LOCAL_MIN) as i32).max(chain.pivot[0] as i32 - 340);
    let hi = (s16(track_board[0] + TRACK_LOCAL_MAX) as i32).min(chain.pivot[0] as i32 + 340);
    (lo..=hi).find_map(|xi| {
        (z_range.0..=z_range.1).find_map(|zi| {
            let p = [xi as f32 + 0.5 * (xi as f32).signum(), zi as f32 + 0.5 * (zi as f32).signum()];
            match carry_with(chain, p, track_board, step, false, max_entry).outcome {
                Carry::Clean { entry, gap, release } => Some(CarryBoard { board: p, entry, gap, release }),
                _ => None,
            }
        })
    })
}

/// One row of the Track-carry frontier: for boarding normals with this
/// `ny`/`nz`, the smallest `|nx|` (on the given side) with a clean one-tick
/// carry, and its first board.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CarryFrontier {
    pub normal: [f32; 3],
    pub board: CarryBoard,
}

/// Track-carry frontier in boarding-tick normals (`side = +1`: `+x` load,
/// west corner; `-1`: `-x` load, east corner): per `ny` and `nz` on the
/// grid, scan `|nx|` upward and keep the first normal with a clean board.
/// Measures the manifold; not for search loops.
pub fn carry_frontier(
    pivot: Point,
    track_board: Point,
    step: Point,
    side: f32,
    ny: &[f32],
    nx_abs: (f32, f32),
    nz_range: (f32, f32),
    grid: f32,
) -> Vec<CarryFrontier> {
    let n = |r: (f32, f32)| ((r.1 - r.0) / grid).round() as i32;
    let mut out = vec![];
    for &y in ny {
        for k in 0..=n(nz_range) {
            let nz = nz_range.0 + k as f32 * grid;
            let hit = (0..=n(nx_abs)).find_map(|i| {
                let normal = [side * (nx_abs.0 + i as f32 * grid), y, nz];
                let chain = CarryChain::new(normal, pivot, 12);
                first_carry_board(&chain, track_board, step, (-306, -294), 1).map(|board| CarryFrontier { normal, board })
            });
            out.extend(hit);
        }
    }
    out
}

// ---------------------------------------------------------------------------
// Full Track lap and the whole-lap squish frontier
// ---------------------------------------------------------------------------

/// `bitfs_seg7_trajectory_070159AC` (identical on JP and US): the Track's
/// closed path. **Every waypoint has `z = 0`**, so the Track top only ever
/// covers `z in -306..=307`: no Track surface exists at `z = -473`.
pub const BITFS_TRACK_PATH: [[f32; 3]; 40] = [
    [-5744.0, -3072.0, 0.0],
    [-5444.0, -3072.0, 0.0],
    [-5144.0, -3072.0, 0.0],
    [-4954.0, -3122.0, 0.0],
    [-4754.0, -3172.0, 0.0],
    [-4300.0, -3172.0, 0.0],
    [-3850.0, -3172.0, 0.0],
    [-3650.0, -3122.0, 0.0],
    [-3460.0, -3072.0, 0.0],
    [-3160.0, -3072.0, 0.0],
    [-3000.0, -3150.0, 0.0],
    [-2800.0, -3300.0, 0.0],
    [-2600.0, -3450.0, 0.0],
    [-2400.0, -3500.0, 0.0],
    [-2200.0, -3450.0, 0.0],
    [-2000.0, -3300.0, 0.0],
    [-1800.0, -3150.0, 0.0],
    [-1600.0, -3072.0, 0.0],
    [-1300.0, -3072.0, 0.0],
    [-1000.0, -3072.0, 0.0],
    [-608.0, -3072.0, 0.0],
    [-1000.0, -3072.0, 0.0],
    [-1300.0, -3072.0, 0.0],
    [-1600.0, -3072.0, 0.0],
    [-1800.0, -3150.0, 0.0],
    [-2000.0, -3300.0, 0.0],
    [-2200.0, -3450.0, 0.0],
    [-2400.0, -3500.0, 0.0],
    [-2600.0, -3450.0, 0.0],
    [-2800.0, -3300.0, 0.0],
    [-3000.0, -3150.0, 0.0],
    [-3160.0, -3072.0, 0.0],
    [-3460.0, -3072.0, 0.0],
    [-3650.0, -3122.0, 0.0],
    [-3850.0, -3172.0, 0.0],
    [-4300.0, -3172.0, 0.0],
    [-4754.0, -3172.0, 0.0],
    [-4954.0, -3122.0, 0.0],
    [-5144.0, -3072.0, 0.0],
    [-5444.0, -3072.0, 0.0],
];

/// The Track (`bhvPlatformOnTrack`, behParam `0x0733`: return to start, never
/// disappears) at its live f3516 pose of the v8/v9/v10 lap, between waypoints
/// 15 and 16.
pub fn bitfs_track_f3516() -> TrackPlatform {
    let mut waypoints: Vec<Waypoint> = BITFS_TRACK_PATH.iter().map(|&pos| Waypoint { flags: 0, pos }).collect();
    waypoints.push(Waypoint { flags: WAYPOINT_FLAGS_END, pos: [0.0; 3] });
    TrackPlatform {
        pos: track_center_at(3516),
        speed: 10.0,
        waypoints,
        prev: 15,
        prev_flags: 0,
        return_to_start: true,
        ski_lift: false,
    }
}

/// The Track at `pos` travelling toward `dir_x` (`>= 0`: the outbound legs
/// 0..20, `< 0`: the return legs 20..40): the path position is ambiguous
/// without the direction because both halves share the same line.
pub fn bitfs_track_from(pos: Point, dir_x: f32) -> Option<TrackPlatform> {
    let legs = if dir_x >= 0.0 { 0..20 } else { 20..40 };
    let prev = legs.into_iter().find(|&i| {
        let (a, b) = (BITFS_TRACK_PATH[i][0], BITFS_TRACK_PATH[(i + 1) % 40][0]);
        if dir_x >= 0.0 { a <= pos[0] && pos[0] < b } else { b < pos[0] && pos[0] <= a }
    })?;
    let mut t = bitfs_track_f3516();
    t.pos = pos;
    t.prev = prev;
    Some(t)
}

/// Ticks until the Track, now at `pos` travelling toward `dir_x`, has its
/// centre at or west of `target_x` while on the return (`-x`) half of the
/// lap (`None`: not within `horizon`, or it already passed this lap).
pub fn frames_until_return_x(pos: Point, dir_x: f32, target_x: f32, horizon: u32) -> Option<u32> {
    if dir_x < 0.0 && pos[0] < target_x - 10.0 {
        return None;
    }
    let mut t = bitfs_track_from(pos, dir_x)?;
    for k in 0..=horizon {
        if t.prev >= 20 && t.pos[0] <= target_x {
            return Some(k);
        }
        if t.step() != TrackStep::Moved {
            return None;
        }
    }
    None
}

/// One Track tick near Pyramid 2: the frame, the Track centre on it and the
/// displacement it applies to a rider on the **next** tick.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct TrackTick {
    pub frame: u32,
    pub center: Point,
    pub step: Point,
}

impl TrackTick {
    pub fn top(&self) -> f32 {
        track_top_y(self.center[1])
    }
    /// Moving `-x` (the return leg, descending past Pyramid 2).
    pub fn returning(&self) -> bool {
        self.step[0] < 0.0
    }
}

/// Exact Track poses for frames `3516..3516 + frames` (the
/// `platform_on_track_update_pos_or_spawn_ball` recurrence from the live
/// f3516 pose).
pub fn track_lap(frames: u32) -> Vec<TrackTick> {
    let mut t = bitfs_track_f3516();
    let mut out = Vec::with_capacity(frames as usize);
    for k in 0..frames {
        let center = t.pos;
        if t.step() != TrackStep::Moved {
            break;
        }
        out.push(TrackTick { frame: 3516 + k, center, step: [t.pos[0] - center[0], t.pos[1] - center[1], t.pos[2] - center[2]] });
    }
    out
}

/// The ticks of [`track_lap`] on which a Track-top squish under Pyramid 2 is
/// geometrically possible at all: the top is above the lava sheet and below
/// the highest point any top-face corner can reach, and the footprint
/// overlaps the pyramid's reach in `x`.
pub fn track_pyramid2_window(lap: &[TrackTick]) -> Vec<TrackTick> {
    lap.iter()
        .copied()
        .filter(|t| {
            let top = t.top();
            top > LAVA_Y
                && top < PYRAMID2_PIVOT[1] + 440.0
                && t.center[0] + TRACK_LOCAL_MAX >= PYRAMID2_PIVOT[0] - 480.0
                && t.center[0] + TRACK_LOCAL_MIN <= PYRAMID2_PIVOT[0] + 480.0
        })
        .collect()
}

/// Whole-lap Track-carry frontier for one Track tick: over a raw-normal grid
/// (`nx` in `-0.60..=0.60`, `nz` in `0.30..=0.60`, the given `ny`), every boarding normal with
/// a clean carry entered within `max_entry` ticks anywhere on the Track
/// footprint under the pyramid (`z` rows `-306..=z_hi`). Returns
/// `(normal, first board)`. Measures the manifold; not for search loops.
pub fn lap_carry_frontier(tick: TrackTick, ny: &[f32], grid: f32, z_hi: i32, max_entry: u32) -> Vec<([f32; 3], CarryBoard)> {
    let mut out = vec![];
    let (nx_n, nz_n) = ((1.2 / grid).round() as i32, (0.3 / grid).round() as i32);
    for &y in ny {
        for i in 0..=nx_n {
            for k in 0..=nz_n {
                // `nz < 0.30` leaves the `+z` edge short of the Track lip (`z = -306`).
                let normal = [-0.6 + i as f32 * grid, y, 0.3 + k as f32 * grid];
                let chain = CarryChain::new(normal, PYRAMID2_PIVOT, max_entry + 6);
                if let Some(b) = first_carry_board(&chain, tick.center, tick.step, (-306, z_hi), max_entry) {
                    out.push((normal, b));
                }
            }
        }
    }
    out
}

/// What can squish Mario at one `(x, z)` pixel for one pyramid normal.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum PixelSquish {
    /// No floor/ceiling pair within the squish range.
    None,
    /// Pyramid underside over the burning sheet: `ACT_SQUISHED` there always
    /// ends in a lava boost (`gap`, ceiling unit normal).
    Lava { gap: f32, ceil_normal: [f32; 3] },
    /// The pyramid's own top face under one of its own ceilings (never
    /// observed: the collision stays convex).
    PyramidSelf { gap: f32 },
}

/// Static and pyramid-only squish census of one pixel (no Track): the only
/// floors below `y = 0` in this part of BitFS are the burning sheet and the
/// pyramid's top face (`areas/1/collision.inc.c`).
pub fn pixel_squish(c: &Ceilings, x: f32, z: f32) -> PixelSquish {
    // Mario on the pyramid top: only a pyramid ceiling above it could squish.
    if let Some(h) = c.floor(x, 20000.0, z)
        && let Some(g) = c.ceil(x, h + 80.0, z).map(|ce| ce - h).filter(|g| (0.0..=SQUISH_MAX_GAP).contains(g))
    {
        return PixelSquish::PyramidSelf { gap: g };
    }
    // Mario on the burning sheet: `find_floor` keeps it unless a top face
    // sits within 78 above it (then he stands on the pyramid instead).
    if c.floor(x, LAVA_Y, z).is_some_and(|h| h > LAVA_Y) {
        return PixelSquish::None;
    }
    match c.ceil_surf(x, LAVA_Y + 80.0, z) {
        Some((ce, n)) if (0.0..=SQUISH_MAX_GAP).contains(&(ce - LAVA_Y)) => PixelSquish::Lava { gap: ce - LAVA_Y, ceil_normal: n },
        _ => PixelSquish::None,
    }
}

/// Off-rider (airborne or lava-boosting) crossing: both tilt components
/// relax by `0.01` per tick, so a crossing of `frames` ticks from the rest
/// normal `n_depart` boards with `relax^frames(n_depart)`. Returns the
/// largest `frames` that still leaves a clean one-tick carry at `tick`.
pub fn airborne_cross_frames(n_depart: [f32; 3], tick: TrackTick) -> Option<u32> {
    let mut n = n_depart;
    let mut best = None;
    for k in 0..=40 {
        if staging_box_fast(n, PYRAMID2_PIVOT, tick.center, tick.step).is_some() {
            best = Some(k);
        }
        n = relax(n);
    }
    best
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
    const T: [(f32, f32); 17] = [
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
        (0.42, 0.350),
        (0.45, 0.308),
        (0.48, 0.260),
        (0.50, 0.218),
        (0.52, 0.166),
        (0.535, 0.105),
        (0.545, 0.000),
    ];
    let x = nx_abs.clamp(0.0, 0.545);
    T.windows(2)
        .find(|w| x <= w[1].0)
        .map(|w| w[0].1 + (w[1].1 - w[0].1) * (x - w[0].0) / (w[1].0 - w[0].0))
        .unwrap_or(0.0)
}

/// Smallest tilt correction `(d_nx, d_nz)` (`d_nx` measured toward the load
/// side of the pass, max-norm, 0.01 grid, `d_nx` in
/// `0..=0.30`, `d_nz` in `-0.20..=0.10`) that turns the boarding normal
/// `n_board` into one with a clean one-tick Track carry on this Track pose:
/// the exact distance of a live boarding from `Carry::Clean`, in tilt units
/// (`0.01` = one rider frame). `Some([0, 0])` when a staging box is already
/// open; `None` when nothing in the scanned range works (Track below lava).
pub fn carry_shortfall(n_board: [f32; 3], pivot: Point, track_board: Point, step: Point) -> Option<[f32; 2]> {
    let side = if step[0] < 0.0 { -1.0 } else { 1.0 };
    let open = |dx: i32, dz: i32| {
        let n = [n_board[0] + side * dx as f32 * 0.01, n_board[1], n_board[2] + dz as f32 * 0.01];
        staging_box_fast(n, pivot, track_board, step).is_some()
    };
    (0..=30).find_map(|r: i32| {
        // Ring of max-norm radius r, smallest |d_nz| first.
        let mut ring: Vec<(i32, i32)> = (0..=r.min(30))
            .flat_map(|dx| (-r.min(20)..=r.min(10)).map(move |dz| (dx, dz)))
            .filter(|&(dx, dz): &(i32, i32)| dx.max(dz.abs()) == r)
            .collect();
        ring.sort_by_key(|&(dx, dz)| (dz.abs(), dx));
        ring.into_iter().find(|&(dx, dz)| open(dx, dz)).map(|(dx, dz)| [dx as f32 * 0.01, dz as f32 * 0.01])
    })
}

/// World offset from the pivot of the rest point of a unit rider normal
/// (`tilt_goal(offset) == n`): `(nx, nz) * 500 / ny`.
pub fn rest_offset(n: [f32; 3]) -> [f32; 2] {
    [n[0] * TILT_LEVER / n[1], n[2] * TILT_LEVER / n[1]]
}

/// The rest normal on the lava frontier with this `+x` load (unit length).
pub fn frontier_normal(nx: f32) -> [f32; 3] {
    let nz = lava_frontier_nz(nx);
    [nx, (1.0 - nx * nx - nz * nz).max(0.0).sqrt(), nz]
}

/// Raw normal Mario's first Track tick reads after a **ground** crossing of
/// `frames` rider ticks along the straight line `from -> to` (world offsets
/// from the pivot, constant speed), starting from `n_depart`: the exact
/// `bhv_tilting_inverted_pyramid_loop` recurrence, each component moving
/// `0.01` toward `(dx, 500, dz) / |.|`. The last rider tick is the boarding
/// tick (the pyramid updates before Mario, from his previous platform), so
/// the result is the `n_board` that `carry_forecast` expects.
pub fn cross_normal(n_depart: [f32; 3], from: [f32; 2], to: [f32; 2], frames: u32) -> [f32; 3] {
    let mut n = n_depart;
    for k in 1..=frames {
        let t = k as f32 / frames as f32;
        let goal = tilt_goal(Some([from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t]));
        for i in 0..3 {
            n[i] = approach_by_increment(goal[i], n[i], TILT_RATE);
        }
    }
    n
}

/// **Crossing budget** for one frontier load: how many rider frames a
/// straight ground crossing from the rest point to the f3515 staging point
/// may take and still board with a clean one-tick Track carry.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CrossBudget {
    /// Rest normal at departure and its rest point (world offset from the pivot).
    pub depart: [f32; 3],
    pub start: [f32; 2],
    /// Straight-line distance to the staging point.
    pub dist: f32,
    /// Smallest and largest crossing frame count with `Carry::Clean` at f3515.
    pub frames: Option<(u32, u32)>,
}

impl CrossBudget {
    /// Mean horizontal world speed the slowest clean crossing needs.
    pub fn min_speed(&self) -> Option<f32> {
        self.frames.map(|(_, hi)| self.dist / hi as f32)
    }
}

/// [`CrossBudget`] from an arbitrary departure normal/position to the
/// staging point of boarding tick `board_frame` (f3515 is the first tick the
/// Track top is above the lava).
pub fn cross_budget_from(n_depart: [f32; 3], start: [f32; 2], board_frame: u32) -> CrossBudget {
    let track = track_center_at(board_frame);
    let t = LipTarget::new(1.0);
    let [sx, sz] = t.carry_staging_point(PYRAMID2_PIVOT, Some(track[0]));
    let to = [sx - PYRAMID2_PIVOT[0], sz - PYRAMID2_PIVOT[2]];
    let clean = |k: u32| {
        staging_box_fast(cross_normal(n_depart, start, to, k), PYRAMID2_PIVOT, track, TRACK_STEP_NEAR_PYRAMID2).is_some()
    };
    let ok: Vec<u32> = (1..=45).filter(|&k| clean(k)).collect();
    CrossBudget {
        depart: n_depart,
        start,
        dist: (to[0] - start[0]).hypot(to[1] - start[1]),
        frames: ok.first().zip(ok.last()).map(|(&a, &b)| (a, b)),
    }
}

/// [`CrossBudget`] for any Track tick of either pass: a straight ground
/// crossing from the rest load `side * nx` on the lava frontier (side from
/// the Track direction) to that tick's staging point.
pub fn cross_budget_tick(nx: f32, tick: TrackTick) -> CrossBudget {
    let pass = if tick.returning() { TrackPass::Return } else { TrackPass::Outbound };
    let side = pass.side();
    let f = frontier_normal(nx);
    let n_depart = [side * f[0], f[1], f[2]];
    let start = rest_offset(n_depart);
    let t = LipTarget { pass, ..LipTarget::new(side) };
    let [sx, sz] = t.carry_staging_point(PYRAMID2_PIVOT, Some(tick.center[0]));
    let to = [sx - PYRAMID2_PIVOT[0], sz - PYRAMID2_PIVOT[2]];
    let clean = |k: u32| staging_box_fast(cross_normal(n_depart, start, to, k), PYRAMID2_PIVOT, tick.center, tick.step).is_some();
    let ok: Vec<u32> = (1..=45).filter(|&k| clean(k)).collect();
    CrossBudget {
        depart: n_depart,
        start,
        dist: (to[0] - start[0]).hypot(to[1] - start[1]),
        frames: ok.first().zip(ok.last()).map(|(&a, &b)| (a, b)),
    }
}

/// [`cross_budget_from`] for the lava-frontier rest load `nx` at f3515.
pub fn cross_budget(nx: f32) -> CrossBudget {
    let n = frontier_normal(nx);
    cross_budget_from(n, rest_offset(n), 3515)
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

/// Classify the actual support and overhead surfaces, including a moving
/// support under a static lip. None means there is no floor at the probe.
pub fn lip_contact_live(mem: &[u8], [x, y, z]: Point) -> Option<Lip> {
    use obrrt_core::geo::{find_ceil_live, find_floor_live};
    let bottom = find_floor_live(mem, x, y, z)?.hit.y;
    let top = find_ceil_live(mem, x, bottom + 80., z);
    Some(classify(top.map(|c| c.hit.y), bottom))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pu_lift_uses_normalized_rows_and_requires_consecutive_contact() {
        use crate::inverse::dyngeo::{TiltingPyramid, align_terrain_normal};
        let normal = [0.7, 0.1, 0.7];
        let mut p = TiltingPyramid { normal, mario_on: false };
        let pivot = PYRAMID2_PIVOT;
        let pos = [pivot[0], pivot[1] + 307., pivot[2] + 65536.];
        assert_eq!(pyramid_carry(&mut p, pivot, pos, true), [0.; 3]);
        assert!(p.mario_on);
        p.normal = normal;
        let dy = pyramid_carry(&mut p, pivot, pos, true)[1];
        let before = align_terrain_normal(normal);
        let after = align_terrain_normal(p.normal);
        let forward = (after[2][1] - before[2][1]) * 65536.;
        eprintln!("forward {} -> {}, z term {forward}, total {dy}", before[2][1], after[2][1]);
        assert!((forward - 466.67432).abs() < 0.001);
        assert!((dy - 463.6128).abs() < 0.001);
        assert_eq!(pyramid_carry(&mut p, pivot, pos, false), [0.; 3]);
        assert!(!p.mario_on);
    }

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
        assert!(h >= 154.0 && n[0] >= 0.47 && n[2] >= 0.22 && n[0] + n[2] >= 0.70, "{n:?} h={h}");
        // Earliest clean entry (census f3516, ny 0.85): (0.31, 0.44) sits on
        // the frontier, so any traverse decay (0.01/tick) pushes it out.
        assert!(0.44 > lava_frontier_nz(0.31 + 0.05));
    }

    /// Census minimum at the f3516 boarding phase (ny 0.80): boarding the
    /// Track at (-2186.5, -306.5) just west of the raised corner, the Track
    /// carries Mario 8 units under it on the next tick (gap ~80.0) and the
    /// corner retreats one tick later. The carried tick agrees with the
    /// validated two-tick lip forecast, and tick 0 is outside the overhang.
    #[test]
    fn carry_one_tick_entry_matches_the_lip_forecast() {
        let n = [0.32f32, 0.80, 0.42];
        let (board, track) = ([-2186.5f32, -306.5], track_center_at(3516));
        let f = carry_forecast(n, PYRAMID2_PIVOT, board, track, TRACK_STEP_NEAR_PYRAMID2, 12);
        assert!(
            matches!(f.outcome, Carry::Clean { entry: 1, gap, release: 2 } if (gap - 80.0).abs() < 1e-3),
            "{f:?}"
        );
        assert!(matches!(f.ticks[0].lip, Lip::NoCeiling | Lip::Clear(_)) && f.ticks[0].supported);
        assert_eq!(f.ticks[0].top, -3064.0);
        let lip2 = lip_forecast(n, PYRAMID2_PIVOT, board[0] + 8.0, board[1], track_center_at(3517), TRACK_STEP_NEAR_PYRAMID2);
        assert_eq!((f.ticks[1].pos, f.ticks[1].lip, f.ticks[2].lip), ([board[0] + 8.0, board[1]], lip2.entry, lip2.next));
        assert!(lip2.clean_cancel());
        // Fast staging box agrees with full carry_boards scan.
        let fast = staging_box_fast(n, PYRAMID2_PIVOT, track, TRACK_STEP_NEAR_PYRAMID2).expect("fast staging box");
        assert_eq!((fast.x, fast.z, fast.pixels), ((-2186.5, -2181.5), (-306.5, -306.5), 6));
        // One hundredth less X load: the corner no longer clears 78 + carry.
        let weak = carry_forecast([0.31, 0.80, 0.42], PYRAMID2_PIVOT, board, track, TRACK_STEP_NEAR_PYRAMID2, 12);
        assert!(!weak.outcome.clean(), "{weak:?}");
    }

    /// Pixel truncation, the staging box, the board validity rules and the
    /// east corner (a `-x` load) never working: the Track moves `+x`, away
    /// from the raised east corner.
    #[test]
    fn carry_boards_staging_box_and_sides() {
        let track = track_center_at(3516);
        let chain = CarryChain::new([0.32, 0.80, 0.42], PYRAMID2_PIVOT, 12);
        let boards = carry_boards(&chain, track, TRACK_STEP_NEAR_PYRAMID2, (-306, -294), 1);
        let sb = StagingBox::of(&boards).expect("census staging box");
        assert_eq!((sb.x, sb.z, sb.pixels), ((-2186.5, -2181.5), (-306.5, -306.5), 6), "{boards:?}");
        assert_eq!(first_carry_board(&chain, track, TRACK_STEP_NEAR_PYRAMID2, (-306, -294), 1).map(|b| b.board), Some([-2186.5, -306.5]));
        for b in &boards {
            assert_eq!((b.entry, b.release, s16(b.board[1])), (1, 2, -306.0));
        }
        // Off the Track footprint (north of the lip) is the lava sheet.
        let f = carry_forecast([0.32, 0.80, 0.42], PYRAMID2_PIVOT, [-2186.5, -307.5], track, TRACK_STEP_NEAR_PYRAMID2, 12);
        assert_eq!(f.outcome, Carry::BadBoard);
        // f3514: the Track top (-3076) is under the lava sheet.
        let f = carry_forecast([0.32, 0.80, 0.42], PYRAMID2_PIVOT, [-2194.5, -306.5], track_center_at(3514), TRACK_STEP_NEAR_PYRAMID2, 12);
        assert_eq!(f.outcome, Carry::BadBoard);
        assert_eq!(track_center_at(3518), [-1943.6484375, -3257.736328125, 0.0]);
        for n in [[-0.45f32, 0.80, 0.45], [-0.55, 0.75, 0.50], [-0.40, 0.85, 0.55]] {
            let c = CarryChain::new(n, PYRAMID2_PIVOT, 12);
            assert_eq!(first_carry_board(&c, track, TRACK_STEP_NEAR_PYRAMID2, (-306, -294), 1), None, "{n:?}");
        }
    }

    /// Track-carry census (`--ignored --nocapture`): per boarding tick and
    /// side, the smallest boarding normal (raw, by `|nx| + nz`) with a clean
    /// one-tick carry, per `ny`, with its board and staging box.
    #[test]
    #[ignore]
    fn print_carry_census() {
        let ny = [0.72f32, 0.76, 0.80, 0.84, 0.88];
        let frames: Vec<u32> = std::env::var("CARRY_FRAMES")
            .ok()
            .map(|v| v.split(',').filter_map(|x| x.parse().ok()).collect())
            .unwrap_or_else(|| (3515..=3522).collect());
        for f in frames {
            let c = track_center_at(f);
            let sides: Vec<f32> = if std::env::var_os("CARRY_WEST_ONLY").is_some() { vec![1.0] } else { vec![1.0, -1.0] };
            for side in sides {
                let w = carry_frontier(PYRAMID2_PIVOT, c, TRACK_STEP_NEAR_PYRAMID2, side, &ny, (0.10, 0.60), (0.30, 0.60), 0.01);
                println!("board f{f} top={} side {side:+}: {} frontier rows", track_top_y(c[1]), w.len());
                for y in ny {
                    if let Some(r) = w
                        .iter()
                        .filter(|r| r.normal[1] == y)
                        .min_by(|a, b| (a.normal[0].abs() + a.normal[2]).total_cmp(&(b.normal[0].abs() + b.normal[2])))
                    {
                        let n = r.normal;
                        let chain = CarryChain::new(n, PYRAMID2_PIVOT, 12);
                        let sb = StagingBox::of(&carry_boards(&chain, c, TRACK_STEP_NEAR_PYRAMID2, (-306, -294), 1)).unwrap();
                        let norm = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]).sqrt();
                        println!(
                            "   ny={y:.2} min n=({:.2},{:.2},{:.2}) unit=({:.3},{:.3}) board=({:.1},{:.1}) gap={:.2} rel=t{} box x[{:.1},{:.1}] z[{:.1},{:.1}] px={}",
                            n[0], n[1], n[2], n[0] / norm, n[2] / norm, r.board.board[0], r.board.board[1], r.board.gap, r.board.release,
                            sb.x.0, sb.x.1, sb.z.0, sb.z.1, sb.pixels
                        );
                    }
                }
                // Frontier line at ny 0.80: smallest nx per nz.
                let line: Vec<String> = w
                    .iter()
                    .filter(|r| r.normal[1] == 0.80)
                    .map(|r| format!("{:.2}:{:.2}", r.normal[2], r.normal[0]))
                    .collect();
                println!("   ny=0.80 nz:nx {}", line.join(" "));
            }
        }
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
    /// **Full Track lap.** The path is a closed line at `z = 0` (JP and US
    /// share `bitfs_seg7_trajectory_070159AC`), one lap is about 1081 ticks,
    /// and the Track top is above the lava next to Pyramid 2 twice per lap:
    /// outbound from f3515 (rising `(+8, +6)`) and on the return through
    /// f3798 (descending `(-8, -6)`). The sub-tick phase drifts between laps
    /// (the slope legs are not multiples of 10 units long).
    #[test]
    fn track_lap_is_a_z0_line_with_two_passes_per_lap() {
        assert!(BITFS_TRACK_PATH.iter().all(|w| w[2] == 0.0));
        let lap = track_lap(1300);
        assert_eq!(lap.len(), 1300);
        assert!(lap.iter().all(|t| t.center[2] == 0.0 && t.step[2] == 0.0));
        // The outbound leg agrees with the validated near-pyramid formula.
        for t in &lap[..8] {
            let c = track_center_at(t.frame);
            assert!((t.center[0] - c[0]).abs() < 1e-3 && (t.center[1] - c[1]).abs() < 1e-3, "{t:?}");
            assert_eq!(t.step, TRACK_STEP_NEAR_PYRAMID2);
        }
        // Turn at x = -608, then the return pass.
        let turn = lap.iter().find(|t| t.returning()).unwrap();
        assert!((3655..=3658).contains(&turn.frame) && turn.center[0] > -620.0, "{turn:?}");
        // (x > -2300: the Track also surfaces beside the west pyramid, f3898+.)
        let low = |t: &&TrackTick| t.top() > LAVA_Y && t.top() <= -2990.0 && t.center[0] > -2300.0;
        let ret: Vec<u32> = lap.iter().filter(low).filter(|t| t.returning()).map(|t| t.frame).collect();
        assert_eq!((ret.first(), ret.last()), (Some(&3785), Some(&3798)), "{ret:?}");
        assert!(lap.iter().filter(low).filter(|t| t.returning()).all(|t| t.step == [-8.0, -6.0, 0.0]));
        // Next lap's outbound pass: 1081 ticks later, phase shifted by ~2 units.
        let next = lap.iter().filter(low).find(|t| t.frame > 4000 && !t.returning()).unwrap();
        assert_eq!((next.frame, next.top()), (4597, -3066.0), "{next:?}");
        // Direction-aware reconstruction from a pose.
        let t96 = lap.iter().find(|t| t.frame == 3796).unwrap();
        let mut m = bitfs_track_from(t96.center, -1.0).unwrap();
        m.step();
        assert!((m.pos[0] - (t96.center[0] - 8.0)).abs() < 1e-3 && (m.pos[1] - (t96.center[1] - 6.0)).abs() < 1e-3);
        let f = lap.iter().find(|t| t.frame == 3600).unwrap();
        assert_eq!(frames_until_return_x(f.center, 1.0, t96.center[0], 400), Some(196));
        assert_eq!(frames_until_return_x(t96.center, -1.0, t96.center[0] + 40.0, 400), None);
        assert_eq!(TrackPass::next(f.center, 1.0), TrackPass::Return);
        assert_eq!(TrackPass::next(track_center_at(3515), 1.0), TrackPass::Outbound);
        assert_eq!(TrackPass::next(t96.center, -1.0), TrackPass::Return);
    }

    /// **Return-pass window.** On the descending return pass the mirrored
    /// load works: a `-x` load with the east corner raised, boarding just
    /// east of it, the Track's `(-8, -6)` carry entering a 77.8-unit squish
    /// and releasing one tick later with the Track still above the lava.
    /// `+x` loads never work on the return pass, `-x` loads never on the
    /// outbound one, and the last two return ticks leave no room to release
    /// before the Track is under the lava.
    #[test]
    fn return_pass_has_a_mirrored_clean_carry() {
        let lap = track_lap(300);
        let at = |f: u32| *lap.iter().find(|t| t.frame == f).unwrap();
        let t = at(3796);
        assert_eq!((t.top(), t.step), (-3057.0, [-8.0, -6.0, 0.0]));
        let n = [-0.30f32, 0.74, 0.40];
        let f = carry_forecast(n, PYRAMID2_PIVOT, [-1711.5, -305.5], t.center, t.step, 12);
        assert!(matches!(f.outcome, Carry::Clean { entry: 1, gap, release: 2 } if (gap - 77.76).abs() < 0.01), "{f:?}");
        assert!(f.ticks[2].supported && f.ticks[2].top == -3069.0);
        let sb = staging_box_fast(n, PYRAMID2_PIVOT, t.center, t.step).expect("return staging box");
        assert!(sb.x.0 >= PYRAMID2_PIVOT[0] + 200.0 && sb.x.1 <= PYRAMID2_PIVOT[0] + 260.0 && sb.z == (-306.5, -304.5) || sb.z.0 >= -306.5, "{sb:?}");
        assert_eq!(carry_shortfall(n, PYRAMID2_PIVOT, t.center, t.step), Some([0.0, 0.0]));
        // Wrong-sided loads.
        assert!(staging_box_fast([0.30, 0.74, 0.40], PYRAMID2_PIVOT, t.center, t.step).is_none());
        let out = track_center_at(3516);
        assert!(staging_box_fast(n, PYRAMID2_PIVOT, out, TRACK_STEP_NEAR_PYRAMID2).is_none());
        assert!(staging_box_fast([0.32, 0.80, 0.42], PYRAMID2_PIVOT, out, TRACK_STEP_NEAR_PYRAMID2).is_some());
        // f3797/f3798: the release tick would be under the lava.
        for late in [3797, 3798] {
            let t = at(late);
            let hit = (30..=60).any(|i| (34..=50).any(|k| staging_box_fast([-(i as f32) * 0.01, 0.78, k as f32 * 0.01], PYRAMID2_PIVOT, t.center, t.step).is_some()));
            assert!(!hit, "f{late}");
        }
        // The return target and its staging point sit on the east corner.
        let lt = LipTarget::returning();
        assert_eq!((lt.side, lt.pass, lt.load_local()), (-1.0, TrackPass::Return, [-175.0, 70.0]));
        let [sx, sz] = lt.carry_staging_point(PYRAMID2_PIVOT, Some(t.center[0]));
        assert!((sx - (-1709.0)).abs() < 6.0 && sz == -306.5, "{sx}");
        assert_eq!(lt.track_window(), (-1950.0, -1869.0));
    }

    /// **`z = -473`.** With no Track there (`z < -306`), the only floors
    /// under Pyramid 2 are its own top face and the burning sheet. Over a
    /// grid of normals up to `|nx|, |nz| <= 0.6` no pixel of the
    /// `|z + 473| <= 12` strip ever has the top face under a pyramid ceiling
    /// (the collision stays convex), so every squish there is on the lava.
    /// With `nx > 0.4` those lava squishes exist and the ceiling over them
    /// is steep (`normal.y > -0.5`): `act_squished` pushes Mario 10 u/f
    /// along it (always with a westward component here), onto open lava.
    #[test]
    fn z473_strip_only_squishes_on_the_burning_sheet() {
        let (mut lava, mut steep_west) = (0u32, 0u32);
        for ny in [0.74f32, 0.84] {
            for i in (-30..=30).step_by(3) {
                for k in (-30..=30).step_by(3) {
                    let n = [i as f32 * 0.02, ny, k as f32 * 0.02];
                    let c = Ceilings::new(n, PYRAMID2_PIVOT);
                    for zi in [-485, -473, -461] {
                        for xi in (-2450..=-1440).step_by(7) {
                            match pixel_squish(&c, xi as f32 - 0.5, zi as f32 - 0.5) {
                                PixelSquish::PyramidSelf { gap } => panic!("self squish {n:?} ({xi},{zi}) gap {gap}"),
                                PixelSquish::Lava { ceil_normal, .. } => {
                                    lava += 1;
                                    if n[0] > 0.4 && ceil_normal[1] > -0.5 {
                                        steep_west += 1;
                                        assert!(ceil_normal[0] < 0.0, "{n:?} {ceil_normal:?}");
                                    }
                                }
                                PixelSquish::None => {}
                            }
                        }
                    }
                }
            }
        }
        assert!(lava > 1000 && steep_west > 50, "{lava} {steep_west}");
    }

    /// **Neither pass nor a lava boost breaks the wall.** On every Track
    /// tick of both passes, the best lava-frontier load needs a mean ground
    /// speed of at least 29 u/f for a 19..21-tick straight crossing (return
    /// pass: 30.1 u/f at f3795/f3796; outbound f3516: 30.6, f3515: 29.4).
    /// An off-rider crossing (a lava-boost flight relaxes **both**
    /// components by 0.01 per tick) has no budget at all: one airborne tick
    /// after leaving any frontier load already closes every staging box.
    #[test]
    fn both_passes_keep_the_crossing_wall_and_lava_boost_has_no_budget() {
        let lap = track_lap(300);
        let mut best_ret = f32::INFINITY;
        for f in [3516u32, 3517, 3794, 3795, 3796] {
            let t = *lap.iter().find(|t| t.frame == f).unwrap();
            let mut air = None;
            for i in 0..=25 {
                let nx = 0.30 + i as f32 * 0.01;
                let b = cross_budget_tick(nx, t);
                if let Some((lo, hi)) = b.frames {
                    assert!(hi - lo <= 2 && b.min_speed().unwrap() > 29.0, "f{f} {b:?}");
                    assert!(b.dist > 30.0 + 32.0 * (hi as f32 - 3.0).max(0.0), "f{f} {b:?}");
                    if t.returning() {
                        best_ret = best_ret.min(b.min_speed().unwrap());
                    }
                }
                let fr = frontier_normal(nx);
                let side = if t.returning() { -1.0 } else { 1.0 };
                air = air.max(airborne_cross_frames([side * fr[0], fr[1], fr[2]], t));
            }
            assert!(air.is_none_or(|k| k == 0), "f{f}: airborne budget {air:?}");
        }
        assert!((29.5..31.0).contains(&best_ret), "{best_ret}");
        // Later return ticks before f3794 have no frontier budget at all.
        for f in 3786..=3793 {
            let t = *lap.iter().find(|t| t.frame == f).unwrap();
            assert!((0..=25).all(|i| cross_budget_tick(0.30 + i as f32 * 0.01, t).frames.is_none()), "f{f}");
        }
    }

    /// Whole-lap census (`--ignored --nocapture`): Track path, both passes
    /// under Pyramid 2, carry frontier per tick, `z = -473` pixel census.
    #[test]
    #[ignore]
    fn print_lap_census() {
        let lap = track_lap(2400);
        println!("lap ticks simulated: {}", lap.len());
        let zs: Vec<f32> = lap.iter().map(|t| t.center[2]).collect();
        println!("track z range: {:?}..{:?}", zs.iter().cloned().fold(f32::INFINITY, f32::min), zs.iter().cloned().fold(f32::NEG_INFINITY, f32::max));
        let win = track_pyramid2_window(&lap);
        let mut last = 0;
        for t in &win {
            if t.frame != last + 1 {
                println!("--- window starts f{}", t.frame);
            }
            last = t.frame;
            if std::env::var_os("LAP_FRONTIER").is_none() {
                println!("f{} c=({:.2},{:.2}) step=({:.2},{:.2}) top={}", t.frame, t.center[0], t.center[1], t.step[0], t.step[1], t.top());
                continue;
            }
            let max_entry: u32 = std::env::var("LAP_ENTRY").ok().and_then(|v| v.parse().ok()).unwrap_or(1);
            if t.top() > -2990.0 {
                continue;
            }
            let w = lap_carry_frontier(*t, &[0.74, 0.80, 0.86], 0.02, -300, max_entry);
            let stat = |f: &dyn Fn(&([f32; 3], CarryBoard)) -> bool| {
                let v: Vec<_> = w.iter().filter(|r| f(r)).collect();
                let m = v.iter().min_by(|a, b| (a.0[0].abs() + a.0[2].abs()).total_cmp(&(b.0[0].abs() + b.0[2].abs())));
                format!("{} {:?}", v.len(), m.map(|r| (r.0, r.1.board, r.1.entry, r.1.gap, r.1.release)))
            };
            println!(
                "f{} c=({:.1},{:.1}) step=({:.1},{:.1}) top={} clean: +x[{}] -x[{}]",
                t.frame, t.center[0], t.center[1], t.step[0], t.step[1], t.top(),
                stat(&|r| r.0[0] > 0.0), stat(&|r| r.0[0] < 0.0)
            );
        }
    }

    /// Crossing budget on every tick of both passes (`--ignored --nocapture`).
    #[test]
    #[ignore]
    fn print_lap_cross_budget() {
        let lap = track_lap(1300);
        for t in track_pyramid2_window(&lap).into_iter().filter(|t| t.top() <= -2990.0) {
            let best = (0..=50)
                .map(|i| cross_budget_tick(0.30 + i as f32 * 0.005, t))
                .filter(|b| b.frames.is_some())
                .min_by(|a, b| a.min_speed().unwrap().total_cmp(&b.min_speed().unwrap()));
            let air = (0..=50)
                .filter_map(|i| {
                    let f = frontier_normal(0.30 + i as f32 * 0.005);
                    let s = if t.returning() { -1.0 } else { 1.0 };
                    airborne_cross_frames([s * f[0], f[1], f[2]], t)
                })
                .max();
            println!(
                "f{} step_x={:+.0} top={} best ground budget: {:?} airborne max frames: {air:?}",
                t.frame, t.step[0], t.top(),
                best.map(|b| (b.depart, b.dist, b.frames, b.min_speed()))
            );
        }
    }

    /// `z = -473` pixel census (`--ignored --nocapture`).
    #[test]
    #[ignore]
    fn print_z473_census() {
        for ny in [0.72f32, 0.78, 0.84, 0.90] {
            let (mut lava, mut own, mut steep, mut total) = (0u32, 0u32, 0u32, 0u32);
            let mut ex: Option<([f32; 3], [f32; 2], f32, [f32; 3])> = None;
            for i in -30..=30 {
                for k in -30..=30 {
                    let n = [i as f32 * 0.02, ny, k as f32 * 0.02];
                    let c = Ceilings::new(n, PYRAMID2_PIVOT);
                    for zi in [-485, -479, -473, -467, -461] {
                        for xi in (-2450..=-1440).step_by(3) {
                            total += 1;
                            match pixel_squish(&c, xi as f32 - 0.5, zi as f32 - 0.5) {
                                PixelSquish::Lava { gap, ceil_normal } => {
                                    lava += 1;
                                    if ceil_normal[1] > -0.5 {
                                        steep += 1;
                                        if n[0] > 0.4 && ex.is_none() {
                                            ex = Some((n, [xi as f32, zi as f32], gap, ceil_normal));
                                        }
                                    }
                                }
                                PixelSquish::PyramidSelf { .. } => own += 1,
                                PixelSquish::None => {}
                            }
                        }
                    }
                }
            }
            println!("ny={ny}: pixels={total} lava_squish={lava} steep_ceiling={steep} pyramid_self={own} example(nx>0.4 steep)={ex:?}");
        }
    }

    /// Fast-cross budget table (`--ignored --nocapture`).
    #[test]
    #[ignore]
    fn print_cross_budget() {
        for i in 0..=24 {
            let nx = 0.30 + i as f32 * 0.01;
            let b = cross_budget(nx);
            println!(
                "nx0={nx:.2} depart=({:.3},{:.3},{:.3}) start=({:.0},{:.0}) dist={:.0} clean_frames={:?} min_speed={:?}",
                b.depart[0], b.depart[1], b.depart[2], b.start[0], b.start[1], b.dist, b.frames, b.min_speed()
            );
        }
        for f in 3515..=3518 {
            let n = [0.413, 0.849, 0.328];
            let b = cross_budget_from(n, rest_offset(n), f);
            println!("v8 depart (0.413,0.849,0.328) board f{f}: dist={:.0} clean_frames={:?} min_speed={:?}", b.dist, b.frames, b.min_speed());
        }
    }
    /// **Fast-cross budget** (the barrier behind the 26-frame crossing).
    /// From a rest load on the lava frontier a straight ground crossing must
    /// reach the f3515 staging point inside a 1..3-frame window. The window
    /// is latest (20..21 rider frames) for the `+x`-heavy load
    /// `(0.505, 0.205)` and even there needs a mean world speed above 29 u/f
    /// from a standing start. Even an idealised slide kick (three set-up
    /// ticks at <= 10 u/f, then 32 u/f with no friction, ignoring that its
    /// airborne ticks unload the rider) covers less than the distance in the
    /// latest clean frame count of every frontier load.
    #[test]
    fn fast_cross_budget_exceeds_zero_a_ground_speed() {
        let mut best: Option<CrossBudget> = None;
        for i in 0..=50 {
            let b = cross_budget(0.30 + i as f32 * 0.005);
            let Some((lo, hi)) = b.frames else { continue };
            // The clean window is never wider than three rider frames.
            assert!(hi - lo <= 2, "{b:?}");
            // Idealised slide-kick reach in `hi` ticks.
            let reach = 30.0 + 32.0 * (hi as f32 - 3.0).max(0.0);
            assert!(b.dist > reach, "{b:?} reach {reach}");
            if best.is_none_or(|x| b.min_speed() < x.min_speed()) {
                best = Some(b);
            }
        }
        let best = best.expect("some frontier load has a clean window");
        assert!((0.49..=0.51).contains(&best.depart[0]), "{best:?}");
        assert!(best.frames.is_some_and(|(_, hi)| (20..=21).contains(&hi)), "{best:?}");
        assert!((29.0..31.0).contains(&best.min_speed().unwrap()), "{best:?}");
        // The old diagonal departure `(0.413, 0.849, 0.328)` had exactly one
        // clean frame count (10) at 53 u/f, and none on any later Track tick.
        let old = [0.413f32, 0.849, 0.328];
        let b = cross_budget_from(old, rest_offset(old), 3515);
        assert_eq!(b.frames, Some((10, 10)), "{b:?}");
        assert!(b.min_speed().unwrap() > 50.0);
        assert!((3516..=3522).all(|f| cross_budget_from(old, rest_offset(old), f).frames.is_none()));
        // No frontier load opens a window on a later boarding tick either.
        for f in 3516..=3519 {
            for i in 0..=24 {
                let n = frontier_normal(0.30 + i as f32 * 0.01);
                if let Some((_, hi)) = cross_budget_from(n, rest_offset(n), f).frames {
                    let b = cross_budget_from(n, rest_offset(n), f);
                    assert!(b.dist > 30.0 + 32.0 * (hi as f32 - 3.0).max(0.0), "f{f} {b:?}");
                }
            }
        }
    }

    /// `carry_shortfall` is zero on a clean boarding normal and measures the
    /// tilt missing from the two live v8 boardings (old diagonal load,
    /// `+x`-biased load) in rider frames (0.01 per frame).
    #[test]
    fn carry_shortfall_measures_the_distance_to_a_clean_carry() {
        let step = TRACK_STEP_NEAR_PYRAMID2;
        let s = |n: [f32; 3], f: u32| carry_shortfall(n, PYRAMID2_PIVOT, track_center_at(f), step);
        assert_eq!(s([0.32, 0.80, 0.42], 3516), Some([0.0, 0.0]));
        // Old live boarding (f3516): 14 rider frames of nx short.
        let old = s([0.176, 0.799, 0.495], 3516).unwrap();
        assert!((old[0] - 0.14).abs() < 0.011 && old[1] <= 0.0, "{old:?}");
        // +x-biased live boarding (f3515): 5 frames short.
        let new = s([0.239, 0.788, 0.445], 3515).unwrap();
        assert!((new[0] - 0.05).abs() < 0.011 && new[0].max(new[1].abs()) < old[0], "{new:?}");
        // Below the lava no correction helps.
        assert_eq!(s([0.32, 0.80, 0.42], 3514), None);
    }
}

#[test]
fn live_lip_on_moving_support() {
    let m = super::quarter_step::moving_fixture();
    assert_eq!(
        lip_contact_live(&m, [65536. + 100., 0., 100.]),
        Some(Lip::Squish(120.))
    );
    assert_eq!(lip_contact_live(&m, [800., 0., 800.]), None);
}

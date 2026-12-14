//! Slide paths: progress along a winding slide, for the two stars a straight
//! line to the end ignores (PSS "under 21 seconds", CCM's Big Penguin Race).
//!
//! Both courses are `TERRAIN_SLIDE` areas: every floor not flat to ~1 degree
//! is slippery (mario.c `mario_floor_is_slippery`), so Mario slides at once
//! and `update_sliding` (mario_actions_moving.c) only loses speed by the
//! `lossFactor` (0.98 on very slippery floor, up to 1.0 with the stick held
//! along the slide direction: `intendedMag / 32 * forward * 0.02 + 0.98`),
//! while `update_sliding_angle` adds `accel * steepness` (10 for the slide
//! class). Holding the stick down the slide is then the fastest, and
//! steering sideways turns the velocity (`slideVel` rotation) at the cost
//! of nothing but direction.
//!
//! A path is a polyline; progress is the remaining length from the point
//! of the path nearest to Mario (the vertical axis counted double, the
//! slide's layers lie above each other). The PSS path is derived here from
//! the slide's floor triangles (levels/pss/areas/1/collision.inc.c: the
//! triangles' centroids, shortest downhill walk to the end quad); PSS has
//! no path object. CCM's is the racing penguin's own trajectory
//! (levels/ccm/areas/2/trajectory.inc.c).

use std::sync::OnceLock;

use obrrt_core::dist;

/// PSS: Mario's entry point, then the greedy downhill walk over the slide's floor triangles' centroids (re-sampled every 400 units), then the end quad's centre.
pub const PSS_PATH: &[[f32; 3]] = &[
    [5632.0, 6656.0, -5631.0],
    [3005.0, 6129.0, -5460.0],
    [594.0, 5571.0, -5460.0],
    [-3764.0, 4574.0, -5274.0],
    [-4340.0, 4477.0, -5199.0],
    [-4861.0, 4379.0, -5017.0],
    [-5316.0, 4282.0, -4691.0],
    [-5645.0, 4179.0, -4216.0],
    [-5819.0, 4072.0, -3573.0],
    [-5856.0, 3862.0, -2080.0],
    [-5814.0, 3541.0, 186.0],
    [-5609.0, 3403.0, 900.0],
    [-5173.0, 3259.0, 1393.0],
    [-4509.0, 3111.0, 1703.0],
    [-3551.0, 2947.0, 1844.0],
    [-2678.0, 2816.0, 2017.0],
    [-2055.0, 2797.0, 2018.0],
    [-983.0, 2756.0, 2019.0],
    [1431.0, 1320.0, 2023.0],
    [2812.0, 549.0, 2024.0],
    [3516.0, 372.0, 2073.0],
    [4349.0, 231.0, 2302.0],
    [5009.0, 124.0, 2786.0],
    [5489.0, 17.0, 3428.0],
    [5715.0, -87.0, 4226.0],
    [5624.0, -191.0, 5058.0],
    [5295.0, -294.0, 5787.0],
    [4722.0, -396.0, 6305.0],
    [3970.0, -499.0, 6519.0],
    [3182.0, -596.0, 6477.0],
    [2498.0, -692.0, 6174.0],
    [2006.0, -789.0, 5628.0],
    [1779.0, -887.0, 4913.0],
    [1729.0, -956.0, 3988.0],
    [2002.0, -970.0, 3029.0],
    [1729.0, -977.0, 2689.0],
    [1729.0, -1208.0, 1965.0],
    [1729.0, -1225.0, 1523.0],
    [1729.0, -1233.0, 845.0],
    [1729.0, -1447.0, 319.0],
    [1729.0, -1481.0, -178.0],
    [1729.0, -1492.0, -997.0],
    [1729.0, -1754.0, -1358.0],
    [1729.0, -1856.0, -1921.0],
    [1727.0, -1996.0, -3216.0],
    [1711.0, -2129.0, -4261.0],
    [1355.0, -2250.0, -5097.0],
    [1170.0, -2339.0, -5559.0],
    [842.0, -2429.0, -5848.0],
    [437.0, -2526.0, -5944.0],
    [11.0, -2616.0, -5885.0],
    [-327.0, -2709.0, -5626.0],
    [-812.0, -2897.0, -4771.0],
    [-1371.0, -2978.0, -4389.0],
    [-1801.0, -3069.0, -4157.0],
    [-2348.0, -3251.0, -3884.0],
    [-3035.0, -3408.0, -3984.0],
    [-3796.0, -3516.0, -4476.0],
    [-4550.0, -3600.0, -4231.0],
    [-5165.0, -3709.0, -3788.0],
    [-5651.0, -3807.0, -3408.0],
    [-5867.0, -3908.0, -2842.0],
    [-5863.0, -3972.0, -2339.0],
    [-6050.0, -4186.0, -170.0],
    [-6186.0, -4496.0, 3115.0],
    [-6357.0, -4500.0, 3149.0],
];

/// CCM: ccm_seg7_trajectory_penguin_race (levels/ccm/areas/2/trajectory.inc.c), the racing penguin's own path, top to the finish line.
pub const CCM_PATH: &[[f32; 3]] = &[
    [-4762.0, 6660.0, -6143.0],
    [-4133.0, 6455.0, -6100.0],
    [-2000.0, 6100.0, -5944.0],
    [-1200.0, 6033.0, -5833.0],
    [1022.0, 5611.0, -6033.0],
    [3833.0, 5033.0, -6233.0],
    [6055.0, 4598.0, -5766.0],
    [6677.0, 4462.0, -4877.0],
    [6277.0, 4417.0, -3344.0],
    [4788.0, 4280.0, -1844.0],
    [2211.0, 4086.0, -555.0],
    [522.0, 3687.0, -222.0],
    [-724.0, 3443.0, -466.0],
    [-1350.0, 3302.0, -1288.0],
    [-1255.0, 3039.0, -3000.0],
    [-2233.0, 2785.0, -4533.0],
    [-3288.0, 2622.0, -4820.0],
    [-4266.0, 2480.0, -4555.0],
    [-4900.0, 2333.0, -3944.0],
    [-5066.0, 2175.0, -2977.0],
    [-4833.0, 2018.0, -1999.0],
    [-4122.0, 1866.0, -1366.0],
    [-3200.0, 1736.0, -1088.0],
    [-222.0, 1027.0, -1200.0],
    [1333.0, 761.0, -1733.0],
    [2488.0, 562.0, -2944.0],
    [2977.0, 361.0, -4988.0],
    [3754.0, 329.0, -5689.0],
    [5805.0, 86.0, -5980.0],
    [6566.0, -449.0, -4133.0],
    [6689.0, -1119.0, -888.0],
    [6688.0, -2127.0, 1200.0],
    [6666.0, -2573.0, 3555.0],
    [6600.0, -2667.0, 4333.0],
    [6366.0, -2832.0, 5722.0],
    [5844.0, -3021.0, 6355.0],
    [2955.0, -3394.0, 6255.0],
    [1788.0, -3512.0, 5988.0],
    [-89.0, -3720.0, 5188.0],
    [-732.0, -3910.0, 4144.0],
    [-722.0, -4095.0, 2688.0],
    [-1333.0, -4198.0, 1255.0],
    [-2377.0, -4302.0, 788.0],
    [-4500.0, -4684.0, 277.0],
    [-5466.0, -4790.0, 11.0],
    [-6044.0, -4860.0, -333.0],
    [-6388.0, -5079.0, -1155.0],
    [-6510.0, -5389.0, -2666.0],
    [-6476.0, -5555.0, -3622.0],
    [-6488.0, -5684.0, -4777.0],
    [-6488.0, -5829.0, -6088.0],
    [-6507.0, -5841.0, -6400.0],
];

/// Weight of the vertical axis when finding the nearest path point.
const Y_WEIGHT: f32 = 2.0;

pub struct SlidePath {
    pts: &'static [[f32; 3]],
    /// Path length from each point to the end.
    rest: Vec<f32>,
}

/// Where Mario is on a path.
pub struct Progress {
    /// Path length left from the nearest point to the end.
    pub remaining: f32,
    /// Distance from the path (the weighted one, a measure of straying).
    pub off: f32,
    /// Index of the segment's end point.
    pub next: usize,
}

impl SlidePath {
    pub fn new(pts: &'static [[f32; 3]]) -> SlidePath {
        let mut rest = vec![0.0; pts.len()];
        for i in (0..pts.len() - 1).rev() {
            rest[i] = rest[i + 1] + dist(pts[i], pts[i + 1]);
        }
        SlidePath { pts, rest }
    }

    pub fn total(&self) -> f32 {
        self.rest[0]
    }

    /// The nearest point of the path to `p` and the length beyond it.
    pub fn progress(&self, p: [f32; 3]) -> Progress {
        let w = |a: [f32; 3], b: [f32; 3]| {
            let d = [a[0] - b[0], (a[1] - b[1]) * Y_WEIGHT, a[2] - b[2]];
            (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]).sqrt()
        };
        let mut best = Progress { remaining: self.total(), off: f32::INFINITY, next: 1 };
        for i in 0..self.pts.len() - 1 {
            let (a, b) = (self.pts[i], self.pts[i + 1]);
            let ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
            let len2 = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2];
            let t = if len2 > 0.0 {
                (((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1] + (p[2] - a[2]) * ab[2]) / len2).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let q = [a[0] + ab[0] * t, a[1] + ab[1] * t, a[2] + ab[2] * t];
            let off = w(p, q);
            if off < best.off {
                best = Progress { remaining: self.rest[i + 1] + dist(q, b), off, next: i + 1 };
            }
        }
        best
    }

    /// A point `ahead` units further along the path from Mario's nearest point.
    pub fn ahead(&self, p: [f32; 3], ahead: f32) -> [f32; 3] {
        let pr = self.progress(p);
        let want = (pr.remaining - ahead).max(0.0);
        // The first point with at most `want` left; interpolate in its segment.
        let mut i = pr.next;
        while i + 1 < self.pts.len() && self.rest[i] > want {
            i += 1;
        }
        if i == 0 || self.rest[i] >= want {
            return self.pts[i];
        }
        let (a, b) = (self.pts[i - 1], self.pts[i]);
        let seg = self.rest[i - 1] - self.rest[i];
        let t = if seg > 0.0 { (self.rest[i - 1] - want) / seg } else { 1.0 };
        [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]
    }
}

pub fn pss() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(PSS_PATH))
}

pub fn ccm() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(CCM_PATH))
}

/// Claim 1.14 (`racing_penguin.inc.c:60-94`, `ccm_seg7_trajectory_penguin_race`):
/// 52 waypoints (`0..=52` with ID `27` omitted in `trajectory.inc.c`).
pub const PENGUIN_NUM_WAYPOINTS: usize = CCM_PATH.len();
/// Cutoff waypoint index (`oPathedPrevWaypointFlags & 0xFF >= 35`): after waypoint 35,
/// `oRacingPenguinWeightedNewTargetSpeed` approaches `-500.0` regardless of `mario_y`
/// and minimum target speed drops from `70.0` to `60.0`.
pub const PENGUIN_CUTOFF_WAYPOINT: u8 = 35;
pub const PENGUIN_MIN_SPEED_BEFORE_CUTOFF: f32 = 70.0;
pub const PENGUIN_MIN_SPEED_AFTER_CUTOFF: f32 = 60.0;
pub const PENGUIN_MAX_SPEED: f32 = 150.0;

/// Exact `racing_penguin_act_race` speed recurrence (`racing_penguin.inc.c:69-86`):
/// updates `weighted` (`oRacingPenguinWeightedNewTargetSpeed`) and returns the next
/// penguin `oForwardVel` (`obj_forward_vel_approach(targetSpeed, 0.4f)`).
pub fn penguin_target_speed_step(
    penguin_y: f32,
    mario_y: f32,
    waypoint_idx: u8,
    weighted: &mut f32,
    current_fv: f32,
) -> f32 {
    let dy = penguin_y - mario_y;
    let mut min_speed = PENGUIN_MIN_SPEED_BEFORE_CUTOFF;
    if dy < 100.0 || waypoint_idx >= PENGUIN_CUTOFF_WAYPOINT {
        if waypoint_idx >= PENGUIN_CUTOFF_WAYPOINT {
            min_speed = PENGUIN_MIN_SPEED_AFTER_CUTOFF;
        }
        *weighted = super::super::inverse::dyngeo::approach_by_increment(-500.0, *weighted, 100.0);
    } else {
        *weighted = super::super::inverse::dyngeo::approach_by_increment(1000.0, *weighted, 30.0);
    }
    let target = (0.1 * (*weighted + dy)).clamp(min_speed, PENGUIN_MAX_SPEED);
    super::super::inverse::dyngeo::approach_by_increment(target, current_fv, 0.4)
}

/// Opt-in waypoint-aware Penguin-Y ETA shaping helper (Claim 1.14, CCM WR):
/// before `waypoint_idx == 35`, staying strictly lower than the penguin (`dy >= 100`)
/// accelerates `weighted` by `+30/f` up to `+1000` (giving `target_speed` up to `150.0`
/// instead of `70.0`!). Returns an ETA frame bonus `<= 0.0` (lower ETA = better) when
/// `dy >= 100`, or small penalty when `dy < 100` before waypoint 35; zero after waypoint 35.
pub fn penguin_y_shaping_bonus(penguin_y: f32, mario_y: f32, waypoint_idx: u8) -> f64 {
    if waypoint_idx >= PENGUIN_CUTOFF_WAYPOINT {
        return 0.0;
    }
    let dy = penguin_y - mario_y;
    if dy >= 100.0 {
        -2.5 - ((dy - 100.0).min(500.0) as f64) * 0.005
    } else {
        ((100.0 - dy).min(400.0) as f64) * 0.015
    }
}

/// Exact inverse threshold for Claim 1.14: returns the maximum `mario_y` (`penguin_y - 100.0`)
/// required to keep `weighted` ramping `+30/f` toward `+1000.0`, and `None` once past waypoint 35.
pub fn penguin_max_mario_y_for_boost(penguin_y: f32, waypoint_idx: u8) -> Option<f32> {
    (waypoint_idx < PENGUIN_CUTOFF_WAYPOINT).then_some(penguin_y - 100.0)
}

/// BitDW (`LEVEL_BITDW`): coarse static platform centerline from start to the
/// Bowser 1 warp pipe (`levels.json` ROM geometry — follows the 180-degree
/// switchback West past the Goombas/Amps before climbing East to the pipe).
pub const BITDW_PATH: &[[f32; 3]] = &[
    [-7443.0, -3153.0, 3886.0],
    [-6368.0, -3200.0, 3883.0],
    [-3245.0, -3050.0, 3893.0],
    [-1658.0, -3150.0, 3893.0],
    [797.0, -3000.0, 3868.0],
    [1800.0, -2300.0, 3000.0],
    [512.0, -1024.0, 3200.0],
    [-2047.0, -1433.0, 3685.0],
    [-2405.0, -1228.0, 1740.0],
    [-4013.0, -670.0, 990.0],
    [-5251.0, -276.0, 967.0],
    [-6466.0, 9.0, 986.0],
    [-7108.0, 209.0, 356.0],
    [-7665.0, 502.0, -251.0],
    [-7116.0, 717.0, -819.0],
    [-7103.0, 844.0, -2088.0],
    [-5728.0, 819.0, -2151.0],
    [-5062.0, 922.0, -1895.0],
    [-2656.0, 889.0, -2156.0],
    [-2052.0, 889.0, -928.0],
    [-966.0, 922.0, 44.0],
    [-147.0, 894.0, 512.0],
    [1491.0, 1273.0, 512.0],
    [2207.0, 922.0, 44.0],
    [3922.0, 1740.0, -7.0],
    [5382.0, 1536.0, -6.0],
    [6816.0, 2860.0, -7.0],
];

/// BitFS (`LEVEL_BITFS`): verified platform & staircase centerline from start to
/// the Bowser 2 warp pipe (`[6735, 3681, 99]`), including the west tower stairs
/// (`[-6500, 2765] -> [-7406, 3174, -868] -> [-6074, 3481] -> [-5426, 3686]`).
pub const BITFS_PATH: &[[f32; 3]] = &[
    [-7577.0, -2900.0, 0.0],
    [-5733.0, -3071.0, 0.0],
    [-2866.0, -3225.0, -715.0],
    [-1945.0, -3225.0, -715.0],
    [1126.0, -3065.0, 307.0],
    [2340.0, -2764.0, 580.0],
    [3660.0, -2764.0, 300.0],
    [5786.0, -2380.0, 266.0],
    [4454.0, -2226.0, 266.0],
    [3890.0, -2043.0, 266.0],
    [2867.0, -1279.0, 307.0],
    [3123.0, -511.0, 307.0],
    [2103.0, 198.0, 312.0],
    [1229.0, 205.0, -410.0],
    [-741.0, 589.0, 307.0],
    [-1433.0, 717.0, -127.0],
    [-3276.0, 102.0, 2.0],
    [-5017.0, 205.0, 310.0],
    [-5836.0, 410.0, 300.0],
    [-5150.0, 725.0, -300.0],
    [-5150.0, 1475.0, -250.0],
    [-4800.0, 1630.0, 20.0],
    [-5390.0, 2445.0, 0.0],
    [-6500.0, 2765.0, 200.0],
    [-7300.0, 2867.0, -200.0],
    [-7406.0, 3174.0, -868.0],
    [-6501.0, 3379.0, -646.0],
    [-6074.0, 3481.0, -765.0],
    [-5426.0, 3686.0, 183.0],
    [-4556.0, 3482.0, 97.0],
    [-3225.0, 3487.0, 96.0],
    [-1381.0, 3487.0, 96.0],
    [614.0, 3584.0, 96.0],
    [1843.0, 3584.0, 96.0],
    [3072.0, 3584.0, 96.0],
    [4979.0, 4250.0, 96.0],
    [6249.0, 4343.0, 70.0],
    [6735.0, 3681.0, 99.0],
];

/// BitS (`LEVEL_BITS`): verified continuous centerline from start to the
/// Bowser 3 warp pipe (`[351, 6652, -6030]`) following the real switchbacks.
pub const BITS_PATH: &[[f32; 3]] = &[
    [-7039.0, -4812.0, 4.0],
    [-5106.0, -4679.0, 164.0],
    [-3150.0, -4343.0, 316.0],
    [-1128.0, -4041.0, 418.0],
    [913.0, -4017.0, 233.0],
    [1966.0, -3760.0, 138.0],
    [2975.0, -2198.0, 48.0],
    [1667.0, -2090.0, -538.0],
    [484.0, -1397.0, -599.0],
    [-472.0, -1393.0, -615.0],
    [-1372.0, -915.0, -629.0],
    [-56.0, -7.0, -616.0],
    [904.0, -103.0, -597.0],
    [1781.0, 629.0, -592.0],
    [2557.0, 1277.0, -592.0],
    [3475.0, 1337.0, -616.0],
    [4460.0, 1411.0, -777.0],
    [5259.0, 1909.0, -908.0],
    [5439.0, 2571.0, -1019.0],
    [4728.0, 2530.0, -1079.0],
    [3711.0, 2428.0, -1117.0],
    [2747.0, 2744.0, -1158.0],
    [1715.0, 2530.0, -1189.0],
    [725.0, 2758.0, -1204.0],
    [-158.0, 3008.0, -1006.0],
    [-1728.0, 3110.0, -801.0],
    [-3326.0, 3227.0, -905.0],
    [-3326.0, 3900.0, -905.0],
    [-2611.0, 3800.0, -904.0],
    [-1612.0, 3800.0, -1040.0],
    [-383.0, 3902.0, -1296.0],
    [418.0, 3902.0, -1296.0],
    [435.0, 4107.0, -2047.0],
    [1220.0, 4482.0, -1740.0],
    [2158.0, 4517.0, -1115.0],
    [2866.0, 4718.0, -1439.0],
    [3114.0, 4701.0, -1320.0],
    [2275.0, 5628.0, -1315.0],
    [998.0, 5833.0, -905.0],
    [656.0, 6038.0, -2663.0],
    [417.0, 6140.0, -4557.0],
    [351.0, 6652.0, -6030.0],
];

pub fn bitdw() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(BITDW_PATH))
}

pub fn bitfs() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(BITFS_PATH))
}

pub fn bits() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(BITS_PATH))
}

/// North Basement path from MIPS spawn to the wooden door seam `[-3097, -1279, 1370]`.
pub const MIPS_NORTH_PATH: &[[f32; 3]] = &[
    [200.0, -1177.0, -1280.0],
    [-1792.0, -1177.0, -1400.0],
    [-1792.0, -1177.0, 0.0],
    [-2560.0, -1177.0, 512.0],
    [-2900.0, -1279.0, 1000.0],
    [-3097.0, -1279.0, 1370.0],
];

/// Doorless South Basement loop from the south side of the wooden door
/// (`[-3094, -1279, 1535]`) straight to the 30-star door seam (`[213, -1074, 2149]`).
pub const MIPS_CLIP_PATH: &[[f32; 3]] = &[
    [-3094.0, -1279.0, 1535.0],
    [-2756.0, -1279.0, 2210.0],
    [-2061.0, -1279.0, 2569.0],
    [-1146.0, -1279.0, 2386.0],
    [-200.0, -1074.0, 2220.0],
    [213.0, -1074.0, 2149.0],
];

pub fn mips_north() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(MIPS_NORTH_PATH))
}

pub fn mips_clip() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(MIPS_CLIP_PATH))
}

/// DDD Area 2 ("Board Bowser's Sub"): from the purple `!` switch on the dock
/// (`[6800, 110, 2000]`), west up the spawned hidden-box staircase (`z = 2000`,
/// `levels/ddd/areas/2/macro.inc.c`), onto Bowser's Sub deck, to the star
/// (`[3900, 850, -600]`).
pub const DDD_SUB_PATH: &[[f32; 3]] = &[
    [6800.0, 110.0, 2000.0],
    [6475.0, 0.0, 2000.0],
    [6075.0, 0.0, 2000.0],
    [5775.0, 200.0, 2000.0],
    [5375.0, 400.0, 2000.0],
    [4900.0, 600.0, 2000.0],
    [4450.0, 650.0, 1200.0],
    [4100.0, 750.0, 200.0],
    [3900.0, 850.0, -600.0],
];

pub fn ddd_sub() -> &'static SlidePath {
    static P: OnceLock<SlidePath> = OnceLock::new();
    P.get_or_init(|| SlidePath::new(DDD_SUB_PATH))
}

pub fn bowser_path(level: u32) -> Option<&'static SlidePath> {
    match level {
        17 => Some(bitdw()),
        19 => Some(bitfs()),
        21 => Some(bits()),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn progress_falls_along_path() {
        for path in [pss(), ccm()] {
            let mut last = f32::INFINITY;
            for p in path.pts.iter() {
                let pr = path.progress(*p);
                assert!(pr.remaining <= last + 1.0, "{} after {last}", pr.remaining);
                last = pr.remaining;
            }
            let a = path.ahead(path.pts[0], 1000.0);
            assert!(path.progress(a).remaining < path.total() - 900.0);
        }
    }

    #[test]
    fn penguin_race_speed_step_and_waypoint_cutoff_match_c() {
        assert_eq!(PENGUIN_NUM_WAYPOINTS, 52);
        let mut w_low = 0.0f32;
        let mut w_high = 0.0f32;
        let mut fv_low = 20.0f32;
        let mut fv_high = 20.0f32;
        // Before waypoint 35: Mario 300u below penguin (+30/f weighted) vs Mario above penguin (-100/f weighted).
        for _ in 0..200 {
            fv_low = penguin_target_speed_step(5000.0, 4700.0, 10, &mut w_low, fv_low);
            fv_high = penguin_target_speed_step(5000.0, 5100.0, 10, &mut w_high, fv_high);
        }
        assert!(w_low > 999.0 && w_high == -500.0, "w_low={w_low}, w_high={w_high}");
        assert!(fv_low > fv_high + 25.0, "fv_low={fv_low}, fv_high={fv_high}");
        assert!(penguin_y_shaping_bonus(5000.0, 4700.0, 10) < penguin_y_shaping_bonus(5000.0, 5100.0, 10));
        assert_eq!(penguin_max_mario_y_for_boost(5000.0, 10), Some(4900.0));

        // At/after waypoint 35: weighted drops to -500 regardless of mario_y, and min_speed drops to 60!
        for _ in 0..20 {
            fv_low = penguin_target_speed_step(0.0, -500.0, 35, &mut w_low, fv_low);
        }
        assert_eq!(w_low, -500.0);
        assert_eq!(penguin_y_shaping_bonus(0.0, -500.0, 35), 0.0);
        assert_eq!(penguin_max_mario_y_for_boost(0.0, 35), None);
    }
}

//! Shell coin routing for `Coins::ShellMeadowSweep`: a receding-horizon
//! planner over the live loose coins (and awake bags), on the exact shell
//! kinematics of [`shell_kin`].
//!
//! The game's rules it plans with:
//!
//! - Mario interacts with **one coin a frame** (`mario_process_interactions`
//!   takes one object per interaction type), within `37 + 100` horizontally
//!   and with the two cylinders overlapping vertically (Mario 160 tall, a
//!   coin 64).
//! - A `bhvMovingYellowCoin` is intangible for its first 10 frames, falls at
//!   3 a frame, bounces at half speed above 17.5 and then slides on at the
//!   speed it has (`oFriction = 1`).
//! - The shell turns `0x800` a frame on the ground and not at all in the
//!   air; its ground speed only grows (`+1.1 - v / 58`) under a full stick.
//!
//! Two scores, one rollout. While coins are still owed beyond what lies
//! around (`harvest`), a candidate arc is worth its discounted pickups, its
//! bag contacts and the coin density ahead of where it ends. Once the live
//! supply covers what is owed and an exit is known (`tour`), a candidate is
//! worth the frames it leaves to the exit: the horizon, then a
//! cheapest-insertion path from its end through the coins still owed.
//! During a dense harvest the last turn opens into a second horizon,
//! steering via a waypoint as the quota approaches.

use super::shell_kin::{self, BAG_CONTACT, COIN_CONTACT, MAX_SPEED, OMEGA, TURN_RATE};
use std::f32::consts::TAU;

/// Mario's hitbox height.
const MARIO_HEIGHT: f32 = 160.0;
/// A coin's hitbox height.
const COIN_HEIGHT: f32 = 64.0;
/// `bhvMovingYellowCoin`: intangible while `oTimer < 10`.
pub const COIN_INTANGIBLE_FRAMES: i32 = 10;
/// Object gravity of coins and bags (`oGravity = 3`).
const OBJ_GRAVITY: f32 = 3.0;
/// Contact margin the plan keeps (float drift, slope).
const MARGIN: f32 = 1.0;
/// Nominal frames per segment and segments per candidate.
const SEG: usize = 8;
const SEGS: usize = 3;
/// Base planning horizon in frames.
pub const HORIZON: usize = SEG * SEGS;
/// Turn rates tried per segment (yaw units a frame).
const RATES: [i32; 5] = [-TURN_RATE, -TURN_RATE / 2, 0, TURN_RATE / 2, TURN_RATE];
/// Pickup discount a frame: sooner is better, and nearer plans are surer.
const DISCOUNT: f32 = 0.97;
/// Radius of the density kernel ahead of a candidate's end.
const DENSITY_RADIUS: f32 = 700.0;
/// Coin-equivalents per unit of kernel density.
const DENSITY_WEIGHT: f32 = 0.10;
/// Frames ahead of a candidate's end at which the density is taken.
const DENSITY_LEAD: f32 = 6.0;
/// Nearest untaken coins the pull is measured to.
const PULL_COINS: usize = 8;
/// Coin-equivalents per frame of travel to them.
const PULL_WEIGHT: f32 = 0.2;
/// A path passing this close to a coin takes it.
const PASS: f32 = COIN_CONTACT - 22.0;
/// Clearance kept around a hazard's contact radius.
const HAZARD_MARGIN: f32 = 30.0;
/// What touching a hazard costs, in the score's units (coins or frames).
const CRASH_COST: f32 = 1000.0;
/// What a frame beyond the scene's bounds costs, in the score's units.
const ASTRAY_COST: f32 = 3.0;
/// Coins owed above which the exit tour is not planned (the supply turns over).
const TOUR_MAX_NEED: usize = 8;
/// Coins owed above which the exit-funnel corridor bias is inactive.
/// Below this, the approach-to-exit weight ramps up so the last 10–25
/// coins are collected along the corridor toward the exit, keeping
/// the final leg short.
const FUNNEL_MAX_NEED: usize = 25;
/// Under four potential contacts, let the coin planner make finer turns.
pub(super) const STACK_MIN: usize = 4;

/// The floor: the plane under the rider, corrected near resting coins by
/// their own heights (a meadow rolls, and a coin on the ground marks it).
#[derive(Debug, Clone)]
pub struct Ground {
    pub at: [f32; 3],
    /// dy/dx and dy/dz of the rider's floor.
    pub slope: [f32; 2],
    /// Points known to be on the floor.
    pub samples: Vec<[f32; 3]>,
}

/// Samples further than this say nothing about a point's floor.
const SAMPLE_RADIUS: f32 = 450.0;

impl Ground {
    pub fn new(pos: [f32; 3], floor_y: f32, normal: [f32; 3], samples: Vec<[f32; 3]>) -> Ground {
        let ny = if normal[1].abs() < 0.2 { 1.0 } else { normal[1] };
        Ground { at: [pos[0], floor_y, pos[2]], slope: [-normal[0] / ny, -normal[2] / ny], samples }
    }
    fn plane(&self, x: f32, z: f32) -> f32 {
        self.at[1] + self.slope[0] * (x - self.at[0]) + self.slope[1] * (z - self.at[2])
    }
    /// Floor height at (x, z): inverse-square blend of the rider's plane
    /// (trusted near the rider) and the samples within [`SAMPLE_RADIUS`].
    pub fn y(&self, x: f32, z: f32) -> f32 {
        let w = |d: f32| 1.0 / (d * d + 2500.0);
        let own = (x - self.at[0]).hypot(z - self.at[2]);
        let (mut sum, mut tot) = (0.0f32, 0.0f32);
        if own <= SAMPLE_RADIUS {
            sum += w(own) * self.plane(x, z);
            tot += w(own);
        }
        for q in &self.samples {
            let d = (x - q[0]).hypot(z - q[2]);
            if d <= SAMPLE_RADIUS {
                sum += w(d) * q[1];
                tot += w(d);
            }
        }
        if tot > 0.0 { sum / tot } else { self.plane(x, z) }
    }
}

/// A coin or a bag: where it is, its step a frame, frames until tangible.
#[derive(Debug, Clone, Copy)]
pub struct Mote {
    pub p: [f32; 3],
    pub v: [f32; 3],
    pub wait: u16,
    pub grounded: bool,
}

impl Mote {
    /// One frame of `object_step` on `floor` (no walls).
    fn step(&mut self, floor: &Ground) {
        let before = floor.y(self.p[0], self.p[2]);
        self.p[0] += self.v[0];
        self.p[2] += self.v[2];
        let fy = floor.y(self.p[0], self.p[2]);
        if self.grounded {
            self.p[1] += fy - before;
        } else {
            self.v[1] = (self.v[1] - OBJ_GRAVITY).max(-75.0);
            self.p[1] += self.v[1];
            if self.p[1] < fy {
                self.p[1] = fy;
                if self.v[1] < -17.5 {
                    self.v[1] = -self.v[1] / 2.0;
                } else {
                    self.v[1] = 0.0;
                    self.grounded = true;
                }
            }
        }
        self.wait = self.wait.saturating_sub(1);
    }
}

/// The shell rider.
#[derive(Debug, Clone, Copy)]
pub struct Rider {
    pub p: [f32; 3],
    pub yaw: i32,
    pub v: f32,
    pub vy: f32,
    pub air: bool,
}

impl Rider {
    fn dir(&self) -> [f32; 2] {
        let a = (self.yaw as i16) as f32 * TAU / 65536.0;
        [a.sin(), a.cos()]
    }

    /// One frame at turn `rate` under a full forward stick.
    fn step(&mut self, rate: i32, floor: &Ground) {
        if self.air {
            self.v = shell_kin::air_step(self.v, 1.0, 1.0);
            self.vy = (self.vy - 4.0).max(-75.0);
            let d = self.dir();
            self.p[0] += self.v * d[0];
            self.p[2] += self.v * d[1];
            self.p[1] += self.vy;
            let fy = floor.y(self.p[0], self.p[2]);
            if self.p[1] <= fy {
                self.p[1] = fy;
                self.air = false;
            }
        } else {
            self.yaw += rate.clamp(-TURN_RATE, TURN_RATE);
            self.v = shell_kin::ground_step(self.v, MAX_SPEED, true);
            let d = self.dir();
            self.p[0] += self.v * d[0];
            self.p[2] += self.v * d[1];
            self.p[1] = floor.y(self.p[0], self.p[2]);
        }
    }
}

/// The community SL 100c meadow brute-forcer (`sm64_us_gfxtest_260125`)
/// counts banked coins plus active moving yellows, including the ten
/// intangible spawn frames. Match the west harvest box in star120_us.
/// The object reader already filters inactive pool slots.
pub fn coins_potential(s: &obrrt_core::St) -> Option<usize> {
    let west = |p: [f32; 3]| (-3800.0..=-800.0).contains(&p[0]) && (-5400.0..=-2400.0).contains(&p[2]);
    if s.zone() != (obrrt_core::layout::LEVEL_SL as u16, 1)
        || !s.action_has(obrrt_core::layout::ACT_FLAG_RIDING_SHELL)
        || !(10..70).contains(&s.coins)
        || !west(s.pos)
        || s.has_star(10, 6)
    {
        return None;
    }
    let moving = obrrt_core::bhv_addr("bhvMovingYellowCoin")?;
    let count = s.objects().iter().filter(|o| o.bhv == moving && west(o.pos)).count();
    (count >= 4).then_some(s.coins as usize + count)
}

/// Three supply phases from the community SL 100c meadow brute-forcer
/// (`sm64_us_gfxtest_260125`) potential, independent of seed and timer.
pub fn potential_tier(s: &obrrt_core::St) -> Option<u8> {
    coins_potential(s).map(|n| u8::from(n >= 60) + u8::from(n >= 140))
}

/// Projected Red #6 arrival from the community SL 100c meadow brute-forcer
/// (`sm64_us_gfxtest_260125`). Use the live exit, horizontal distance and
/// the shortest binary-angle turn, including the exact half-turn.
pub fn projected_exit_frames(pos: [f32; 3], yaw: i16, exit: [f32; 3]) -> f32 {
    let (dx, dz) = (exit[0] - pos[0], exit[2] - pos[2]);
    if dx == 0.0 && dz == 0.0 {
        return 0.0;
    }
    let target = (dx.atan2(dz) * (65536.0 / TAU)).round() as i32 as i16;
    dx.hypot(dz) / 56.0 + target.wrapping_sub(yaw).unsigned_abs() as f32 / 2048.0
}

/// Speed-aware exit projection: uses the rider's actual speed instead of the
/// fixed 56 u/f estimate, giving a tighter funnel when the shell is fast
/// (the common case at the meadow exit approach).
fn projected_exit_at_speed(pos: [f32; 3], yaw: i16, v: f32, exit: [f32; 3]) -> f32 {
    let (dx, dz) = (exit[0] - pos[0], exit[2] - pos[2]);
    if dx == 0.0 && dz == 0.0 {
        return 0.0;
    }
    let target = (dx.atan2(dz) * (65536.0 / TAU)).round() as i32 as i16;
    let speed = v.max(20.0);
    dx.hypot(dz) / speed + target.wrapping_sub(yaw).unsigned_abs() as f32 / (TURN_RATE as f32)
}

fn hd(a: [f32; 3], b: [f32; 3]) -> f32 {
    (a[0] - b[0]).hypot(a[2] - b[2])
}

/// Heights above the local floor decide the vertical overlap: an error in
/// the floor's own height then cancels for everything resting on it.
fn touches(r: &Rider, floor: &Ground, m: &Mote, contact: f32, height: f32) -> bool {
    let (dx, dz) = (r.p[0] - m.p[0], r.p[2] - m.p[2]);
    if m.wait != 0 || dx * dx + dz * dz > (contact - MARGIN).powi(2) {
        return false;
    }
    let lift = |p: [f32; 3], resting: bool| if resting { 0.0 } else { (p[1] - floor.y(p[0], p[2])).max(0.0) };
    let (rl, ml) = (lift(r.p, !r.air), lift(m.p, m.grounded));
    ml < rl + MARIO_HEIGHT && ml + height > rl
}

/// What the planner is asked.
#[derive(Debug, Clone)]
pub struct Scene {
    pub rider: Rider,
    pub floor: Ground,
    pub coins: Vec<Mote>,
    pub bags: Vec<Mote>,
    /// Coins still to take before the exit (exactly: one more loses).
    pub need: usize,
    /// Where to end, once `need` coins are taken.
    pub exit: Option<[f32; 3]>,
    /// Base value of a bag contact (0: loose supply covers the quota).
    pub bag_value: f32,
    /// Objects that knock the rider off the shell (damage hitboxes), with
    /// their contact radius: no arc may touch one.
    pub hazards: Vec<([f32; 3], f32)>,
}

/// More than a horizon of potential pickups at one coin per frame.
pub(super) const CLOUD_MIN: usize = HORIZON + 1;

impl Scene {
    /// A short jump spends roughly half a horizon above the ground.
    /// Require another horizon of nearby drops for the turn after landing.
    pub(super) fn burst_cloud(&self) -> bool {
        let count = HORIZON + HORIZON / 2;
        self.coins.iter().filter(|m| hd(m.p, self.rider.p) <= DENSITY_RADIUS + COIN_CONTACT).take(count).count() == count
    }

    /// Count distinct coins entering ground pickup height within one
    /// steering segment, including coins that bounce back out of reach.
    pub(super) fn landing_cloud(&self) -> bool {
        if self.coins.len() < CLOUD_MIN {
            return false;
        }
        self.coins.iter().filter(|&&coin| {
            let mut m = coin;
            for _ in 0..SEG {
                m.step(&self.floor);
                if m.wait == 0 && hd(m.p, self.rider.p) <= DENSITY_RADIUS
                    && (m.grounded || (m.p[1] - self.floor.y(m.p[0], m.p[2])).abs() < MARIO_HEIGHT)
                {
                    return true;
                }
            }
            false
        }).take(CLOUD_MIN).count() == CLOUD_MIN
    }

    /// The box (x, z) around everything known to stand on reachable ground:
    /// the rider, the coins, the bags and the exit. Beyond it lie walls and
    /// drops the planner cannot see, and a wall knocks the rider off.
    fn bounds(&self) -> ([f32; 2], [f32; 2]) {
        let mut lo = [self.rider.p[0], self.rider.p[2]];
        let mut hi = lo;
        let pts = self.coins.iter().chain(&self.bags).map(|m| m.p).chain(self.exit);
        for p in pts {
            lo = [lo[0].min(p[0]), lo[1].min(p[2])];
            hi = [hi[0].max(p[0]), hi[1].max(p[2])];
        }
        // A tight turn can cross the bounding box even in the middle of
        // a dense group. Allow one contact radius to round its edge.
        (lo.map(|x| x - BAG_CONTACT), hi.map(|x| x + BAG_CONTACT))
    }
}

/// The planner's answer for this frame.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Steer {
    /// The yaw to hold the stick at.
    pub yaw: i16,
    /// The exit tour was planned (the supply covers what is owed).
    pub tour: bool,
    /// Pickups the chosen arc expects within the horizon.
    pub picks: usize,
}

/// Predicted positions of `motes` for frames `0..=n`.
fn predict(motes: &[Mote], floor: &Ground, n: usize) -> Vec<Vec<Mote>> {
    let mut frames = Vec::with_capacity(n + 1);
    let mut cur = motes.to_vec();
    frames.push(cur.clone());
    for _ in 0..n {
        for m in &mut cur {
            m.step(floor);
        }
        frames.push(cur.clone());
    }
    frames
}

/// Distance from `p` to segment `a`-`b` (x, z).
fn seg_dist(p: [f32; 2], a: [f32; 2], b: [f32; 2]) -> f32 {
    let (dx, dz) = (b[0] - a[0], b[1] - a[1]);
    let l2 = dx * dx + dz * dz;
    let t = if l2 < 1.0 { 0.0 } else { (((p[0] - a[0]) * dx + (p[1] - a[1]) * dz) / l2).clamp(0.0, 1.0) };
    (p[0] - a[0] - t * dx).hypot(p[1] - a[1] - t * dz)
}

fn d2(a: [f32; 2], b: [f32; 2]) -> f32 {
    (a[0] - b[0]).hypot(a[1] - b[1])
}

/// Extra path length to pass within [`PASS`] of `p` between `a` and `b`.
fn insertion(p: [f32; 2], a: [f32; 2], b: [f32; 2]) -> f32 {
    let off = seg_dist(p, a, b);
    if off <= PASS {
        return 0.0;
    }
    // Aim at the near side of its pickup disc.
    let k = (off - PASS) / off;
    (d2(a, p) + d2(p, b) - d2(a, b)) * k
}

/// Cheapest-insertion open path `start -> k of pts -> end`: the order of the
/// chosen points and the path's length. Points the path already passes
/// within [`PASS`] of cost nothing, so a line of coins is one leg.
pub fn tour(start: [f32; 2], end: [f32; 2], pts: &[[f32; 2]], k: usize) -> (Vec<usize>, f32) {
    let mut path: Vec<usize> = Vec::new();
    let mut used = vec![false; pts.len()];
    let mut len = d2(start, end);
    let node = |path: &[usize], i: usize| -> [f32; 2] {
        if i == 0 {
            start
        } else if i > path.len() {
            end
        } else {
            pts[path[i - 1]]
        }
    };
    for _ in 0..k.min(pts.len()) {
        let mut best: Option<(f32, usize, usize)> = None;
        for (c, &p) in pts.iter().enumerate() {
            if used[c] {
                continue;
            }
            for e in 0..=path.len() {
                let cost = insertion(p, node(&path, e), node(&path, e + 1));
                if best.is_none_or(|b| cost < b.0) {
                    best = Some((cost, c, e));
                }
            }
        }
        let Some((cost, c, e)) = best else { break };
        used[c] = true;
        if cost > 0.0 {
            // Free coins ride on an existing leg: they are not waypoints.
            path.insert(e, c);
            len += cost;
        }
    }
    (path, len)
}

/// Frames to turn onto the bearing of `to` from `r`, beyond the straight run.
fn turn_frames(r: &Rider, to: [f32; 2]) -> f32 {
    let (dx, dz) = (to[0] - r.p[0], to[1] - r.p[2]);
    if dx.hypot(dz) < 1.0 {
        return 0.0;
    }
    let bearing = dx.atan2(dz);
    let a = (r.yaw as i16) as f32 * TAU / 65536.0;
    let mut da = (bearing - a).rem_euclid(TAU);
    if da > TAU / 2.0 {
        da = TAU - da;
    }
    let hole = shell_kin::in_turn_hole([r.p[0], r.p[2]], r.yaw as i16, r.v, to, PASS);
    0.5 * da / OMEGA + if hole { 0.75 * TAU / OMEGA } else { 0.0 }
}

/// A second horizon covers a full turn (32 frames) plus the departure.
/// Keep the same three independent rate choices. Hold the middle arc
/// longer, then open the last arc as the shell accelerates. Only commit
/// to the north leg when the rollout itself has banked enough pickups.
struct Spiral {
    via: [f32; 2],
    exit: [f32; 3],
}

impl Spiral {
    fn new(scene: &Scene, via: [f32; 2]) -> Option<Self> {
        if scene.rider.air || scene.need == 0 || scene.coins.len() < scene.need {
            return None;
        }
        Some(Self { via, exit: scene.exit? })
    }

    /// Coin-equivalents per forecast frame. The SL waypoint is at
    /// (-2000, -4400). Pay for staying on its east approach from 65c,
    /// then charge for every frame west of -2700 from 75c. Measure the
    /// projected quota here, so crossing a threshold mid-arc counts.
    fn approach(&self, r: &Rider, left: usize) -> f32 {
        if left > 28 {
            return 0.0;
        }
        let [x, z] = self.via;
        let west = x - r.p[0];
        let drift = if left <= 18 { ((west - 700.0) / 400.0).max(0.0) } else { 0.0 };
        let to_red = (self.exit[0] - x, self.exit[2] - z);
        let ahead = west * to_red.0 + (z - r.p[2]) * to_red.1 > 0.0;
        let target = if ahead && left > 5 { self.via } else { [self.exit[0], self.exit[2]] };
        let (dx, dz) = (target[0] - r.p[0], target[1] - r.p[2]);
        let dir = r.dir();
        let alignment = (dx * dir[0] + dz * dir[1]) / dx.hypot(dz).max(1.0);
        let east = ((700.0 - west) / 200.0).clamp(0.0, 1.0);
        (east * alignment.max(0.0) - drift) / SEG as f32
    }

    /// Value only untaken, reachable supply on the onward leg. An
    /// uncollected coin is worth less than a forecast pickup, and the
    /// total credit cannot exceed the number of yellows still owed.
    fn onward(&self, r: &Rolled, coins: &[Mote], left: usize, reach: impl Fn(&Mote) -> bool) -> f32 {
        let from = [r.end.p[0], r.end.p[2]];
        let red = [self.exit[0], self.exit[2]];
        let mut supply = 0.0_f32;
        for (i, m) in coins.iter().enumerate() {
            if !reach(m) || r.picks.iter().any(|p| p.0 == i) {
                continue;
            }
            let p = [m.p[0], m.p[2]];
            let off = seg_dist(p, from, red);
            supply += (2.0 - off / PASS).clamp(0.0, 1.0);
        }
        0.5 * supply.min(left as f32)
    }

    fn rate(&self, rates: [i32; SEGS], t: usize, r: &Rider, left: usize) -> i32 {
        // Shorter control arcs at the handoff allow a correction before
        // the last few pickups. Keep the full 48-frame lookahead.
        let scale = if left <= TOUR_MAX_NEED { 2 } else { 1 };
        let t = t * scale;
        if t < SEG {
            return rates[0];
        }
        if t < HORIZON {
            return rates[1];
        }
        if t < HORIZON + SEG {
            return rates[2];
        }
        if left > 2 * SEG {
            return rates[2] / 2;
        }
        // Once through the waypoint, never turn back to it. At 88c
        // the five remaining yellows can be gathered on the red leg.
        let [x, z] = self.via;
        let (dx, dz) = (x - r.p[0], z - r.p[2]);
        let ahead = dx * (self.exit[0] - x) + dz * (self.exit[2] - z) > 0.0;
        let (dx, dz) = if left > 5 && ahead && dx.hypot(dz) > shell_kin::r_min(r.v) {
            (dx, dz)
        } else {
            (self.exit[0] - r.p[0], self.exit[2] - r.p[2])
        };
        let target = (dx.atan2(dz) * 65536.0 / TAU) as i32;
        ((target - r.yaw) as i16 as i32).clamp(-TURN_RATE, TURN_RATE)
    }
}

struct Rolled {
    end: Rider,
    /// Coin index and frame of each pickup.
    picks: Vec<(usize, usize)>,
    bag_score: f32,
    pick_score: f32,
    /// First frame within reach of the exit, with the coins taken by then.
    exit_at: Option<(usize, usize)>,
    /// First frame in a hazard's reach.
    crash: Option<usize>,
    /// Frames spent outside the scene's known ground.
    astray: usize,
}

fn rollout(scene: &Scene, coins: &[Vec<Mote>], bags: &[Vec<Mote>], mut rate: impl FnMut(usize, &Rider, usize) -> i32) -> Rolled {
    let mut r = scene.rider;
    let mut taken = vec![false; scene.coins.len()];
    let mut hit = vec![false; scene.bags.len()];
    let mut out = Rolled { end: r, picks: Vec::new(), bag_score: 0.0, pick_score: 0.0, exit_at: None, crash: None, astray: 0 };
    let mut busy = 0u32;
    let mut w = 1.0f32;
    let (lo, hi) = scene.bounds();
    for t in 1..coins.len() {
        r.step(rate(t - 1, &r, scene.need.saturating_sub(out.picks.len())), &scene.floor);
        w *= DISCOUNT;
        if let Some(i) = (0..taken.len()).find(|&i| !taken[i] && touches(&r, &scene.floor, &coins[t][i], COIN_CONTACT, COIN_HEIGHT)) {
            taken[i] = true;
            out.picks.push((i, t));
            out.pick_score += w;
        }
        // A struck bag holds the bounce slot until it bursts.
        if busy > 0 {
            busy -= 1;
        } else if let Some(i) = (0..hit.len()).find(|&i| !hit[i] && touches(&r, &scene.floor, &bags[t][i], BAG_CONTACT, shell_kin::BAG_HEIGHT)) {
            hit[i] = true;
            busy = 2;
            out.bag_score += w;
        }
        if r.p[0] < lo[0] || r.p[0] > hi[0] || r.p[2] < lo[1] || r.p[2] > hi[1] {
            out.astray += 1;
        }
        if out.crash.is_none() && scene.hazards.iter().any(|(p, reach)| hd(r.p, *p) <= reach + HAZARD_MARGIN && (p[1] - r.p[1]).abs() <= 2.0 * MARIO_HEIGHT) {
            out.crash = Some(t);
        }
        if let Some(exit) = scene.exit
            && out.exit_at.is_none()
            && hd(r.p, exit) <= COIN_CONTACT - MARGIN
            && exit[1] < r.p[1] + MARIO_HEIGHT
            && exit[1] + COIN_HEIGHT > r.p[1]
        {
            out.exit_at = Some((t, out.picks.len()));
        }
    }
    out.end = r;
    out
}

/// What lies ahead of a candidate's end, in coin-equivalents: the kernel
/// density of untaken coins around a point [`DENSITY_LEAD`] frames on, less
/// a pull towards the [`PULL_COINS`] nearest ones (so a sweep that has
/// emptied its surroundings turns back to the rest instead of drifting).
fn density(end: &Rider, coins: &[Mote], taken: &[(usize, usize)]) -> f32 {
    let d = end.dir();
    let lead = end.v * DENSITY_LEAD;
    let q = [end.p[0] + d[0] * lead, end.p[2] + d[1] * lead];
    let mut dist: Vec<f32> = coins
        .iter()
        .enumerate()
        .filter(|(i, m)| m.wait <= 12 && !taken.iter().any(|t| t.0 == *i))
        .map(|(_, m)| d2(q, [m.p[0], m.p[2]]))
        .collect();
    let kernel: f32 = dist.iter().map(|d| (1.0 - d / DENSITY_RADIUS).max(0.0)).sum();
    if dist.is_empty() {
        return 0.0;
    }
    dist.sort_by(f32::total_cmp);
    let near = &dist[..dist.len().min(PULL_COINS)];
    let mean = near.iter().sum::<f32>() / near.len() as f32;
    DENSITY_WEIGHT * kernel - PULL_WEIGHT * mean / MAX_SPEED
}

/// The model's forecast for a given yaw-rate sequence (one a frame):
/// the pickups it expects (coin index, frame) and where the rider ends. For audits against the
/// real game.
pub fn forecast(scene: &Scene, rates: &[i32]) -> (Vec<(usize, usize)>, [f32; 3]) {
    let coins = predict(&scene.coins, &scene.floor, rates.len());
    let bags = predict(&scene.bags, &scene.floor, rates.len());
    let r = rollout(scene, &coins, &bags, |t, _, _| rates[t]);
    (r.picks, r.end.p)
}

/// The stick yaw for this frame, or `None` with nothing to plan for.
pub fn steer(scene: &Scene) -> Option<Steer> {
    steer_via(scene, None)
}

/// An optional xz waypoint opens a longer turn through a dense cloud.
pub(super) fn steer_via(scene: &Scene, via: Option<[f32; 2]>) -> Option<Steer> {
    if scene.coins.is_empty() && scene.bags.is_empty() && scene.exit.is_none() {
        return None;
    }
    let spiral = via.and_then(|p| Spiral::new(scene, p));
    let horizon = if spiral.is_some() { 2 * HORIZON } else { HORIZON };
    let coins = predict(&scene.coins, &scene.floor, horizon);
    let bags = predict(&scene.bags, &scene.floor, horizon);
    let last = &coins[horizon];
    // Coins a ground pass can take soon: the supply the exit tour may count on.
    let reach = |m: &Mote| m.wait <= 12 && (m.grounded || (m.p[1] - scene.floor.y(m.p[0], m.p[2])).abs() <= MARIO_HEIGHT - 20.0);
    let supply = last.iter().filter(|m| reach(m)).count();
    let touring = scene.exit.is_some() && scene.need <= TOUR_MAX_NEED && supply >= scene.need;

    // Use sustained turns through a group. Once the bags thin out,
    // correct sooner, keeping the same horizon and 125 candidate arcs.
    let cuts = if scene.bags.len() >= STACK_MIN { [SEG, 2 * SEG] } else { [SEG / 2, SEG + SEG / 2] };
    // As loose supply grows, trade burst credit for an arc that leaves
    // more of the falling coins within reach on the next pass.
    let bag_value = if scene.coins.len() < scene.need { scene.bag_value } else { scene.bag_value * 0.5 };
    // Once the rider can cross the cloud in a half-turn, replenish
    // from the remaining bags before they disperse beyond reach.
    let refill = scene.bags.len() >= STACK_MIN && scene.bag_value == 0.0
        && scene.need > HORIZON / 2 && scene.rider.v * std::f32::consts::PI / OMEGA >= DENSITY_RADIUS;
    let weight = if scene.need > TOUR_MAX_NEED && scene.bag_value == 0.0 { 2.0 } else { 1.0 };
    let mut best: Option<(f32, [i32; SEGS], usize)> = None;
    for a in RATES {
        for b in RATES {
            for c in RATES {
                let rates = [a, b, c];
                let mut approach = 0.0;
                let r = rollout(scene, &coins, &bags, |t, rider, left| match &spiral {
                    Some(plan) => {
                        approach += plan.approach(rider, left);
                        plan.rate(rates, t, rider, left)
                    }
                    None => rates[usize::from(t >= cuts[0]) + usize::from(t >= cuts[1])],
                });
                // A knock off the shell ends the sweep: later is less bad
                // only so that an escape is still ranked when all arcs crash.
                let crash = r.crash.map_or(0.0, |t| CRASH_COST * (2.0 - t as f32 / horizon as f32));
                let score = match (touring, scene.exit) {
                    (true, Some(exit)) => {
                        let got = r.picks.len();
                        if let Some((t, n)) = r.exit_at {
                            // Reaching the exit short of coins, or with one too many, loses.
                            if n == scene.need { -(t as f32) } else { continue }
                        } else if got > scene.need {
                            continue;
                        } else {
                            let owed = scene.need - got;
                            let pts: Vec<[f32; 2]> = last
                                .iter()
                                .enumerate()
                                .filter(|(i, m)| reach(m) && !r.picks.iter().any(|p| p.0 == *i))
                                .map(|(_, m)| [m.p[0], m.p[2]])
                                .collect();
                            if pts.len() < owed {
                                continue;
                            }
                            let from = [r.end.p[0], r.end.p[2]];
                            let (path, len) = tour(from, [exit[0], exit[2]], &pts, owed);
                            let first = path.first().map_or([exit[0], exit[2]], |&i| pts[i]);
                            let v = (r.end.v + MAX_SPEED) * 0.5;
                            // A future disc crossing is less certain than a pickup
                            // inside the rollout. Budget one steering segment per
                            // speculative pickup, even on a straight return.
                            let reserve = owed as f32 * SEG as f32;
                            let corridor = spiral.as_ref().map_or(0.0, |plan| {
                                approach + plan.onward(&r, last, owed, reach)
                            });
                            -(horizon as f32 + reserve + (len - PASS).max(0.0) / v + turn_frames(&r.end, first))
                                + corridor
                        }
                    }
                    _ => {
                        if r.picks.len() > scene.need {
                            continue;
                        }
                        // A pure 0.97 discount values the last pickup at
                        // only 0.23. Give a sustained sweep credit over
                        // both horizons, retaining a bias to early gains.
                        let capped = if spiral.is_some() {
                            (r.pick_score + r.picks.len() as f32) * 0.5
                        } else {
                            r.pick_score
                        };
                        let return_cost = if r.exit_at.is_some_and(|(_, n)| n != scene.need) { CRASH_COST } else { 0.0 };
                        // Within two horizons of the quota, gradually pay
                        // one pickup per segment of progress toward the exit.
                        // The funnel term strengthens this once need drops
                        // below FUNNEL_MAX_NEED so the last coins sweep
                        // into the exit rather than away from it.
                        let home = scene.exit.map_or(0.0, |exit| {
                            let left = scene.need - r.picks.len();
                            let ramp = (1.0 - left as f32 / (2 * HORIZON) as f32).max(0.0);
                            let funnel = (1.0 - left as f32 / FUNNEL_MAX_NEED as f32).max(0.0);
                            let approach = (hd(scene.rider.p, exit) - hd(r.end.p, exit))
                                / (MAX_SPEED * SEG as f32);
                            let gain = if funnel > 0.0 {
                                projected_exit_at_speed(scene.rider.p, scene.rider.yaw as i16, scene.rider.v, exit)
                                    - projected_exit_at_speed(r.end.p, r.end.yaw as i16, r.end.v, exit)
                            } else {
                                0.0
                            };
                            let urgency = if left <= 3 { 1.5 } else { 1.0 };
                            ramp * approach + urgency * funnel * gain / SEG as f32
                        });
                        let more = if refill {
                            let proximity = bags[horizon].iter()
                                .map(|m| (1.0 - hd(m.p, r.end.p) / DENSITY_RADIUS).max(0.0)).sum::<f32>();
                            // Five drops per contact, discounted by one
                            // for the risk of scattering beyond the turn.
                            proximity + 4.0 * r.bag_score
                        } else { 0.0 };
                        let left = scene.need - r.picks.len();
                        let supply = match &spiral {
                            Some(plan) if left <= 28 => {
                                // Fade out the radial pull as the quota approaches.
                                let radial = (left as f32 / 28.0).min(1.0);
                                approach + plan.onward(&r, last, left, reach)
                                    + radial * weight * density(&r.end, last, &r.picks)
                            }
                            _ => weight * density(&r.end, last, &r.picks),
                        };
                        capped + more + home + bag_value * r.bag_score + supply - return_cost
                    }
                };
                let score = score - crash - ASTRAY_COST * r.astray as f32;
                if best.is_none_or(|b| score > b.0) {
                    best = Some((score, rates, r.picks.len()));
                }
            }
        }
    }
    let (_, rates, picks) = best.or_else(|| {
        // Every arc overshoots the count: head for the exit regardless.
        let exit = scene.exit?;
        let (dx, dz) = (exit[0] - scene.rider.p[0], exit[2] - scene.rider.p[2]);
        let want = (dx.atan2(dz) * 65536.0 / TAU) as i32;
        let turn = ((want - scene.rider.yaw) as i16 as i32).clamp(-TURN_RATE, TURN_RATE);
        Some((0.0, [turn; SEGS], 0))
    })?;
    Some(Steer { yaw: (scene.rider.yaw + rates[0]) as i16, tour: touring, picks })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn coin(x: f32, z: f32) -> Mote {
        Mote { p: [x, 0.0, z], v: [0.0; 3], wait: 0, grounded: true }
    }

    fn scene(v: f32, coins: Vec<Mote>) -> Scene {
        Scene {
            rider: Rider { p: [0.0; 3], yaw: 0, v, vy: 0.0, air: false },
            floor: Ground::new([0.0; 3], 0.0, [0.0, 1.0, 0.0], vec![]),
            coins,
            bags: vec![],
            need: 100,
            exit: None,
            bag_value: 0.0,
            hazards: vec![],
        }
    }

    #[test]
    fn tour_rides_a_line_of_coins_as_one_leg() {
        let pts: Vec<[f32; 2]> = (1..=5).map(|i| [0.0, 200.0 * i as f32]).chain([[900.0, 500.0]]).collect();
        let (path, len) = tour([0.0, 0.0], [0.0, 1200.0], &pts, 5);
        assert!(path.is_empty(), "the five on the line cost nothing: {path:?}");
        assert_eq!(len, 1200.0);
        let (path, len) = tour([0.0, 0.0], [0.0, 1200.0], &pts, 6);
        assert_eq!(path, vec![5]);
        assert!(len > 1200.0 && len < 1200.0 + 2.0 * 900.0);
    }

    #[test]
    fn spiral_forecasts_second_pass_and_respects_quota() {
        let mut sc = scene(50.0, (0..14).map(|i| coin(0.0, 1650.0 + i as f32 * 55.0)).collect());
        sc.exit = Some([0.0, 0.0, 3900.0]);
        sc.need = 14;
        let via = [0.0, 2300.0];
        assert!(forecast(&sc, &[0; HORIZON]).0.is_empty());
        let s = steer_via(&sc, Some(via)).unwrap();
        assert_eq!(s.yaw, 0);
        assert_eq!(s.picks, 14);
        sc.need = TOUR_MAX_NEED;
        assert!(steer_via(&sc, Some(via)).unwrap().tour);
        assert!(steer(&sc).unwrap().tour);
        sc.need = 0;
        assert!(Spiral::new(&sc, via).is_none());
        sc.need = 15;
        assert!(Spiral::new(&sc, via).is_none());
    }

    #[test]
    fn northbound_turn_rewards_heading_and_charges_late_west_drift() {
        let plan = Spiral { via: [-2000., -4400.], exit: [-529., 1050., -5329.] };
        let mut rider = scene(55., vec![]).rider;
        rider.p = [-2400., 1100., -3800.];
        rider.yaw = 0x6800;
        assert_eq!(plan.approach(&rider, 29), 0.);
        assert!(plan.approach(&rider, 28) > 0.);
        rider.yaw -= 0x8000;
        assert_eq!(plan.approach(&rider, 18), 0.);
        rider.p[0] = -3100.;
        assert_eq!(plan.approach(&rider, 19), 0.);
        assert!(plan.approach(&rider, 18) < 0.);
    }

    #[test]
    fn onward_supply_excludes_taken_off_path_and_unreachable_coins() {
        let plan = Spiral { via: [0., 0.], exit: [0., 0., 2000.] };
        let sc = scene(50., vec![coin(0., 400.), coin(0., 500.), coin(900., 500.), coin(0., 700.)]);
        let mut r = rollout(&sc, &[], &[], |_, _, _| 0);
        r.picks.push((0, 1));
        assert_eq!(plan.onward(&r, &sc.coins, 5, |m| m.p[2] < 600.), 0.5);
        assert_eq!(plan.onward(&r, &sc.coins, 1, |_| true), 0.5);
        assert_eq!(plan.onward(&r, &sc.coins, 0, |_| true), 0.);
    }

    #[test]
    fn spiral_opens_towards_waypoint_then_live_red() {
        let plan = Spiral { via: [-400., 900.], exit: [800., 0., 2500.] };
        let mut r = scene(55., vec![]).rider;
        let rates = [TURN_RATE, 0, -TURN_RATE];
        let t = 2 * HORIZON - 1;
        assert_eq!(plan.rate(rates, t, &r, 17), -TURN_RATE / 2);
        assert_eq!(plan.rate(rates, t, &r, 9), -TURN_RATE);
        assert_eq!(plan.rate(rates, t, &r, 5), TURN_RATE);
        r.p = [0., 0., 1400.];
        assert_eq!(plan.rate(rates, t, &r, 9), TURN_RATE);
    }

    #[test]
    fn steers_into_the_denser_side() {
        let right: Vec<Mote> = (0..6).map(|i| coin(500.0 + 60.0 * i as f32, 700.0)).collect();
        let s = steer(&scene(40.0, right)).unwrap();
        assert!(s.yaw > 0, "coins to +x need a turn to +yaw: {s:?}");
        let left: Vec<Mote> = (0..6).map(|i| coin(-500.0 - 60.0 * i as f32, 700.0)).collect();
        assert!(steer(&scene(40.0, left)).unwrap().yaw < 0);
    }

    #[test]
    fn one_coin_a_frame_and_no_intangible_pickups() {
        let mut stack: Vec<Mote> = (0..4).map(|_| coin(0.0, 200.0)).collect();
        stack[3].wait = 200;
        let sc = scene(30.0, stack);
        let coins = predict(&sc.coins, &sc.floor, HORIZON);
        let r = rollout(&sc, &coins, &vec![Vec::new(); HORIZON + 1], |_, _, _| 0);
        let frames: Vec<usize> = r.picks.iter().map(|p| p.1).collect();
        assert_eq!(r.picks.len(), 3, "the fresh coin stays: {frames:?}");
        assert!(frames.windows(2).all(|w| w[1] == w[0] + 1), "{frames:?}");
    }

    #[test]
    fn tour_never_takes_one_coin_too_many() {
        // Two coins owed, a third dead ahead on the way to the exit.
        let coins = vec![coin(0.0, 300.0), coin(0.0, 600.0), coin(0.0, 900.0)];
        let mut sc = scene(60.0, coins);
        sc.need = 2;
        sc.exit = Some([0.0, 40.0, 2400.0]);
        let s = steer(&sc).unwrap();
        assert!(s.tour);
        assert!(s.picks <= 2, "{s:?}");
    }

    #[test]
    fn steers_round_a_hazard() {
        // Coins dead ahead behind a damage hitbox: take them from the side.
        let coins: Vec<Mote> = (0..6).map(|i| coin(0.0, 900.0 + 60.0 * i as f32)).collect();
        let mut sc = scene(40.0, coins);
        assert_eq!(steer(&sc).unwrap().yaw, 0, "nothing in the way: straight on");
        sc.hazards = vec![([0.0, 0.0, 420.0], 157.0)];
        assert_ne!(steer(&sc).unwrap().yaw, 0);
    }

    #[test]
    fn cloud_counts_distinct_tangible_landings_with_horizontal_drift() {
        let falling = Mote { p: [0.0, 300.0, 0.0], v: [0.0, -15.0, 0.0], wait: 5, grounded: false };
        let mut sc = scene(24.0, vec![falling; CLOUD_MIN]);
        assert!(sc.landing_cloud());
        sc.coins[0].wait = SEG as u16 + 1;
        assert!(!sc.landing_cloud());
        sc.coins[0] = Mote { v: [0.0, 15.0, 0.0], ..falling };
        assert!(!sc.landing_cloud());
        sc.coins[0] = Mote { p: [DENSITY_RADIUS - 20.0, 300.0, 0.0], v: [10.0, -15.0, 0.0], ..falling };
        assert!(!sc.landing_cloud());
    }

    #[test]
    fn exit_funnel_strengthens_approach_weight() {
        let old_ramp = |left: usize| (1.0 - left as f32 / (2 * HORIZON) as f32).max(0.0);
        let new_weight = |left: usize| {
            let ramp = old_ramp(left);
            let funnel = (1.0 - left as f32 / FUNNEL_MAX_NEED as f32).max(0.0);
            ramp + funnel
        };
        assert_eq!(new_weight(30), old_ramp(30));
        assert_eq!(new_weight(FUNNEL_MAX_NEED), old_ramp(FUNNEL_MAX_NEED));
        assert!(new_weight(15) > old_ramp(15));
        assert!(new_weight(10) > old_ramp(10));
        assert!(new_weight(TOUR_MAX_NEED + 1) > 1.0);
    }

    #[test]
    fn exit_funnel_home_exceeds_one_pickup_near_tour() {
        // The combined ramp+funnel weight near the tour boundary is
        // strong enough that one segment of exit progress outweighs a
        // single discounted coin pickup (0.97^HORIZON ≈ 0.48).
        let coin_at_horizon = DISCOUNT.powi(HORIZON as i32);
        let left = TOUR_MAX_NEED + 1;
        let ramp = (1.0 - left as f32 / (2 * HORIZON) as f32).max(0.0);
        let funnel = (1.0 - left as f32 / FUNNEL_MAX_NEED as f32).max(0.0);
        let home_per_seg = ramp + funnel;
        assert!(
            home_per_seg > coin_at_horizon,
            "one segment of exit progress ({home_per_seg}) must beat a horizon-discounted pickup ({coin_at_horizon})"
        );
    }

    #[test]
    fn falling_coins_land_and_slide() {
        let floor = Ground::new([0.0; 3], 0.0, [0.0, 1.0, 0.0], vec![]);
        let mut m = Mote { p: [0.0, 100.0, 0.0], v: [5.0, 30.0, 0.0], wait: 10, grounded: false };
        for _ in 0..80 {
            m.step(&floor);
        }
        assert!(m.grounded && m.p[1] == 0.0 && m.wait == 0);
        assert_eq!(m.p[0], 400.0);
    }
}

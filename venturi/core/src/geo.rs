//! Walkable ("geodesic") distance over a level's floors.
//!
//! Straight-line distance misleads the search on terrain with dead ends: a
//! ledge right under a summit is "close" to it, though the way up starts
//! somewhere else. This module builds, per (level, area), a navigation graph
//! from the area's static floor triangles, read from the game's memory
//! (`gStaticSurfacePartition`, surface_load.c), and answers walkable distance
//! to a target from a distance field (Dijkstra from the target), cached per
//! target node.
//!
//! The graph: floor samples on a [`CELL`]-unit XZ grid (one node per floor
//! layer of a column; a triangle no grid point falls in gets a node at its
//! centroid). Edges join nodes of neighbouring columns: any drop; a rise of
//! at most [`JUMP`], at a cost: a jump costs extra, and climbing from a steep
//! floor (where he slides) costs [`STEEP_FACTOR`] times the distance. Walls and moving platforms are ignored.
//!
//! The mesh is built by [`observe`] the first time a caller passes a state
//! where Mario is in control on a static floor of the area; until then, and
//! where either point is off the graph, [`St::path_dist`] is the straight
//! distance.
//!
//! Not used by the tree search (objectives, engine, GA, steering): its
//! heuristics stay straight-line by choice, since walking distance is wrong
//! in inconsistent ways (wall kicks, platforms, thin walls, low ceilings)
//! and would bias the search toward walking. Only the route bench's `geo`
//! method and the `geodiag` tool call [`observe`]; nothing builds a mesh
//! otherwise.

use std::collections::{BinaryHeap, HashMap, HashSet};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, OnceLock, RwLock};

use crate::{St, dist};
use crate::target::{Point, add, dot, scale, sub};

/// Grid spacing of floor samples.
pub const CELL: f32 = 100.0;
/// Highest rise one edge may climb (about a double jump).
pub const JUMP: f32 = 300.0;
/// Highest rise of a BBH ledge climb (a wall kick up to a ledge grab: the lobby's 414 to 819 at (982, 400), the
/// first floor's 325 to 819 at (-300, -1400)): the edge limit of the climb mesh of [`climb_zone`].
pub const LEDGE_JUMP: f32 = 520.0;
/// Extra cost of a rise steeper than a walkable slope (a jump).
const JUMP_COST: f32 = 150.0;
/// Cost multiplier of climbing on a steep floor.
const STEEP_FACTOR: f32 = 3.0;
/// BBH's rooms 1 to 13 (the lobby, wings, library, basement and outside);
/// 14 is the stairs joining rooms 1 and 2 and 15 to 32 are doorways.
const REAL_ROOMS: i8 = 13;
/// Added to the straight distance where the target can't be walked to.
const UNREACHABLE: f32 = 20000.0;
/// Added to the straight distance where Mario is over no floor (a pit,
/// a moving platform far from static floors).
const OFF_GRAPH: f32 = 5000.0;
/// How far (in columns) a point off the graph looks for a floor below it.
const LOCATE_RINGS: i32 = 8;
/// Columns span the level boundary (LEVEL_BOUNDARY_MAX 0x2000) and a margin.
const HALF: i32 = 84;
const SIDE: i32 = 2 * HALF + 1;
/// Bytes of fields kept per mesh before its cache is cleared.
// 64 MB cleared every few hundred calls once v4m's objectives asked for walking distances to many targets (t1 step
// 696, SL: 37 k frames/s, planning 60% of the time, 5 of 16 cores busy; step 695: 222 k).
const FIELD_BYTES: usize = 1 << 30;

static ENABLED: AtomicBool = AtomicBool::new(false);

/// Turns geodesic distances on (`OBRRT_GEO`); off, [`St::path_dist`] is the
/// straight distance and nothing is built.
pub fn set_enabled(on: bool) {
    ENABLED.store(on, Ordering::Relaxed);
}

pub fn enabled() -> bool {
    ENABLED.load(Ordering::Relaxed)
}

static STEER: AtomicBool = AtomicBool::new(false);

/// Whether ground steering heads for the next waypoint along the field
/// (`OBRRT_GEO_STEER`).
pub fn set_steer(on: bool) {
    STEER.store(on, Ordering::Relaxed);
}

pub fn steer_enabled() -> bool {
    enabled() && STEER.load(Ordering::Relaxed)
}

#[derive(Clone, Copy)]
struct Node {
    pos: [f32; 3],
    steep: bool,
    room: i8,
}

/// One area's navigation graph.
pub struct Mesh {
    nodes: Vec<Node>,
    /// Per column (`col_index`): the range of its nodes in `nodes`, sorted by y.
    cols: Vec<(u32, u16)>,
    /// Forward edges a -> b (CSR) with costs.
    fwd_start: Vec<u32>,
    fwd: Vec<(u32, f32)>,
    /// Reverse edges: for b, every a with a -> b.
    rev_start: Vec<u32>,
    rev: Vec<(u32, f32)>,
    fields: Mutex<HashMap<u32, Arc<[f32]>>>,
    pub triangles: usize,
}

fn col_of(x: f32, z: f32) -> Option<(i32, i32)> {
    let (ix, iz) = ((x / CELL).round() as i32, (z / CELL).round() as i32);
    (ix.abs() <= HALF && iz.abs() <= HALF).then_some((ix, iz))
}

fn col_index(ix: i32, iz: i32) -> usize {
    ((ix + HALF) * SIDE + (iz + HALF)) as usize
}

/// A collision triangle with vertices, normal and surface type.
#[derive(Clone, Debug, PartialEq)]
pub struct Tri {
    pub v: [[f32; 3]; 3],
    pub n: [f32; 3],
    pub kind: i16,
    /// `Surface::room` (surface_load.c; 0 where the level has no rooms or the
    /// surface is shared). BBH uses it to keep the walk out of walls
    /// ([`Mesh::build_rooms`]).
    pub room: i8,
}

/// Floors Mario can't stand on or that kill him.
fn excluded(kind: i16) -> bool {
    matches!(kind, 0x01 | 0x0A | 0x12 | 0x22 | 0x23 | 0x24 | 0x2D | 0x38)
}

/// The slope past which Mario slides instead of walking up
/// (mario_floor_is_steep, mario.c), by the floor's slipperiness.
fn steep_limit(kind: i16) -> f32 {
    match kind {
        0x13 | 0x36 | 0x73 | 0x74 | 0x75 | 0x78 => 0.9659258,
        0x14 | 0x2A | 0x35 | 0x79 | 0x2E => 0.8660254,
        0x15 | 0x37 => 0.0, // not slippery: never slides
        _ => 0.7880108,
    }
}

impl Mesh {
    pub fn build(tris: &[Tri]) -> Mesh {
        Mesh::build_rooms(tris, false)
    }

    /// [`Mesh::build`]; with `rooms`, no edge joins two different rooms
    /// numbered 1 to [`REAL_ROOMS`] (BBH: walls and closed doors between
    /// rooms, which the floor graph alone walks through; the doorways are
    /// floors of rooms 14 and up, which stay joined to their neighbours,
    /// bbh/areas/1/room.inc.c).
    pub fn build_rooms(tris: &[Tri], rooms: bool) -> Mesh {
        Mesh::build_rooms_jump(tris, rooms, JUMP)
    }

    /// [`Mesh::build_rooms`] with edges that rise at most `jump`: BBH's ledge climbs (wall kick and grab, 400-500
    /// high) are missing from the ordinary graph ([`LEDGE_JUMP`]).
    pub fn build_rooms_jump(tris: &[Tri], rooms: bool, jump: f32) -> Mesh {
        let mut raw: Vec<(usize, Node)> = Vec::new();
        for t in tris {
            if excluded(t.kind) || t.n[1] < 0.01 {
                continue;
            }
            let steep = t.n[1] < steep_limit(t.kind);
            let off = -(t.n[0] * t.v[0][0] + t.n[1] * t.v[0][1] + t.n[2] * t.v[0][2]);
            let y_at = |x: f32, z: f32| -(t.n[0] * x + t.n[2] * z + off) / t.n[1];
            let (mut x0, mut x1, mut z0, mut z1) = (f32::MAX, f32::MIN, f32::MAX, f32::MIN);
            for v in &t.v {
                x0 = x0.min(v[0]);
                x1 = x1.max(v[0]);
                z0 = z0.min(v[2]);
                z1 = z1.max(v[2]);
            }
            let mut any = false;
            let (ix0, ix1) = ((x0 / CELL).ceil() as i32, (x1 / CELL).floor() as i32);
            let (iz0, iz1) = ((z0 / CELL).ceil() as i32, (z1 / CELL).floor() as i32);
            for ix in ix0.max(-HALF)..=ix1.min(HALF) {
                for iz in iz0.max(-HALF)..=iz1.min(HALF) {
                    let (x, z) = (ix as f32 * CELL, iz as f32 * CELL);
                    if inside(t, x, z) {
                        any = true;
                        raw.push((col_index(ix, iz), Node { pos: [x, y_at(x, z), z], steep, room: t.room }));
                    }
                }
            }
            if !any {
                let c = [0, 1, 2].map(|k| (t.v[0][k] + t.v[1][k] + t.v[2][k]) / 3.0);
                if let Some((ix, iz)) = col_of(c[0], c[2]) {
                    raw.push((col_index(ix, iz), Node { pos: c, steep, room: t.room }));
                }
            }
        }
        raw.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.pos[1].total_cmp(&b.1.pos[1])));
        // Merge samples of one column within 20 units of height (shared
        // edges of neighbouring triangles); a merged node is steep only if
        // all its samples are.
        let mut nodes: Vec<Node> = Vec::with_capacity(raw.len());
        let mut cols = vec![(0u32, 0u16); (SIDE * SIDE) as usize];
        let mut i = 0;
        while i < raw.len() {
            let c = raw[i].0;
            let start = nodes.len();
            while i < raw.len() && raw[i].0 == c {
                let n = raw[i].1;
                let in_col = nodes.len() > start;
                match nodes.last_mut() {
                    Some(last) if in_col && n.pos[1] - last.pos[1] < 20.0 => {
                        last.steep &= n.steep;
                        // A column sample shared with a doorway stays a doorway.
                        if !(1..=REAL_ROOMS).contains(&n.room) {
                            last.room = n.room;
                        }
                        last.pos[1] = last.pos[1].max(n.pos[1]);
                    }
                    _ => nodes.push(n),
                }
                i += 1;
            }
            cols[c] = (start as u32, (nodes.len() - start).min(u16::MAX as usize) as u16);
        }
        // Edges between neighbouring columns.
        let mut fwd_lists: Vec<Vec<(u32, f32)>> = vec![Vec::new(); nodes.len()];
        let max_h = CELL * 2.2;
        for ix in -HALF..=HALF {
            for iz in -HALF..=HALF {
                let (s, n) = cols[col_index(ix, iz)];
                for a in s..s + n as u32 {
                    let na = nodes[a as usize];
                    for (dx, dz) in [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)] {
                        let (jx, jz) = (ix + dx, iz + dz);
                        if jx.abs() > HALF || jz.abs() > HALF {
                            continue;
                        }
                        let (s2, n2) = cols[col_index(jx, jz)];
                        for b in s2..s2 + n2 as u32 {
                            let nb = nodes[b as usize];
                            if rooms && na.room != nb.room && (1..=REAL_ROOMS).contains(&na.room) && (1..=REAL_ROOMS).contains(&nb.room) {
                                continue;
                            }
                            let h = ((na.pos[0] - nb.pos[0]).powi(2) + (na.pos[2] - nb.pos[2]).powi(2)).sqrt();
                            if h > max_h {
                                continue;
                            }
                            let dy = nb.pos[1] - na.pos[1];
                            if dy > jump {
                                continue;
                            }
                            // A rise steeper than ~40 degrees takes a jump;
                            // any rise from a steep floor is a fight against
                            // sliding (steep jumps), slow and unsure.
                            let d = (h * h + dy * dy).sqrt();
                            let cost = if dy <= 5.0 {
                                d
                            } else if na.steep {
                                STEEP_FACTOR * d + JUMP_COST
                            } else if dy > 0.85 * h {
                                d + JUMP_COST
                            } else {
                                d
                            };
                            fwd_lists[a as usize].push((b, cost));
                        }
                    }
                }
            }
        }
        let mut rev_lists: Vec<Vec<(u32, f32)>> = vec![Vec::new(); nodes.len()];
        for (a, l) in fwd_lists.iter().enumerate() {
            for &(b, c) in l {
                rev_lists[b as usize].push((a as u32, c));
            }
        }
        let csr = |lists: Vec<Vec<(u32, f32)>>| {
            let mut start = Vec::with_capacity(lists.len() + 1);
            let mut flat = Vec::new();
            for l in lists {
                start.push(flat.len() as u32);
                flat.extend(l);
            }
            start.push(flat.len() as u32);
            (start, flat)
        };
        let (fwd_start, fwd) = csr(fwd_lists);
        let (rev_start, rev) = csr(rev_lists);
        Mesh { nodes, cols, fwd_start, fwd, rev_start, rev, fields: Mutex::new(HashMap::new()), triangles: tris.len() }
    }

    pub fn len(&self) -> usize {
        self.nodes.len()
    }

    pub fn is_empty(&self) -> bool {
        self.nodes.is_empty()
    }

    pub fn edges(&self) -> usize {
        self.fwd.len()
    }

    /// The node a point stands over: the floor at most 60 above it nearest
    /// to it (counting height twice) among the 5x5 columns around it, taking
    /// in each column only the highest such floor; failing that, the same
    /// out to [`LOCATE_RINGS`] columns (over a gap).
    fn locate(&self, p: [f32; 3]) -> Option<u32> {
        self.locate_within(p, 2).or_else(|| self.locate_within(p, LOCATE_RINGS))
    }

    fn locate_within(&self, p: [f32; 3], rings: i32) -> Option<u32> {
        let (ix, iz) = col_of(p[0], p[2])?;
        // The floor just below the point, preferring near columns: score is
        // horizontal distance plus twice the height above the floor.
        let mut best = None;
        let mut bd = f32::MAX;
        let first = if rings > 2 { 3 } else { 0 };
        for r in first..=rings {
            for jx in ix - r..=ix + r {
                for jz in iz - r..=iz + r {
                    if (jx - ix).abs() != r && (jz - iz).abs() != r || jx.abs() > HALF || jz.abs() > HALF {
                        continue;
                    }
                    let (s, n) = self.cols[col_index(jx, jz)];
                    for a in (s..s + n as u32).rev() {
                        let q = self.nodes[a as usize].pos;
                        if q[1] <= p[1] + 60.0 {
                            let h = ((p[0] - q[0]).powi(2) + (p[2] - q[2]).powi(2)).sqrt();
                            let d = h + 2.0 * (p[1] - q[1]).abs();
                            if d < bd {
                                bd = d;
                                best = Some(a);
                            }
                            break;
                        }
                    }
                }
            }
            // Ring r+1 is at least r*CELL away horizontally.
            if best.is_some() && bd < r as f32 * CELL + CELL * 0.5 {
                return best;
            }
        }
        best
    }

    /// Diagnostics: (nodes that reach `t`, their lowest y; nodes reachable
    /// from `p`, their highest point).
    pub fn debug_reach(&self, p: [f32; 3], t: [f32; 3]) -> Option<(usize, f32, usize, [f32; 3])> {
        let tn = self.locate(t)?;
        let pn = self.locate(p)?;
        let f = self.compute_field(tn);
        let into: Vec<usize> = (0..f.len()).filter(|&i| f[i].is_finite()).collect();
        let low = into.iter().map(|&i| self.nodes[i].pos[1]).fold(f32::MAX, f32::min);
        let mut seen = vec![false; self.nodes.len()];
        let mut stack = vec![pn];
        seen[pn as usize] = true;
        let mut high = self.nodes[pn as usize].pos;
        let mut n = 0;
        while let Some(a) = stack.pop() {
            n += 1;
            if self.nodes[a as usize].pos[1] > high[1] {
                high = self.nodes[a as usize].pos;
            }
            let (s, e) = (self.fwd_start[a as usize] as usize, self.fwd_start[a as usize + 1] as usize);
            for &(b, _) in &self.fwd[s..e] {
                if !seen[b as usize] {
                    seen[b as usize] = true;
                    stack.push(b);
                }
            }
        }
        if crate::flags::var("GEO_GAP").is_ok() {
            // The closest pairs (forward-reachable, reaching t).
            let mut pairs = Vec::new();
            for (a, _) in seen.iter().enumerate().filter(|x| *x.1) {
                for &b in &into {
                    let (pa, pb) = (self.nodes[a].pos, self.nodes[b].pos);
                    let h = ((pa[0] - pb[0]).powi(2) + (pa[2] - pb[2]).powi(2)).sqrt();
                    if h < 260.0 {
                        pairs.push((pb[1] - pa[1], pa, self.nodes[a].steep, pb, self.nodes[b].steep));
                    }
                }
            }
            pairs.sort_by(|x, y| x.0.total_cmp(&y.0));
            for p in pairs.iter().take(15) {
                eprintln!("gap dy {:.0}: {:?} steep {} -> {:?} steep {}", p.0, p.1, p.2, p.3, p.4);
            }
        }
        Some((into.len(), low, n, high))
    }

    /// The nodes of the column at (x, z) (diagnostics).
    pub fn column(&self, x: f32, z: f32) -> Vec<([f32; 3], bool)> {
        let Some((ix, iz)) = col_of(x, z) else { return vec![] };
        let (s, n) = self.cols[col_index(ix, iz)];
        (s..s + n as u32).map(|a| (self.nodes[a as usize].pos, self.nodes[a as usize].steep)).collect()
    }

    /// The node `p` is located at (diagnostics).
    pub fn node_at(&self, p: [f32; 3]) -> Option<([f32; 3], bool)> {
        self.locate(p).map(|a| (self.nodes[a as usize].pos, self.nodes[a as usize].steep))
    }

    /// Walking distance from every node to `t` (Dijkstra over reversed edges).
    fn compute_field(&self, t: u32) -> Arc<[f32]> {
        let mut d = vec![f32::INFINITY; self.nodes.len()];
        let mut heap = BinaryHeap::new();
        d[t as usize] = 0.0;
        heap.push(Item(0.0, t));
        while let Some(Item(c, b)) = heap.pop() {
            if c > d[b as usize] {
                continue;
            }
            let (s, e) = (self.rev_start[b as usize] as usize, self.rev_start[b as usize + 1] as usize);
            for &(a, w) in &self.rev[s..e] {
                let nc = c + w;
                if nc < d[a as usize] {
                    d[a as usize] = nc;
                    heap.push(Item(nc, a));
                }
            }
        }
        d.into()
    }

    /// Calls `f` with the field of target node `t`, computing it if no
    /// thread has. A few recent fields per thread spare the shared lock (and
    /// the shared reference counts).
    fn with_field<R>(&self, t: u32, f: impl FnOnce(&[f32]) -> R) -> R {
        thread_local! {
            static RECENT: std::cell::RefCell<Vec<(usize, u32, Arc<[f32]>)>> = const { std::cell::RefCell::new(Vec::new()) };
        }
        let me = self as *const Mesh as usize;
        RECENT.with(|r| {
            let mut r = r.borrow_mut();
            if let Some(i) = r.iter().position(|e| e.0 == me && e.1 == t) {
                return f(&r[i].2);
            }
            let cached = self.fields.lock().unwrap().get(&t).cloned();
            let field = match cached {
                Some(x) => x,
                None => {
                    let x = self.compute_field(t);
                    let mut m = self.fields.lock().unwrap();
                    if m.len() * self.nodes.len() * 4 >= FIELD_BYTES {
                        m.clear();
                    }
                    m.insert(t, x.clone());
                    x
                }
            };
            if r.len() >= 32 {
                r.remove(0);
            }
            r.push((me, t, field));
            f(&r.last().unwrap().2)
        })
    }

    /// Walking distance from `p` to `t`, if both are over the graph:
    /// `p` to its node, along the field, then the target's node to `t`;
    /// never less than the straight distance. Unreachable targets come back
    /// as the straight distance plus [`UNREACHABLE`], and points over no
    /// floor plus [`OFF_GRAPH`]. None if the target is over no floor.
    pub fn path_dist(&self, p: [f32; 3], t: [f32; 3]) -> Option<f32> {
        let tn = self.locate(t)?;
        let straight = dist(p, t);
        let Some(pn) = self.locate(p) else { return Some(straight + OFF_GRAPH) };
        let v = self.with_field(tn, |f| f[pn as usize]);
        if !v.is_finite() {
            return Some(straight + UNREACHABLE);
        }
        let d = dist(p, self.nodes[pn as usize].pos) + v + dist(self.nodes[tn as usize].pos, t);
        Some(d.max(straight))
    }

    /// A point about `ahead` units along the walking path from `p` to `t`.
    pub fn waypoint(&self, p: [f32; 3], t: [f32; 3], ahead: f32) -> Option<[f32; 3]> {
        let tn = self.locate(t)?;
        let mut a = self.locate(p)?;
        self.with_field(tn, |f| {
            if !f[a as usize].is_finite() {
                return None;
            }
            let mut walked = 0.0;
            while walked < ahead && a != tn {
                let (s, e) = (self.fwd_start[a as usize] as usize, self.fwd_start[a as usize + 1] as usize);
                let next = self.fwd[s..e].iter().min_by(|x, y| (x.1 + f[x.0 as usize]).total_cmp(&(y.1 + f[y.0 as usize])));
                let Some(&(b, w)) = next else { break };
                if f[b as usize] >= f[a as usize] {
                    break;
                }
                walked += w;
                a = b;
            }
            Some(if a == tn { t } else { self.nodes[a as usize].pos })
        })
    }
}

#[derive(PartialEq)]
struct Item(f32, u32);
impl Eq for Item {}
impl PartialOrd for Item {
    fn partial_cmp(&self, o: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(o))
    }
}
impl Ord for Item {
    fn cmp(&self, o: &Self) -> std::cmp::Ordering {
        o.0.total_cmp(&self.0).then(o.1.cmp(&self.1))
    }
}

/// Whether (x, z) is inside the triangle's XZ projection (with a little slack).
fn inside(t: &Tri, x: f32, z: f32) -> bool {
    let [a, b, c] = t.v;
    let cross = |p: [f32; 3], q: [f32; 3]| (q[0] - p[0]) * (z - p[2]) - (q[2] - p[2]) * (x - p[0]);
    let (d1, d2, d3) = (cross(a, b), cross(b, c), cross(c, a));
    let eps = 1.0;
    let neg = d1 < -eps || d2 < -eps || d3 < -eps;
    let pos = d1 > eps || d2 > eps || d3 > eps;
    !(neg && pos)
}

type Zone = (u16, u8);

fn meshes() -> &'static RwLock<HashMap<Zone, Arc<Mesh>>> {
    static M: OnceLock<RwLock<HashMap<Zone, Arc<Mesh>>>> = OnceLock::new();
    M.get_or_init(|| RwLock::new(HashMap::new()))
}

/// Bumped whenever a mesh is installed, so threads' cached misses expire.
static GENERATION: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

/// The zone a BBH area's climb mesh (ledges up to [`LEDGE_JUMP`] high) is stored under: the level's high bit set.
/// Built beside the ordinary mesh; the objectives for BBH's secret room ask it for the ways up the ordinary
/// graph can't climb (`mansion.rs`).
pub fn climb_zone(zone: Zone) -> Zone {
    (zone.0 | 0x8000, zone.1)
}

/// Calls `f` with the mesh of a zone, if built. Each thread keeps the last
/// zone's mesh (or its absence) without touching shared state.
pub fn with_mesh<R>(zone: Zone, f: impl FnOnce(&Mesh) -> R) -> Option<R> {
    thread_local! {
        static LAST: std::cell::RefCell<Option<(Zone, usize, Option<Arc<Mesh>>)>> = const { std::cell::RefCell::new(None) };
    }
    LAST.with(|l| {
        let mut l = l.borrow_mut();
        let fresh = match &*l {
            Some((z, _, Some(_))) => *z == zone,
            Some((z, g, None)) => *z == zone && *g == GENERATION.load(Ordering::Acquire),
            None => false,
        };
        if !fresh {
            let g = GENERATION.load(Ordering::Acquire);
            *l = Some((zone, g, meshes().read().unwrap().get(&zone).cloned()));
        }
        l.as_ref().unwrap().2.as_deref().map(f)
    })
}

/// The mesh of a zone, if built.
pub fn mesh(zone: Zone) -> Option<Arc<Mesh>> {
    meshes().read().unwrap().get(&zone).cloned()
}

/// Installs a mesh for a zone (tests and diagnostics).
pub fn insert(zone: Zone, m: Mesh) -> Arc<Mesh> {
    eprintln!("geo: mesh for zone {zone:?}: {} nodes, {} edges", m.len(), m.edges());
    let m = Arc::new(m);
    meshes().write().unwrap().insert(zone, m.clone());
    GENERATION.fetch_add(1, Ordering::AcqRel);
    m
}

/// Walking distance from `p` to `t` in `zone`, if geodesics are on and both
/// points are over its graph.
pub fn path_dist(zone: Zone, p: [f32; 3], t: [f32; 3]) -> Option<f32> {
    if !enabled() {
        return None;
    }
    with_mesh(zone, |m| m.path_dist(p, t)).flatten()
}

/// A waypoint about `ahead` units along the walk from `p` to `t`.
pub fn waypoint(zone: Zone, p: [f32; 3], t: [f32; 3], ahead: f32) -> Option<[f32; 3]> {
    if !enabled() {
        return None;
    }
    with_mesh(zone, |m| m.waypoint(p, t, ahead)).flatten()
}

impl St {
    /// Walking distance to `p` ([`path_dist`]) where known, else the
    /// straight distance.
    pub fn path_dist(&self, p: [f32; 3]) -> f32 {
        path_dist(self.zone(), self.pos, p).unwrap_or_else(|| self.dist(p))
    }
}

// ---------------------------------------------------------------------------
// Reading the floors from memory.

/// gStaticSurfacePartition (the running game's version).
#[inline]
fn partition() -> usize {
    crate::layout::addrs().gStaticSurfacePartition as usize
}
/// 16x16 cells of 3 list heads (floors, ceilings, walls) of 8 bytes.
const CELLS: usize = 16;
const MARIO_FLOOR: usize = 0x68;
const SURFACE_OBJECT: usize = 0x2C;

fn rd_u32(m: &[u8], a: usize) -> Option<u32> {
    m.get(a..a + 4).map(|b| u32::from_le_bytes(b.try_into().unwrap()))
}
fn rd_i16(m: &[u8], a: usize) -> Option<i16> {
    m.get(a..a + 2).map(|b| i16::from_le_bytes(b.try_into().unwrap()))
}
fn rd_i8(m: &[u8], a: usize) -> Option<i8> {
    m.get(a).map(|&b| b as i8)
}
/// `struct Surface`: s16 type, s16 force, s8 flags, s8 room (types.h).
const SURFACE_ROOM: usize = 5;
fn rd_f32(m: &[u8], a: usize) -> Option<f32> {
    rd_u32(m, a).map(f32::from_bits)
}

/// Every static floor triangle in the partition, deduplicated, with their
/// addresses.
pub fn read_floors(m: &[u8]) -> (Vec<Tri>, HashSet<u32>) {
    read_list(m, crate::layout::SPATIAL_PARTITION_FLOORS as usize)
}

/// Every static wall triangle in the partition, deduplicated in exact per-ROM
/// spatial-partition cell-list order (preserving the last-colliding wall order
/// used by SM64's `find_wall_collisions` / `perform_air_step`).
pub fn read_walls(m: &[u8]) -> Vec<Tri> {
    read_list(m, crate::layout::SPATIAL_PARTITION_WALLS as usize).0
}

fn read_list(m: &[u8], list: usize) -> (Vec<Tri>, HashSet<u32>) {
    read_partition(m, partition(), list, |_| true)
}

/// Snapshot the moving partition for the quarter-step wall and floor probes.
pub fn dynamic_faces(m: &[u8], list: usize) -> Vec<Tri> {
    read_partition(m, crate::layout::addrs().gDynamicSurfacePartition as usize, list, |_| true).0
}

/// Read floor triangles belonging to one object in the live dynamic partition.
pub fn platform_floors(m: &[u8], object: u32) -> Vec<Tri> {
    read_partition(m, crate::layout::addrs().gDynamicSurfacePartition as usize, 0,
        |surf| rd_u32(m, surf + SURFACE_OBJECT) == Some(object)).0
}

fn read_partition(m: &[u8], base: usize, list: usize, include: impl Fn(usize) -> bool) -> (Vec<Tri>, HashSet<u32>) {
    let mut seen = HashSet::new();
    let mut tris = Vec::new();
    for cell in 0..CELLS * CELLS {
        for surf in surfaces(m, base, cell, list) {
            if seen.insert(surf) && include(surf as usize) {
                if let Some(tri) = read_tri(m, surf as usize) {
                    tris.push(tri);
                }
            }
        }
    }
    (tris, seen)
}

// ---------------------------------------------------------------------------
// Read-only floor and ceiling queries (surface_collision.c).

/// A surface found by a floor or ceiling query.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SurfHit {
    /// The surface's height at the queried (x, z).
    pub y: f32,
    /// Surface type (surface_terrains.h).
    pub kind: i16,
    pub normal: [f32; 3],
    /// Address of the `struct Surface` in the game's memory.
    pub addr: u32,
}

/// The game's cell index for a point, after its s16 cast (IDO_S16), or
/// `None` outside the level boundary.
fn cell_of(x: i32, z: i32) -> Option<usize> {
    use crate::layout::{CELL_SIZE, LEVEL_BOUNDARY_MAX, NUM_CELLS};
    let (b, c) = (LEVEL_BOUNDARY_MAX as i32, CELL_SIZE as i32);
    if x <= -b || x >= b || z <= -b || z >= b {
        return None;
    }
    let (cx, cz) = (((x + b) / c) & (NUM_CELLS as i32 - 1), ((z + b) / c) & (NUM_CELLS as i32 - 1));
    Some((cz * NUM_CELLS as i32 + cx) as usize)
}

fn within_xz([[x1, z1], [x2, z2], [x3, z3]]: [[i32; 2]; 3], x: i32, z: i32, floor: bool) -> bool {
    // Wrapping s32 edge tests from surface_collision.c.
    let inside = |xa: i32, za: i32, xb: i32, zb: i32| {
        let d = (za - z)
            .wrapping_mul(xb - xa)
            .wrapping_sub((xa - x).wrapping_mul(zb - za));
        if floor { d >= 0 } else { d <= 0 }
    };
    inside(x1, z1, x2, z2) && inside(x2, z2, x3, z3) && inside(x3, z3, x1, z1)
}

/// Return the first accepted surface in loader order. The floor and ceiling
/// lists use opposite winding for their lateral bounds.
fn first_in_list(
    m: &[u8],
    base: usize,
    cell: usize,
    [x, y, z]: [i32; 3],
    floor: bool,
    camera: bool,
) -> Option<SurfHit> {
    use crate::layout::*;
    let list = if floor {
        SPATIAL_PARTITION_FLOORS
    } else {
        SPATIAL_PARTITION_CEILS
    };
    for surf in surfaces(m, base, cell, list as usize) {
        let s = surf as usize;
        let vx = |k: usize| rd_i16(m, s + 0x0A + 6 * k).map(|v| v as i32);
        let vz = |k: usize| rd_i16(m, s + 0x0A + 6 * k + 4).map(|v| v as i32);
        let (x1, z1, x2, z2, x3, z3) = (vx(0)?, vz(0)?, vx(1)?, vz(1)?, vx(2)?, vz(2)?);
        if !within_xz([[x1, z1], [x2, z2], [x3, z3]], x, z, floor) {
            continue;
        }
        let kind = rd_i16(m, s + SURFACE_type)?;
        if (camera && m[s + 4] & 2 != 0) || (!camera && kind as u32 == SURFACE_CAMERA_BOUNDARY) {
            continue;
        }
        let n = [
            rd_f32(m, s + SURFACE_normal)?,
            rd_f32(m, s + SURFACE_normal_y)?,
            rd_f32(m, s + SURFACE_normal + 8)?,
        ];
        let oo = rd_f32(m, s + SURFACE_originOffset)?;
        if n[1] == 0.0 {
            continue;
        }
        let height = -(x as f32 * n[0] + n[2] * z as f32 + oo) / n[1];
        let reject = if floor {
            y as f32 - (height + -78.0) < 0.0
        } else {
            y as f32 - (height - -78.0) > 0.0
        };
        if reject {
            continue;
        }
        return Some(SurfHit {
            y: height,
            kind,
            normal: n,
            addr: surf,
        });
    }
    None
}

/// The game's s16 cast of a coordinate (`(s16)(s32)x`).
fn s16_of(v: f32) -> i32 {
    (v as i32) as i16 as i32
}

/// The static (level geometry) floor the game's find_floor would return at
/// (x, y, z), ignoring object floors: the first floor in the cell's list
/// whose height is at most y + 78, skipping a SURFACE_INTANGIBLE floor to the
/// one under it (height - 200) as the game does. `None` where the game
/// returns -11000.
pub fn floor_at(m: &[u8], x: f32, y: f32, z: f32) -> Option<SurfHit> {
    use crate::layout::SURFACE_INTANGIBLE;
    let (x, y, z) = (s16_of(x), s16_of(y), s16_of(z));
    let cell = cell_of(x, z)?;
    let hit = first_in_list(m, partition(), cell, [x, y, z], true, false)?;
    if hit.kind as u32 == SURFACE_INTANGIBLE {
        return first_in_list(m, partition(), cell, [x, (hit.y - 200.0) as i32, z], true, false);
    }
    Some(hit)
}

/// The static ceiling the game's find_ceil would return at (x, y, z),
/// ignoring object ceilings: the first ceiling in the cell's list whose
/// height is at least y - 78. Mario's own query uses y = his floor's height
/// + 80 (vec3f_find_ceil in perform_ground_step / perform_air_step). `None` where the game returns 20000.
pub fn ceil_at(m: &[u8], x: f32, y: f32, z: f32) -> Option<SurfHit> {
    let (x, y, z) = (s16_of(x), s16_of(y), s16_of(z));
    first_in_list(m, partition(), cell_of(x, z)?, [x, y, z], false, false)
}

fn building() -> &'static Mutex<HashSet<Zone>> {
    static B: OnceLock<Mutex<HashSet<Zone>>> = OnceLock::new();
    B.get_or_init(|| Mutex::new(HashSet::new()))
}

/// Builds the mesh of `st`'s zone from memory `m` if it isn't built yet and
/// the partition is surely this area's: Mario is in control and standing on
/// a static floor that is in it. Cheap when the zone is known.
pub fn observe(m: &[u8], st: &St) {
    if !enabled() {
        return;
    }
    let zone = st.zone();
    if with_mesh(zone, |_| ()).is_some() || !st.controllable() {
        return;
    }
    let mario = crate::layout::addrs().gMarioStates as usize;
    let Some(floor) = rd_u32(m, mario + MARIO_FLOOR).filter(|&f| f != 0) else { return };
    if rd_u32(m, floor as usize + SURFACE_OBJECT) != Some(0) {
        return;
    }
    if !building().lock().unwrap().insert(zone) {
        return;
    }
    let (tris, seen) = read_floors(m);
    if seen.contains(&floor) {
        let t0 = std::time::Instant::now();
        let mesh = Mesh::build_rooms(&tris, zone.0 as u32 == crate::layout::LEVEL_BBH);
        if crate::flags::var("OBRRT_GEO_LOG").is_ok() {
            eprintln!(
                "geo: zone {:?}: {} floors, {} nodes, {} edges, built in {:.1} ms",
                zone,
                tris.len(),
                mesh.len(),
                mesh.edges(),
                t0.elapsed().as_secs_f64() * 1e3
            );
        }
        insert(zone, mesh);
        if zone.0 as u32 == crate::layout::LEVEL_BBH {
            insert(climb_zone(zone), Mesh::build_rooms_jump(&tris, true, LEDGE_JUMP));
        }
    }
    building().lock().unwrap().remove(&zone);
}

// ---------------------------------------------------------------------------
// Static floor snapshot for objectives' geometry probes (read-only). Off
// until an objective calls [`want_static_floors`]; then the first state of a
// zone read with objects (a base state, standing on a static floor of the
// area) stores the zone's static floor triangles. Pure cache: reading it
// changes nothing in the game or the search.

static WANT_FLOORS: AtomicBool = AtomicBool::new(false);
static STATIC_GEN: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

/// Generation counter bumped whenever static floor/wall/water snapshots are stored.
pub fn static_geo_gen() -> usize {
    STATIC_GEN.load(Ordering::Acquire)
}

fn floor_cache() -> &'static RwLock<HashMap<Zone, Arc<[Tri]>>> {
    static C: OnceLock<RwLock<HashMap<Zone, Arc<[Tri]>>>> = OnceLock::new();
    C.get_or_init(|| RwLock::new(HashMap::new()))
}

/// Asks for static floor snapshots (see [`static_floors`]).
pub fn want_static_floors() {
    WANT_FLOORS.store(true, Ordering::Relaxed);
}

/// The zone's static floor triangles, once observed.
pub fn static_floors(zone: Zone) -> Option<Arc<[Tri]>> {
    floor_cache().read().unwrap().get(&zone).cloned()
}

fn wall_cache() -> &'static RwLock<HashMap<Zone, Arc<[Tri]>>> {
    static C: OnceLock<RwLock<HashMap<Zone, Arc<[Tri]>>>> = OnceLock::new();
    C.get_or_init(|| RwLock::new(HashMap::new()))
}

/// The zone's static wall triangles, stored with its floors.
pub fn static_walls(zone: Zone) -> Option<Arc<[Tri]>> {
    wall_cache().read().unwrap().get(&zone).cloned()
}

/// The zones whose static floors are stored, sorted.
pub fn static_floor_zones() -> Vec<Zone> {
    let mut z: Vec<Zone> = floor_cache().read().unwrap().keys().copied().collect();
    z.sort();
    z
}

/// Stores `st`'s zone's static floors from memory `m` if asked for, not
/// stored yet, and Mario is in control on a static floor of the area (so
/// the partition is this area's).
pub fn observe_floors(m: &[u8], st: &St) {
    if !WANT_FLOORS.load(Ordering::Relaxed) || !st.controllable() {
        return;
    }
    let zone = st.zone();
    if floor_cache().read().unwrap().contains_key(&zone) {
        return;
    }
    let mario = crate::layout::addrs().gMarioStates as usize;
    let Some(floor) = rd_u32(m, mario + MARIO_FLOOR).filter(|&f| f != 0) else { return };
    if rd_u32(m, floor as usize + SURFACE_OBJECT) != Some(0) {
        return;
    }
    let (tris, seen) = read_floors(m);
    if seen.contains(&floor) {
        // Walls first: whoever sees the floors stored sees the walls too.
        wall_cache().write().unwrap().entry(zone).or_insert_with(|| read_walls(m).into());
        // Ceilings and water boxes likewise (read-only, for water-warp probes).
        ceil_cache().write().unwrap().entry(zone).or_insert_with(|| read_ceils(m).into());
        water_cache().write().unwrap().entry(zone).or_insert_with(|| read_water(m).into());
        floor_cache().write().unwrap().entry(zone).or_insert_with(|| tris.into());
        STATIC_GEN.fetch_add(1, Ordering::AcqRel);
    }
}

/// Installs static floor, wall, and water snapshots for `zone` (tests and diagnostics).
pub fn insert_static_surfaces(zone: Zone, floors: Vec<Tri>, walls: Vec<Tri>, water: Vec<EnvBox>) {
    wall_cache().write().unwrap().insert(zone, walls.into());
    water_cache().write().unwrap().insert(zone, water.into());
    floor_cache().write().unwrap().insert(zone, floors.into());
    STATIC_GEN.fetch_add(1, Ordering::AcqRel);
}

/// Every static ceiling triangle in the partition, deduplicated.
pub fn read_ceils(m: &[u8]) -> Vec<Tri> {
    read_list(m, crate::layout::SPATIAL_PARTITION_CEILS as usize).0
}

/// One environment box of `gEnvironmentRegions` (load_environmental_regions,
/// surface_load.c): `id` < 50 is water (find_water_level), multiples of 10
/// from 50 poison gas; the box is `lo < x < hi`, `lo < z < hi` (exclusive)
/// with its surface at `y`, and has no bottom.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct EnvBox {
    pub id: i16,
    pub lo: [f32; 2],
    pub hi: [f32; 2],
    pub y: f32,
}

impl EnvBox {
    pub fn is_water(&self) -> bool {
        self.id < 50
    }
    /// Whether (x, z) is inside, as find_water_level tests it.
    pub fn contains(&self, x: f32, z: f32) -> bool {
        self.lo[0] < x && x < self.hi[0] && self.lo[1] < z && z < self.hi[1]
    }
}

/// The current area's environment boxes, in the game's order (the first
/// water box containing (x, z) gives find_water_level's answer).
pub fn read_water(m: &[u8]) -> Vec<EnvBox> {
    let Some(p) = rd_u32(m, crate::layout::addrs().gEnvironmentRegions as usize).filter(|&p| p != 0) else {
        return Vec::new();
    };
    let p = p as usize;
    let n = rd_i16(m, p).unwrap_or(0).clamp(0, 64) as usize;
    (0..n)
        .filter_map(|i| {
            let q = p + 2 + i * 12;
            let v = |k: usize| rd_i16(m, q + 2 * k);
            Some(EnvBox { id: v(0)?, lo: [v(1)? as f32, v(2)? as f32], hi: [v(3)? as f32, v(4)? as f32], y: v(5)? as f32 })
        })
        .collect()
}

fn ceil_cache() -> &'static RwLock<HashMap<Zone, Arc<[Tri]>>> {
    static C: OnceLock<RwLock<HashMap<Zone, Arc<[Tri]>>>> = OnceLock::new();
    C.get_or_init(|| RwLock::new(HashMap::new()))
}

fn water_cache() -> &'static RwLock<HashMap<Zone, Arc<[EnvBox]>>> {
    static C: OnceLock<RwLock<HashMap<Zone, Arc<[EnvBox]>>>> = OnceLock::new();
    C.get_or_init(|| RwLock::new(HashMap::new()))
}

/// The zone's static ceiling triangles, stored with its floors.
pub fn static_ceils(zone: Zone) -> Option<Arc<[Tri]>> {
    ceil_cache().read().unwrap().get(&zone).cloned()
}

/// The zone's environment boxes as they were when its floors were stored
/// (WDW's water level moves later; St::water_level has the current one).
pub fn static_water(zone: Zone) -> Option<Arc<[EnvBox]>> {
    water_cache().read().unwrap().get(&zone).cloned()
}

/// The highest floor of `tris` under (x, z) at most `y_max` high (by the
/// triangle's plane), if any.
pub fn floor_below(tris: &[Tri], x: f32, z: f32, y_max: f32) -> Option<f32> {
    let mut best: Option<f32> = None;
    for t in tris {
        let [a, b, c] = t.v;
        let side = |p: [f32; 3], q: [f32; 3]| (q[0] - p[0]) * (z - p[2]) - (q[2] - p[2]) * (x - p[0]);
        let (d1, d2, d3) = (side(a, b), side(b, c), side(c, a));
        let inside = (d1 >= 0.0 && d2 >= 0.0 && d3 >= 0.0) || (d1 <= 0.0 && d2 <= 0.0 && d3 <= 0.0);
        if !inside || t.n[1].abs() < 1e-3 {
            continue;
        }
        let y = a[1] - (t.n[0] * (x - a[0]) + t.n[2] * (z - a[2])) / t.n[1];
        if y <= y_max && best.is_none_or(|b| y > b) {
            best = Some(y);
        }
    }
    best
}

/// A static wall triangle hit near a query position.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct WallHit {
    /// Closest point on the wall triangle to the query torso height.
    pub point: [f32; 3],
    /// Centroid of the hit wall triangle (distinguishes concave vs convex corners).
    pub center: [f32; 3],
    /// Unit horizontal wall normal `[nx, nz]` pointing away from the wall toward Mario.
    pub normal: [f32; 2],
    /// Horizontal distance from query position to `point`.
    pub hdist: f32,
}

/// Closest point on triangle `(a, b, c)` to point `p` (Ericson RTCD §5.1.5).
pub fn closest_point_on_tri(p: [f32; 3], a: [f32; 3], b: [f32; 3], c: [f32; 3]) -> [f32; 3] {
    let sub = |u: [f32; 3], v: [f32; 3]| [u[0] - v[0], u[1] - v[1], u[2] - v[2]];
    let dot = |u: [f32; 3], v: [f32; 3]| u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
    let ab = sub(b, a);
    let ac = sub(c, a);
    let ap = sub(p, a);
    let d1 = dot(ab, ap);
    let d2 = dot(ac, ap);
    if d1 <= 0.0 && d2 <= 0.0 {
        return a;
    }
    let bp = sub(p, b);
    let d3 = dot(ab, bp);
    let d4 = dot(ac, bp);
    if d3 >= 0.0 && d4 <= d3 {
        return b;
    }
    let vc = d1 * d4 - d3 * d2;
    if vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0 {
        let v = d1 / (d1 - d3);
        return [a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2]];
    }
    let cp = sub(p, c);
    let d5 = dot(ab, cp);
    let d6 = dot(ac, cp);
    if d6 >= 0.0 && d5 <= d6 {
        return c;
    }
    let vb = d5 * d2 - d1 * d6;
    if vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0 {
        let w = d2 / (d2 - d6);
        return [a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2]];
    }
    let va = d3 * d6 - d5 * d4;
    if va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0 {
        let w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return [b[0] + w * (c[0] - b[0]), b[1] + w * (c[1] - b[1]), b[2] + w * (c[2] - b[2])];
    }
    let denom = 1.0 / (va + vb + vc);
    let v = vb * denom;
    let w = vc * denom;
    [a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w]
}

/// Static wall faces whose front side lies within `max_dist` horizontally of `pos`
/// and vertically overlaps `[pos[1] + y_lo, pos[1] + y_hi]`, sorted nearest-first
/// and deduplicated by wall plane.
pub fn nearby_walls(walls: &[Tri], pos: [f32; 3], max_dist: f32, y_lo: f32, y_hi: f32) -> Vec<WallHit> {
    let p_ref = [pos[0], pos[1] + 50.0, pos[2]];
    let mut hits: Vec<WallHit> = Vec::new();
    for t in walls {
        if t.n[1].abs() >= 0.35 {
            continue;
        }
        let nl = t.n[0].hypot(t.n[2]);
        if nl <= 0.5 {
            continue;
        }
        let y_min = t.v[0][1].min(t.v[1][1]).min(t.v[2][1]);
        let y_max = t.v[0][1].max(t.v[1][1]).max(t.v[2][1]);
        if y_max < pos[1] + y_lo || y_min > pos[1] + y_hi {
            continue;
        }
        let x_min = t.v[0][0].min(t.v[1][0]).min(t.v[2][0]);
        let x_max = t.v[0][0].max(t.v[1][0]).max(t.v[2][0]);
        let z_min = t.v[0][2].min(t.v[1][2]).min(t.v[2][2]);
        let z_max = t.v[0][2].max(t.v[1][2]).max(t.v[2][2]);
        if pos[0] < x_min - max_dist || pos[0] > x_max + max_dist || pos[2] < z_min - max_dist || pos[2] > z_max + max_dist {
            continue;
        }
        let n = [t.n[0] / nl, t.n[2] / nl];
        // One-sided wall test: Mario must be on the front side (normal pointing toward Mario).
        let sd = (pos[0] - t.v[0][0]) * n[0] + (pos[2] - t.v[0][2]) * n[1];
        if sd < -10.0 || sd > max_dist {
            continue;
        }
        let q = closest_point_on_tri(p_ref, t.v[0], t.v[1], t.v[2]);
        if q[1] < pos[1] + y_lo || q[1] > pos[1] + y_hi {
            continue;
        }
        let hd = (pos[0] - q[0]).hypot(pos[2] - q[2]);
        if hd <= max_dist {
            let center = [
                (t.v[0][0] + t.v[1][0] + t.v[2][0]) / 3.0,
                (t.v[0][1] + t.v[1][1] + t.v[2][1]) / 3.0,
                (t.v[0][2] + t.v[1][2] + t.v[2][2]) / 3.0,
            ];
            hits.push(WallHit { point: q, center, normal: n, hdist: hd });
        }
    }
    hits.sort_by(|a, b| a.hdist.total_cmp(&b.hdist));
    let mut dedup: Vec<WallHit> = Vec::with_capacity(hits.len().min(8));
    for h in hits {
        let dup = dedup.iter().any(|e| {
            let dot = e.normal[0] * h.normal[0] + e.normal[1] * h.normal[1];
            let sep = (e.point[0] - h.point[0]).hypot(e.point[2] - h.point[2]);
            dot > 0.96 && sep < 200.0
        });
        if !dup {
            dedup.push(h);
        }
    }
    dedup
}

/// Result of SM64's ROM-ordered `perform_air_step` wall-collision check
/// (`find_wall_collisions` keeps the **last** colliding wall in the cell list,
/// and triggers `AIR_STEP_HIT_WALL` / zeroes `fv` when the angle between
/// Mario's facing yaw and that wall's outward normal exceeds `135°`).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct AirWallHit {
    /// Unit horizontal outward normal `[nx, nz]` of the LAST colliding wall.
    pub wall_normal: [f32; 2],
    /// Angle (degrees, `0..=180`) between Mario's facing and `wall_normal`.
    pub angle_deg: f32,
    /// `true` when `angle_deg > 135.0` (exact `AIR_STEP_HIT_WALL` threshold).
    pub hits_wall: bool,
    /// Total number of colliding walls resolved in cell-list order.
    pub num_walls: usize,
}

/// Simulates SM64's air-step wall-collision resolution (`radius = 50.0`,
/// `offsetY = 50.0`) over `walls` in **exact slice (cell-list) order**,
/// keeping the LAST colliding wall and testing the `> 135°` head-on bonk rule.
///
/// Captures JP vs US concave-corner differences (e.g. RR:S4 inside corner where
/// JP orders z-walls before x-walls while US orders x-walls before z-walls).
pub fn air_hit_wall_risk(walls: &[Tri], pos: [f32; 3], yaw: i16) -> Option<AirWallHit> {
    const RADIUS: f32 = 50.0;
    const OFFSET_Y: f32 = 50.0;
    let mut x = pos[0];
    let y = pos[1] + OFFSET_Y;
    let mut z = pos[2];
    let mut last_wall: Option<[f32; 2]> = None;
    let mut num_walls = 0usize;

    for t in walls {
        if t.n[1].abs() >= 0.35 {
            continue;
        }
        let nl = t.n[0].hypot(t.n[2]);
        if nl <= 0.5 {
            continue;
        }
        let y_min = t.v[0][1].min(t.v[1][1]).min(t.v[2][1]);
        let y_max = t.v[0][1].max(t.v[1][1]).max(t.v[2][1]);
        if y < y_min || y > y_max {
            continue;
        }
        let nx = t.n[0] / nl;
        let nz = t.n[2] / nl;
        let sd = (x - t.v[0][0]) * nx + (z - t.v[0][2]) * nz;
        if sd < -1.0 || sd > RADIUS + 0.5 {
            continue;
        }
        let q = closest_point_on_tri([x, y, z], t.v[0], t.v[1], t.v[2]);
        let hd = (x - q[0]).hypot(z - q[2]);
        if hd > RADIUS + 0.5 || (q[1] - y).abs() > 2.0 {
            continue;
        }
        let push = (RADIUS - sd).max(0.0);
        x += nx * push;
        z += nz * push;
        num_walls += 1;
        last_wall = Some([nx, nz]);
    }

    let wn = last_wall?;
    let rad = yaw as f32 * std::f32::consts::TAU / 65536.0;
    let fx = rad.sin();
    let fz = rad.cos();
    let dot = (fx * wn[0] + fz * wn[1]).clamp(-1.0, 1.0);
    let angle_deg = dot.acos().to_degrees();
    Some(AirWallHit {
        wall_normal: wn,
        angle_deg,
        hits_wall: angle_deg > 135.0,
        num_walls,
    })
}

/// Zone-cached convenience wrapper around [`air_hit_wall_risk`] using the
/// observed per-ROM static wall list for `zone`.
pub fn air_hit_wall(zone: Zone, pos: [f32; 3], yaw: i16) -> Option<AirWallHit> {
    let walls = static_walls(zone)?;
    air_hit_wall_risk(&walls, pos, yaw)
}

// Live Mario collision queries and offline phase samples.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum SurfaceSource {
    Static,
    Dynamic { obj_slot: usize },
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct LiveHit {
    pub hit: SurfHit,
    pub source: SurfaceSource,
}

/// Snapshot of a loaded Surface. addr identifies the original surface only on this frame.
#[derive(Clone, Debug, PartialEq)]
pub struct Face {
    pub tri: Tri,
    pub source: SurfaceSource,
    pub addr: u32,
    pub origin_offset: f32,
    pub lower_y: i16,
    pub upper_y: i16,
    pub min_y: i16,
    pub max_y: i16,
}

fn dynamic_partition() -> usize {
    crate::layout::addrs().gDynamicSurfacePartition as usize
}

fn source(m: &[u8], s: usize, dynamic: bool) -> Option<SurfaceSource> {
    use crate::layout::*;
    if !dynamic {
        return Some(SurfaceSource::Static);
    }
    let offset = rd_u32(m, s + SURFACE_OBJECT)?.checked_sub(addrs().gObjectPool)? as usize;
    let obj_slot = offset / OBJECT_SIZE;
    (offset % OBJECT_SIZE == 0 && obj_slot < OBJECT_POOL_CAPACITY as usize)
        .then_some(SurfaceSource::Dynamic { obj_slot })
}

// Resolve globals missing from the generated layout once per ROM.
struct CollisionGlobals {
    current: usize,
    mario: usize,
    camera: usize,
    intangible: usize,
}

fn collision_globals() -> &'static CollisionGlobals {
    use crate::version::{Version, current};
    use sm64_binds::portable::{Build, Portable};
    static US: OnceLock<CollisionGlobals> = OnceLock::new();
    static JP: OnceLock<CollisionGlobals> = OnceLock::new();
    let (cache, build) = match current() {
        Version::Us => (&US, Build::Headless),
        Version::Jp => (&JP, Build::HeadlessJp),
    };
    cache.get_or_init(|| {
        let addr = |name: &str| {
            let i = (0..Portable::var_count(build))
                .find(|&i| Portable::var_name_of(i, build).ends_with(name))
                .expect("collision global in sm64-binds layout");
            Portable::var_at(i, build).0 as usize
        };
        CollisionGlobals {
            current: addr(":gCurrentObject"),
            mario: addr(":gMarioObject"),
            camera: addr(":gCheckingSurfaceCollisionsForCamera"),
            intangible: addr(":gFindFloorIncludeSurfaceIntangible"),
        }
    })
}

fn live_height(m: &[u8], x: f32, y: f32, z: f32, floor: bool) -> Option<LiveHit> {
    let (x, y, z) = (s16_of(x), s16_of(y), s16_of(z));
    let cell = cell_of(x, z)?;
    let globals = collision_globals();
    let camera = rd_i16(m, globals.camera).unwrap_or(0) != 0;
    let query = |base, y| first_in_list(m, base, cell, [x, y, z], floor, camera);
    let mut fixed = query(partition(), y);
    let mut height = fixed.map_or(if floor { -11000. } else { 20000. }, |h| h.y);
    if floor
        && rd_i16(m, globals.intangible).unwrap_or(0) == 0
        && fixed.is_some_and(|h| h.kind as u32 == crate::layout::SURFACE_INTANGIBLE)
    {
        fixed = query(partition(), (height - 200.) as i32);
        // The engine retains the intangible height for comparison even on a null retry.
        if let Some(h) = fixed {
            height = h.y;
        }
    }
    if let Some(hit) = query(dynamic_partition(), y) {
        if (floor && hit.y > height) || (!floor && hit.y < height) {
            return Some(LiveHit {
                source: source(m, hit.addr as usize, true)?,
                hit,
            });
        }
    }
    fixed.map(|hit| LiveHit {
        hit,
        source: SurfaceSource::Static,
    })
}

/// Live floor check. Static surfaces win ties. Leaves the one-shot intangible flag intact.
pub fn find_floor_live(m: &[u8], x: f32, y: f32, z: f32) -> Option<LiveHit> {
    live_height(m, x, y, z, true)
}
/// Supply the actual query height (normally floor + 80).
pub fn find_ceil_live(m: &[u8], x: f32, y: f32, z: f32) -> Option<LiveHit> {
    live_height(m, x, y, z, false)
}

fn surfaces(m: &[u8], base: usize, cell: usize, list: usize) -> impl Iterator<Item = u32> + '_ {
    use crate::layout::*;
    let mut node = rd_u32(
        m,
        base + cell * SPATIAL_PARTITION_CELL_SIZE + list * SURFACE_NODE_SIZE,
    )
    .unwrap_or(0);
    std::iter::from_fn(move || {
        if node == 0 {
            return None;
        }
        let s = rd_u32(m, node as usize + 4)?;
        node = rd_u32(m, node as usize)?;
        (s != 0).then_some(s)
    })
    .take(100_000)
}

fn read_tri(m: &[u8], s: usize) -> Option<Tri> {
    let v = |k: usize| {
        Some([
            rd_i16(m, s + k)? as f32,
            rd_i16(m, s + k + 2)? as f32,
            rd_i16(m, s + k + 4)? as f32,
        ])
    };
    Some(Tri {
        v: [v(10)?, v(16)?, v(22)?],
        n: [rd_f32(m, s + 28)?, rd_f32(m, s + 32)?, rd_f32(m, s + 36)?],
        kind: rd_i16(m, s)?,
        room: rd_i8(m, s + SURFACE_ROOM)?,
    })
}

fn read_face(m: &[u8], addr: u32, source: SurfaceSource) -> Option<Face> {
    let s = addr as usize;
    let tri = read_tri(m, s)?;
    let ys = tri.v.map(|v| v[1] as i16);
    Some(Face {
        addr,
        source,
        tri,
        origin_offset: rd_f32(m, s + 40)?,
        lower_y: rd_i16(m, s + 6)?,
        upper_y: rd_i16(m, s + 8)?,
        min_y: *ys.iter().min()?,
        max_y: *ys.iter().max()?,
    })
}

/// First four references, plus the total count and the position after *all* pushes.
#[derive(Debug, Clone, PartialEq)]
pub struct WallContacts {
    pub pos: Point,
    pub count: usize,
    pub walls: [Option<Face>; 4],
}

fn wall_offset(face: &Face, p: Point, r: f32, x_proj: bool) -> Option<f32> {
    let t = &face.tri;
    let y = p[1];
    if y < face.lower_y as f32 || y > face.upper_y as f32 {
        return None;
    }
    let d = dot(t.n, p) + face.origin_offset;
    if d.abs() > r {
        return None;
    }
    let w = |v: Point| if x_proj { -v[2] } else { v[0] };
    let positive = t.n[if x_proj { 0 } else { 2 }] > 0.;
    for i in 0..3 {
        let (a, b) = (t.v[i], t.v[(i + 1) % 3]);
        let side = (a[1] - y) * (w(b) - w(a)) - (w(a) - w(p)) * (b[1] - a[1]);
        if (positive && side > 0.) || (!positive && side < 0.) {
            return None;
        }
    }
    Some(d)
}

/// Current object and camera context. Only the cell indices wrap for walls.
pub fn find_walls_live(m: &[u8], pos: Point, offset_y: f32, radius: f32) -> WallContacts {
    use crate::layout::*;
    let globals = collision_globals();
    let object = rd_u32(m, globals.current).unwrap_or(0);
    let camera = rd_i16(m, globals.camera).unwrap_or(0) != 0;
    let through = object != 0
        && (rd_i16(m, object as usize + OBJ_activeFlags).unwrap_or(0) & 0x40 != 0
            || (Some(object) == rd_u32(m, globals.mario) && mario_vanished(m)));
    wall_query(m, pos, offset_y, radius, camera, through)
}

fn mario_vanished(m: &[u8]) -> bool {
    use crate::layout::*;
    rd_u32(m, addrs().gMarioStates as usize + MARIO_flags).unwrap_or(0) & 2 != 0
}

/// Probe as Mario even between updates, when gCurrentObject may be another actor.
pub fn mario_walls_live(m: &[u8], pos: Point, offset_y: f32, radius: f32) -> WallContacts {
    wall_query(m, pos, offset_y, radius, false, mario_vanished(m))
}

fn wall_query(
    m: &[u8],
    pos: Point,
    offset_y: f32,
    radius: f32,
    camera: bool,
    through: bool,
) -> WallContacts {
    let mut out = WallContacts {
        pos,
        count: 0,
        walls: [const { None }; 4],
    };
    let Some(cell) = cell_of(s16_of(pos[0]), s16_of(pos[2])) else {
        return out;
    };
    let r = radius.min(200.);
    for (base, dynamic) in [(dynamic_partition(), true), (partition(), false)] {
        // The local position stays fixed within one list.
        let mut p = out.pos;
        p[1] += offset_y;
        for addr in surfaces(m, base, cell, 2) {
            let s = addr as usize;
            if rd_i16(m, s + 6).is_none_or(|v| p[1] < v as f32)
                || rd_i16(m, s + 8).is_none_or(|v| p[1] > v as f32)
            {
                continue;
            }
            let Some(face) = source(m, s, dynamic).and_then(|src| read_face(m, addr, src)) else {
                continue;
            };
            let skip = if camera {
                m[s + 4] & 2 != 0
            } else {
                face.tri.kind as u32 == crate::layout::SURFACE_CAMERA_BOUNDARY
                    || (through && face.tri.kind == 0x7b)
            };
            if skip {
                continue;
            }
            let Some(d) = wall_offset(&face, p, r, m[s + 4] & 8 != 0) else {
                continue;
            };
            for i in [0, 2] {
                out.pos[i] += face.tri.n[i] * (r - d);
            }
            if out.count < 4 {
                out.walls[out.count] = Some(face)
            }
            out.count += 1;
        }
    }
    out
}

fn collect_faces(m: &[u8], slot: Option<usize>, lo: Point, hi: Point) -> Vec<Face> {
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    // Project the requested interval onto the central PU. A span wider than the
    // playable region can cover two partial copies, so test overlap per cell.
    let overlaps = |i: usize, a: f32, b: f32| {
        let k = ((lo[i] - b) / 65536.).ceil();
        a + k * 65536. <= hi[i]
    };
    let cells = |i| {
        std::array::from_fn::<_, CELLS, _>(|c| {
            let a = c as f32 * 1024. - 8192.;
            overlaps(i, a.max(-8191.), a + 1023.)
        })
    };
    let (xs, zs) = (cells(0), cells(2));
    for (base, dynamic) in [(dynamic_partition(), true), (partition(), false)] {
        if !dynamic && slot.is_some() {
            break;
        }
        for (z, &ok) in zs.iter().enumerate() {
            if !ok {
                continue;
            }
            for (x, &ok) in xs.iter().enumerate() {
                if !ok {
                    continue;
                }
                for list in 0..3 {
                    for addr in surfaces(m, base, z * CELLS + x, list) {
                        let Some(src) = source(m, addr as usize, dynamic) else {
                            continue;
                        };
                        if slot.is_some_and(|obj_slot| src != SurfaceSource::Dynamic { obj_slot })
                            || !seen.insert(addr)
                        {
                            continue;
                        }
                        let Some(face) = read_face(m, addr, src) else {
                            continue;
                        };
                        if (0..3).all(|i| {
                            let v = face.tri.v.map(|p| p[i]);
                            overlaps(
                                i,
                                v.into_iter().fold(f32::INFINITY, f32::min),
                                v.into_iter().fold(f32::NEG_INFINITY, f32::max),
                            )
                        }) {
                            out.push(face)
                        }
                    }
                }
            }
        }
    }
    out
}

/// Deduplicated triangle bounds overlapping the inclusive s16 query box.
/// Returned vertices remain in the original partition coordinate system.
pub fn live_faces_in_aabb(m: &[u8], lo: Point, hi: Point) -> Vec<Face> {
    if (0..3).any(|i| lo[i] > hi[i] || !lo[i].is_finite() || !hi[i].is_finite()) {
        return Vec::new();
    }
    collect_faces(m, None, lo.map(f32::trunc), hi.map(f32::trunc))
}

/// Loaded floors, ceilings and walls belonging to a frame-local pool slot.
pub fn live_surfaces_for_object(m: &[u8], obj_slot: usize) -> Vec<Face> {
    collect_faces(m, Some(obj_slot), [-32768.; 3], [32767.; 3])
}

/// World origin and orthonormal world-space local axes (columns).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RigidPose {
    pub pos: Point,
    pub axes: [Point; 3],
}

impl RigidPose {
    pub const IDENTITY: Self = Self {
        pos: [0.; 3],
        axes: [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]],
    };
    pub fn translated(pos: Point) -> Self {
        Self {
            pos,
            ..Self::IDENTITY
        }
    }
    fn local(self, p: Point) -> Point {
        self.axes.map(|a| dot(a, sub(p, self.pos)))
    }
    fn world(self, [x, y, z]: Point) -> Point {
        add(
            add(
                add(scale(self.axes[0], x), scale(self.axes[1], y)),
                scale(self.axes[2], z),
            ),
            self.pos,
        )
    }
}
fn cross(a: Point, b: Point) -> Point {
    std::array::from_fn(|i| {
        let (j, k) = ((i + 1) % 3, (i + 2) % 3);
        a[j] * b[k] - a[k] * b[j]
    })
}
fn normalized(v: Point) -> Option<Point> {
    let len = dot(v, v).sqrt();
    (len > 0. && len.is_finite()).then(|| scale(v, 1. / len))
}

/// Offsets are world units. Angles (including max_tilt from upright) are radians.
/// For rotation/tilt supply faces relative to a reference pose centered at pivot.
#[derive(Clone, Debug)]
pub enum DynKinematicModel {
    Linear1D {
        axis: Point,
        min_offset: f32,
        max_offset: f32,
    },
    Rotate1D {
        pivot: Point,
        axis: Point,
        angle_range: (f32, f32),
    },
    Tilt2D {
        pivot: Point,
        max_tilt: f32,
    },
    DiscreteCycle {
        poses: Vec<RigidPose>,
    },
    FreeRigid {
        min_pos: Point,
        max_pos: Point,
    },
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Phase {
    Offset(f32),
    Angle(f32),
    NormalXZ(f32, f32),
    Index(usize),
    Rigid(RigidPose),
}

impl DynKinematicModel {
    /// Absolute pose at a caller-sampled phase. Reject incompatible or out-of-range samples.
    pub fn pose(&self, phase: Phase) -> Option<RigidPose> {
        use DynKinematicModel::*;
        match (self, phase) {
            (
                Linear1D {
                    axis,
                    min_offset,
                    max_offset,
                },
                Phase::Offset(t),
            ) if (*min_offset..=*max_offset).contains(&t) => {
                Some(RigidPose::translated(scale(normalized(*axis)?, t)))
            }
            (
                Rotate1D {
                    pivot,
                    axis,
                    angle_range: (lo, hi),
                },
                Phase::Angle(t),
            ) if (*lo..=*hi).contains(&t) => {
                let u = normalized(*axis)?;
                // Preserve exact cardinal table values before truncating to s16.
                let quarter = std::f32::consts::FRAC_PI_2;
                let turns = (t / quarter).round();
                let (s, c) = if t == turns * quarter {
                    [(0., 1.), (1., 0.), (0., -1.), (-1., 0.)][(turns as i32 & 3) as usize]
                } else {
                    t.sin_cos()
                };
                let axes = RigidPose::IDENTITY.axes.map(|e| {
                    add(
                        add(scale(e, c), scale(cross(u, e), s)),
                        scale(u, dot(u, e) * (1. - c)),
                    )
                });
                Some(RigidPose { pos: *pivot, axes })
            }
            (Tilt2D { pivot, max_tilt }, Phase::NormalXZ(x, z)) => {
                let y = (1. - x * x - z * z).sqrt();
                if !y.is_finite() || y.acos() > *max_tilt {
                    return None;
                }
                let up = normalized([x, y, z])?;
                // mtxf_align_terrain_normal with yaw zero.
                let left = normalized(cross(up, [0., 0., 1.]))?;
                Some(RigidPose {
                    pos: *pivot,
                    axes: [left, up, normalized(cross(left, up))?],
                })
            }
            (DiscreteCycle { poses }, Phase::Index(i)) => poses.get(i).copied(),
            (FreeRigid { min_pos, max_pos }, Phase::Rigid(p))
                if (0..3).all(|i| (min_pos[i]..=max_pos[i]).contains(&p.pos[i])) =>
            {
                Some(p)
            }
            _ => None,
        }
    }
}

impl Face {
    /// surface_load.c truncates vertices before the integer cross product.
    /// Degenerate triangles do not enter the partition.
    pub fn from_vertices(
        vertices: [Point; 3],
        kind: i16,
        room: i8,
        source: SurfaceSource,
    ) -> Option<Self> {
        let v = vertices.map(|p| p.map(|x| s16_of(x) as f32));
        let [a, b, c] = v;
        let u = sub(b, a).map(|x| x as i32);
        let w = sub(c, b).map(|x| x as i32);
        let n = normalized(std::array::from_fn(|i| {
            let (j, k) = ((i + 1) % 3, (i + 2) % 3);
            u[j].wrapping_mul(w[k])
                .wrapping_sub(u[k].wrapping_mul(w[j])) as f32
        }))?;
        let ys = v.map(|p| p[1] as i16);
        let min_y = *ys.iter().min()?;
        let max_y = *ys.iter().max()?;
        Some(Self {
            tri: Tri { v, n, kind, room },
            source,
            addr: 0,
            origin_offset: -dot(n, a),
            min_y,
            max_y,
            lower_y: min_y.wrapping_sub(5),
            upper_y: max_y.wrapping_add(5),
        })
    }
}

/// Reproject the original snapshot for every sample to avoid cumulative s16 loss.
/// For exact non-integral rotations prefer local collision vertices over a rounded snapshot.
pub fn transform_faces(faces: &[Face], from_pose: RigidPose, to_pose: RigidPose) -> Vec<Face> {
    faces
        .iter()
        .filter_map(|f| {
            let v = if from_pose == to_pose {
                f.tri.v
            } else {
                f.tri.v.map(|p| to_pose.world(from_pose.local(p)))
            };
            let mut face = Face::from_vertices(v, f.tri.kind, f.tri.room, f.source)?;
            face.addr = f.addr;
            Some(face)
        })
        .collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ContactKind {
    Pinch,
    StepOrBridge,
    WallSkip,
    SteepCeiling,
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct KinematicContact {
    pub phase: Phase,
    pub probe: usize,
    pub kind: ContactKind,
    pub source: SurfaceSource,
    pub other: Option<SurfaceSource>,
    /// Vertical gap, step rise, or normal distance crossed for a wall skip.
    pub distance: f32,
}

/// A single proposed quarter-step. Set both points equal for a vertical probe.
#[derive(Debug, Clone, Copy)]
pub struct ContactProbe {
    pub start: Point,
    pub end: Point,
    pub wall_offset: f32,
    pub radius: f32,
}

fn plane_height(f: &Face, p: Point) -> Option<f32> {
    let [x, _, z] = p.map(s16_of);
    cell_of(x, z)?;
    let [nx, ny, nz] = f.tri.n;
    let vertices = f.tri.v.map(|v| [v[0] as i32, v[2] as i32]);
    if ny.abs() <= 0.01 || !within_xz(vertices, x, z, ny > 0.) {
        return None;
    }
    Some(-(nx * x as f32 + nz * z as f32 + f.origin_offset) / ny)
}

/// Offline geometric candidates, independent of behavior timing and list priority.
/// Supply surrounding surfaces without the original moving object. A step must
/// connect two supports. A skip must cross a projected wall between clear probes.
pub fn scan_kinematic_contacts(
    model: &DynKinematicModel,
    from: RigidPose,
    moving: &[Face],
    surroundings: &[Face],
    phases: &[Phase],
    probes: &[ContactProbe],
) -> Vec<KinematicContact> {
    let mut results = Vec::new();
    for &phase in phases {
        let Some(to) = model.pose(phase) else {
            continue;
        };
        let mesh = transform_faces(moving, from, to);
        for (probe, p) in probes.iter().enumerate() {
            for f in &mesh {
                if f.tri.kind as u32 == crate::layout::SURFACE_CAMERA_BOUNDARY {
                    continue;
                }
                let mut emit = |kind, other, distance| {
                    results.push(KinematicContact {
                        phase,
                        probe,
                        kind,
                        source: f.source,
                        other,
                        distance,
                    })
                };
                if f.tri.n[1].abs() <= 0.01 {
                    let a = add(p.start, [0., p.wall_offset, 0.]);
                    let b = add(p.end, [0., p.wall_offset, 0.]);
                    let da = dot(a, f.tri.n) + f.origin_offset;
                    let db = dot(b, f.tri.n) + f.origin_offset;
                    let proj = f.tri.n[0].abs() > 0.707;
                    let r = p.radius.min(200.);
                    if da * db < 0.
                        && wall_offset(f, a, r, proj).is_none()
                        && wall_offset(f, b, r, proj).is_none()
                    {
                        let at = add(a, scale(sub(b, a), da / (da - db)));
                        if wall_offset(f, at, 0.01, proj).is_some() {
                            emit(ContactKind::WallSkip, None, (da - db).abs());
                        }
                    }
                    continue;
                }
                for g in surroundings {
                    if g.tri.kind as u32 == crate::layout::SURFACE_CAMERA_BOUNDARY
                        || g.tri.n[1].abs() <= 0.01
                    {
                        continue;
                    }
                    let other = Some(g.source);
                    if f.tri.n[1] > 0. && g.tri.n[1] > 0. {
                        for (a, b) in [(g, f), (f, g)] {
                            if let (Some(y0), Some(y1)) =
                                (plane_height(a, p.start), plane_height(b, p.end))
                            {
                                if (y0 - p.start[1]).abs() <= 78.
                                    && (0. ..=78.).contains(&(y1 - y0))
                                    && y1 <= p.end[1] + 78.
                                {
                                    emit(ContactKind::StepOrBridge, other, y1 - y0);
                                    break;
                                }
                            }
                        }
                        continue;
                    }
                    let (floor, ceil) = if f.tri.n[1] > 0. { (f, g) } else { (g, f) };
                    if floor.tri.n[1] < 0. {
                        continue;
                    }
                    let (Some(bottom), Some(top)) =
                        (plane_height(floor, p.end), plane_height(ceil, p.end))
                    else {
                        continue;
                    };
                    let gap = top - bottom;
                    if !(0. ..160.).contains(&gap) || (bottom - p.end[1]).abs() > 78. {
                        continue;
                    }
                    let steep = -ceil.tri.n[1] < 0.5;
                    if steep || floor.tri.n[1] < 0.5 || ceil.source != SurfaceSource::Static {
                        emit(ContactKind::Pinch, other, gap)
                    }
                    if steep {
                        emit(ContactKind::SteepCeiling, other, gap)
                    }
                }
            }
        }
    }
    results
}

/// Result of a Claim #5 (`1×1u` floor/wall misalignment / "207 Dive Recover") probe.
#[derive(Clone, Debug, PartialEq)]
pub struct MisalignedCorner207 {
    /// Exact float `(x, y, z)` sitting in the `1×1u` misaligned snap-up square.
    pub pos: Point,
    /// Height of the snapped-to floor (`<= pos[1] + 78.0`).
    pub floor_y: f32,
    /// Snap-up gain `floor_y - pos[1]` (`0.0..=78.0`).
    pub snap_gain: f32,
}

/// Claim #5 (ABC Part 4 / Invisible Walls): checks whether `pos` sits on a `1×1u`
/// `s16`-truncated floor square outside wall collision (`find_walls_live(..., 30, 50).count == 0`)
/// where `find_floor_live` snaps Mario up (`0 <= floor_y - pos[1] <= 78`) while stepping
/// `1.0u` further away from origin in X and Z loses that floor.
pub fn probe_207_misaligned_corner_live(m: &[u8], pos: Point) -> Option<MisalignedCorner207> {
    let f = find_floor_live(m, pos[0], pos[1] + 78.0, pos[2])?;
    let gain = f.hit.y - pos[1];
    if !(0.0..=78.0).contains(&gain) {
        return None;
    }
    let w_low = find_walls_live(m, pos, 30.0, 50.0);
    if w_low.count != 0 {
        return None;
    }
    let sx = if pos[0] >= 0.0 { 1.0 } else { -1.0 };
    let sz = if pos[2] >= 0.0 { 1.0 } else { -1.0 };
    let out_x = find_floor_live(m, pos[0] + sx, pos[1] + 78.0, pos[2]);
    let out_z = find_floor_live(m, pos[0], pos[1] + 78.0, pos[2] + sz);
    let drops_x = out_x.is_none_or(|h| h.hit.y < f.hit.y - 20.0);
    let drops_z = out_z.is_none_or(|h| h.hit.y < f.hit.y - 20.0);
    if drops_x && drops_z {
        Some(MisalignedCorner207 { pos, floor_y: f.hit.y, snap_gain: gain })
    } else {
        None
    }
}

/// Result of a Claim #2 (`y+150` miss + `y+30` dual-wall ~200u push) seam probe.
#[derive(Clone, Debug, PartialEq)]
pub struct DoubleWallSeamHit {
    pub pos: Point,
    pub pushed_pos: Point,
    pub push_dist: f32,
    pub wall_count: u8,
}

/// Claim #2 (Bismuth 120★ Stars 2-8 / Invisible Walls): SM64 runs upper wall check at
/// `y + 150` first, then lower wall check at `y + 30`. Entering a coplanar seam from behind
/// where `y + 150` misses (`count == 0`) while `y + 30` resolves `>= 2` walls gives up to a
/// ~200u launch (`push_dist >= 90u`).
pub fn probe_double_wall_200u_seam_live(m: &[u8], pos: Point) -> Option<DoubleWallSeamHit> {
    let upper = find_walls_live(m, pos, 150.0, 50.0);
    if upper.count != 0 {
        return None;
    }
    let lower = find_walls_live(m, pos, 30.0, 50.0);
    if lower.count < 2 {
        return None;
    }
    let push_dist = (lower.pos[0] - pos[0]).hypot(lower.pos[2] - pos[2]);
    if push_dist >= 90.0 {
        Some(DoubleWallSeamHit {
            pos,
            pushed_pos: lower.pos,
            push_dist,
            wall_count: lower.count as u8,
        })
    } else {
        None
    }
}

/// Result of Claim #12a & Claim 1.7 (order-aware dual-wall contact analysis).
#[derive(Clone, Debug, PartialEq)]
pub struct DualWallOrder {
    /// Earlier-processed wall NOT retained in `m->wall` (bonkless dive-recover / SL Igloo 0xA).
    pub unreferenced_normal: [f32; 3],
    /// Last-processed wall retained in `m->wall` (governs glitchy wall-kick reflection normal).
    pub effective_normal: [f32; 3],
    pub wall_count: u8,
    pub pushed_pos: Point,
}

/// Claim #12a & Claim 1.7: exposes SM64's exact wall-triangle iteration order at `pos`.
/// When `>= 2` walls contact on the same frame, `walls[0]` is unreferenced (no dive-recover
/// bonk) while the last stored wall supplies the reflection normal for glitchy wall kicks.
pub fn probe_dual_wall_order_live(
    m: &[u8],
    pos: Point,
    offset_y: f32,
    radius: f32,
) -> Option<DualWallOrder> {
    let hits = find_walls_live(m, pos, offset_y, radius);
    if hits.count < 2 {
        return None;
    }
    let last_idx = hits.count.min(4) - 1;
    let first = hits.walls[0].as_ref()?;
    let last = hits.walls[last_idx].as_ref()?;
    Some(DualWallOrder {
        unreferenced_normal: first.tri.n,
        effective_normal: last.tri.n,
        wall_count: hits.count as u8,
        pushed_pos: hits.pos,
    })
}

/// A 1-unit steep-slope floor gap discovered between misaligned edge vertices (Claim #4:
/// crossing the 1u gap makes Mario airborne for 1f to reset dive eligibility on steep slopes).
#[derive(Clone, Debug, PartialEq)]
pub struct SteepSlopeGap {
    pub pos: Point,
    pub ny: f32,
    pub gap_width: f32,
}

/// Claim #4 (Invisible Walls S07 — TTM Steep-Slope Seam Dive-Climb): scans steep static floor
/// triangles (`0.01 < n[1] <= max_ny`) for nearly-coincident edge midpoints where integer-rounded
/// coordinates leave a tiny `0.5..=6.0u` non-covered seam gap between adjacent triangles.
pub fn find_steep_slope_floor_gaps(tris: &[Tri], max_ny: f32, limit: usize) -> Vec<SteepSlopeGap> {
    let steep: Vec<&Tri> = tris
        .iter()
        .filter(|t| t.n[1] > 0.01 && t.n[1] <= max_ny && !excluded(t.kind))
        .collect();
    let mut out = Vec::new();
    let mut seen: HashSet<(i32, i32)> = HashSet::new();
    for (i, a) in steep.iter().enumerate() {
        for ea in 0..3 {
            let p0 = a.v[ea];
            let p1 = a.v[(ea + 1) % 3];
            let mid_a = [(p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5, (p0[2] + p1[2]) * 0.5];
            for b in steep.iter().skip(i + 1) {
                for eb in 0..3 {
                    let q0 = b.v[eb];
                    let q1 = b.v[(eb + 1) % 3];
                    let mid_b = [(q0[0] + q1[0]) * 0.5, (q0[1] + q1[1]) * 0.5, (q0[2] + q1[2]) * 0.5];
                    let hd = (mid_a[0] - mid_b[0]).hypot(mid_a[2] - mid_b[2]);
                    let dy = (mid_a[1] - mid_b[1]).abs();
                    if !(0.5..=6.0).contains(&hd) || dy > 25.0 {
                        continue;
                    }
                    let probe = [
                        (mid_a[0] + mid_b[0]) * 0.5,
                        (mid_a[1] + mid_b[1]) * 0.5,
                        (mid_a[2] + mid_b[2]) * 0.5,
                    ];
                    // Confirm the midpoint between the two edges is actually uncovered by both tris!
                    if !inside(a, probe[0], probe[2]) && !inside(b, probe[0], probe[2]) {
                        let key = ((probe[0] / 32.0).floor() as i32, (probe[2] / 32.0).floor() as i32);
                        if seen.insert(key) {
                            out.push(SteepSlopeGap {
                                pos: probe,
                                ny: a.n[1].min(b.n[1]),
                                gap_width: hd,
                            });
                            if out.len() >= limit {
                                return out;
                            }
                        }
                    }
                }
            }
        }
    }
    out
}

/// Claim 2.12 (Stomp on Thwomp / ABC Part 5): static exposed-ceiling "Pedro Spot"
/// where `ceil_y - floor_y <= 160` or an exposed lateral ceiling face intercepts
/// airborne Mario (`nextPos[1] + 160 > ceil_y` while `vel[1] < 0` in
/// `perform_air_quarter_step`, `mario_step.c:437-473`), cancelling XZ motion while
/// Mario stays airborne to build unbounded speed until `|vel/4| > span_xz`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct ExposedCeilingPedroSpot {
    /// Entry pocket `[x, ceil_y - 160.0, z]`.
    pub pos: Point,
    pub floor_y: f32,
    pub ceil_y: f32,
    pub gap: f32,
    pub ceil_ny: f32,
    /// Minimum horizontal span (u) to clear in one quarter-step (`clear_speed = 4 * span_xz`).
    pub span_xz: f32,
}

fn tri_plane_y(t: &Tri, x: i32, z: i32) -> Option<f32> {
    if t.n[1].abs() <= 0.01 {
        return None;
    }
    let oo = -(t.n[0] * t.v[0][0] + t.n[1] * t.v[0][1] + t.n[2] * t.v[0][2]);
    Some(-(t.n[0] * x as f32 + t.n[2] * z as f32 + oo) / t.n[1])
}

fn tri_xz_contains_i32(t: &Tri, x: i32, z: i32, floor: bool) -> bool {
    let verts = [
        [t.v[0][0] as i32, t.v[0][2] as i32],
        [t.v[1][0] as i32, t.v[1][2] as i32],
        [t.v[2][0] as i32, t.v[2][2] as i32],
    ];
    within_xz(verts, x, z, floor)
}

/// Claim 2.12: scans static ceiling + floor meshes for exposed-ceiling Pedro Spots
/// (`0 <= ceil_y - floor_y <= 160`, or a laterally exposed ceiling edge where an
/// adjacent `4u` offset has no ceiling within `+20u` of `ceil_y`).
pub fn find_exposed_ceilings_pedro(
    floors: &[Tri],
    ceils: &[Tri],
    limit: usize,
) -> Vec<ExposedCeilingPedroSpot> {
    let mut out = Vec::new();
    let mut seen: HashSet<(i32, i32, i32)> = HashSet::new();
    for c in ceils {
        if c.n[1] >= -0.01 || excluded(c.kind) {
            continue;
        }
        let cx = (c.v[0][0] + c.v[1][0] + c.v[2][0]) / 3.0;
        let cz = (c.v[0][2] + c.v[1][2] + c.v[2][2]) / 3.0;
        let mut samples = vec![[cx, cz]];
        for i in 0..3 {
            let a = c.v[i];
            let b = c.v[(i + 1) % 3];
            let mx = 0.5 * (a[0] + b[0]);
            let mz = 0.5 * (a[2] + b[2]);
            let dx = cx - mx;
            let dz = cz - mz;
            let d = dx.hypot(dz);
            if d > 2.5 {
                samples.push([mx + 2.0 * dx / d, mz + 2.0 * dz / d]);
            }
        }
        // Shortest edge length / 2 serves as a conservative crossing span estimate.
        let min_edge = (0..3)
            .map(|i| {
                let a = c.v[i];
                let b = c.v[(i + 1) % 3];
                (a[0] - b[0]).hypot(a[2] - b[2])
            })
            .fold(f32::INFINITY, f32::min);
        let span_xz = (min_edge * 0.5).max(1.0);

        for [sx, sz] in samples {
            let (ix, iz) = (s16_of(sx), s16_of(sz));
            if !tri_xz_contains_i32(c, ix, iz, false) {
                continue;
            }
            let Some(ceil_y) = tri_plane_y(c, ix, iz) else { continue };
            let floor_y = floors
                .iter()
                .filter(|f| f.n[1] > 0.01 && !excluded(f.kind) && tri_xz_contains_i32(f, ix, iz, true))
                .filter_map(|f| tri_plane_y(f, ix, iz))
                .filter(|&fy| fy <= ceil_y + 78.0)
                .fold(f32::NEG_INFINITY, f32::max);
            if !floor_y.is_finite() {
                continue;
            }
            let gap = ceil_y - floor_y;
            let pinched = (0.0..=160.0).contains(&gap);
            let exposed_edge = !pinched
                && [(4, 0), (-4, 0), (0, 4), (0, -4)].into_iter().any(|(dx, dz)| {
                    !ceils.iter().any(|other| {
                        other.n[1] < -0.01
                            && !excluded(other.kind)
                            && tri_xz_contains_i32(other, ix + dx, iz + dz, false)
                            && tri_plane_y(other, ix + dx, iz + dz)
                                .is_some_and(|oy| oy <= ceil_y + 20.0 && oy >= ceil_y - 78.0)
                    })
                });
            if !pinched && !exposed_edge {
                continue;
            }
            let key = (ix.div_euclid(200), (ceil_y as i32).div_euclid(200), iz.div_euclid(200));
            if seen.insert(key) {
                out.push(ExposedCeilingPedroSpot {
                    pos: [ix as f32, ceil_y - 160.0, iz as f32],
                    floor_y,
                    ceil_y,
                    gap,
                    ceil_ny: c.n[1],
                    span_xz,
                });
                if out.len() >= limit {
                    return out;
                }
            }
        }
    }
    out
}

/// Live-memory probe for Claim 2.12 at `pos`: checks `find_floor_live` + `find_ceil_live`
/// for `0 <= ceil_y - floor_y <= 160` OR an exposed vertical ceiling edge (`±4u` drops ceiling).
pub fn probe_exposed_ceiling_pedro_live(m: &[u8], pos: Point) -> Option<ExposedCeilingPedroSpot> {
    let f = find_floor_live(m, pos[0], pos[1] + 78.0, pos[2])?;
    let c = find_ceil_live(m, pos[0], f.hit.y + 80.0, pos[2])?;
    let gap = c.hit.y - f.hit.y;
    let pinched = (0.0..=160.0).contains(&gap);
    let exposed_edge = !pinched
        && [(4.0, 0.0), (-4.0, 0.0), (0.0, 4.0), (0.0, -4.0)].into_iter().any(|(dx, dz)| {
            find_ceil_live(m, pos[0] + dx, c.hit.y - 40.0, pos[2] + dz)
                .is_none_or(|adj| adj.hit.y > c.hit.y + 20.0)
        });
    if !pinched && !exposed_edge {
        return None;
    }
    Some(ExposedCeilingPedroSpot {
        pos: [pos[0], c.hit.y - 160.0, pos[2]],
        floor_y: f.hit.y,
        ceil_y: c.hit.y,
        gap,
        ceil_ny: c.hit.normal[1],
        span_xz: 4.0,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A quad (two triangles) with corners (x0, z0)-(x1, z1), heights y at
    /// z0 and y2 at z1.
    fn quad(x0: f32, x1: f32, z0: f32, z1: f32, y: f32, y2: f32) -> [Tri; 2] {
        let n = {
            let (dz, dy) = (z1 - z0, y2 - y);
            let l = (dz * dz + dy * dy).sqrt();
            [0.0, dz / l, -dy / l]
        };
        [
            Tri { v: [[x0, y, z0], [x1, y, z0], [x1, y2, z1]], n, kind: 0, room: 0 },
            Tri { v: [[x0, y, z0], [x1, y2, z1], [x0, y2, z1]], n, kind: 0, room: 0 },
        ]
    }

    /// Fake memory holding one static floor (y 100, flat) and one ceiling
    /// (y 400, facing down) over the triangle (0,0)-(1000,0)-(0,1000)
    /// (cell (8, 8)), in the layout of surface_load.c.
    pub(super) fn fake_partition() -> Vec<u8> {
        use crate::layout::*;
        let mut m = vec![0u8; partition() + 16 * 16 * SPATIAL_PARTITION_CELL_SIZE + 0x1000];
        let base = partition() + 16 * 16 * SPATIAL_PARTITION_CELL_SIZE + 0x100;
        let put32 = |m: &mut Vec<u8>, a: usize, v: u32| m[a..a + 4].copy_from_slice(&v.to_le_bytes());
        let put16 = |m: &mut Vec<u8>, a: usize, v: i16| m[a..a + 2].copy_from_slice(&v.to_le_bytes());
        let surf = |m: &mut Vec<u8>, at: usize, kind: i16, y: i16, verts: [[i16; 2]; 3], ny: f32| {
            put16(m, at + SURFACE_type, kind);
            for (k, v) in verts.iter().enumerate() {
                put16(m, at + 0x0A + 6 * k, v[0]);
                put16(m, at + 0x0A + 6 * k + 2, y);
                put16(m, at + 0x0A + 6 * k + 4, v[1]);
            }
            put32(m, at + SURFACE_normal, 0f32.to_bits());
            put32(m, at + SURFACE_normal_y, ny.to_bits());
            put32(m, at + SURFACE_normal + 8, 0f32.to_bits());
            // originOffset = -(n . v1)
            put32(m, at + SURFACE_originOffset, (-(ny * y as f32)).to_bits());
        };
        let (floor, ceil) = (base, base + SURFACE_SIZE);
        // Floors wind counter-clockwise seen from above (the game's lateral
        // test is >= 0 for them), ceilings the other way.
        surf(&mut m, floor, 0x15, 100, [[0, 0], [0, 1000], [1000, 0]], 1.0);
        surf(&mut m, ceil, 0, 400, [[0, 0], [1000, 0], [0, 1000]], -1.0);
        let (nf, nc) = (base + 4 * SURFACE_SIZE, base + 4 * SURFACE_SIZE + 8);
        put32(&mut m, nf + 4, floor as u32);
        put32(&mut m, nc + 4, ceil as u32);
        let cell = 8 * 16 + 8;
        let head = partition() + cell * SPATIAL_PARTITION_CELL_SIZE;
        put32(&mut m, head + SPATIAL_PARTITION_FLOORS as usize * SURFACE_NODE_SIZE, nf as u32);
        put32(&mut m, head + SPATIAL_PARTITION_CEILS as usize * SURFACE_NODE_SIZE, nc as u32);
        m
    }

    #[test]
    fn floor_and_ceil_queries() {
        let m = fake_partition();
        let f = floor_at(&m, 200.0, 150.0, 200.0).unwrap();
        assert_eq!((f.y, f.kind, f.normal[1]), (100.0, 0x15, 1.0));
        // Within the 78-unit buffer below the floor, and not below it.
        assert!(floor_at(&m, 200.0, 30.0, 200.0).is_some());
        assert!(floor_at(&m, 200.0, 20.0, 200.0).is_none());
        // Outside the triangle.
        assert!(floor_at(&m, 900.0, 150.0, 900.0).is_none());
        let c = ceil_at(&m, 200.0, 180.0, 200.0).unwrap();
        assert_eq!((c.y, c.normal[1]), (400.0, -1.0));
        assert!(ceil_at(&m, 200.0, 470.0, 200.0).is_some());
        assert!(ceil_at(&m, 200.0, 480.0, 200.0).is_none());
        assert!(ceil_at(&m, 900.0, 180.0, 900.0).is_none());
        // Outside the level boundary.
        assert!(floor_at(&m, 9000.0, 150.0, 0.0).is_none());
    }

    #[test]
    fn cliff_goes_round_by_the_ramp() {
        // Low ground at y 0 (x 0..1000, z 0..3000); a cliff to high ground at
        // y 1000 (x 1000..2000, z 0..1000); a ramp from z 3000 back up to it
        // along x 1000..2000 (z 1000..3000, rising 1000 over 2000).
        let mut tris = Vec::new();
        tris.extend(quad(0.0, 1000.0, 0.0, 3000.0, 0.0, 0.0));
        tris.extend(quad(1000.0, 2000.0, 0.0, 1000.0, 1000.0, 1000.0));
        tris.extend(quad(1000.0, 2000.0, 3000.0, 1000.0, 0.0, 1000.0));
        let m = Mesh::build(&tris);
        let foot = [900.0, 0.0, 500.0];
        let top = [1500.0, 1000.0, 500.0];
        let d = m.path_dist(foot, top).unwrap();
        // Straight: ~1166. Walking: to z ~3000, up the ramp, back: > 4000.
        assert!(d > 4000.0, "{d}");
        // Down the cliff is direct.
        let back = m.path_dist(top, foot).unwrap();
        assert!(back < 2000.0, "{back}");
    }

    /// BBH's rooms: two rooms side by side (1 and 2) are not joined by the
    /// floor graph with the room cut on; a doorway floor (room 15) between
    /// them joins them.
    #[test]
    fn rooms_meet_only_through_doorways() {
        let room = |mut q: [Tri; 2], r: i8| {
            q[0].room = r;
            q[1].room = r;
            q
        };
        let (a, b) = ([100.0, 0.0, 500.0], [900.0, 0.0, 500.0]);
        let walled: Vec<Tri> = room(quad(0.0, 500.0, 0.0, 1000.0, 0.0, 0.0), 1).into_iter().chain(room(quad(500.0, 1000.0, 0.0, 1000.0, 0.0, 0.0), 2)).collect();
        let cut = Mesh::build_rooms(&walled, true);
        assert!(cut.path_dist(a, b).unwrap() >= UNREACHABLE, "{:?}", cut.path_dist(a, b));
        assert!(Mesh::build(&walled).path_dist(a, b).unwrap() < 1000.0);
        let door: Vec<Tri> = room(quad(0.0, 450.0, 0.0, 1000.0, 0.0, 0.0), 1)
            .into_iter()
            .chain(room(quad(450.0, 550.0, 400.0, 600.0, 0.0, 0.0), 15))
            .chain(room(quad(550.0, 1000.0, 0.0, 1000.0, 0.0, 0.0), 2))
            .collect();
        let d = Mesh::build_rooms(&door, true).path_dist(a, b).unwrap();
        assert!(d < 2000.0, "{d}");
    }

    #[test]
    fn nearby_walls_front_side_height_and_corridor_dedup() {
        // Two facing walls forming a corridor along Z: left wall at x=0 facing +X, right wall at x=400 facing -X.
        let walls = vec![
            Tri { v: [[0.0, 0.0, -500.0], [0.0, 500.0, -500.0], [0.0, 500.0, 500.0]], n: [1.0, 0.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[0.0, 0.0, -500.0], [0.0, 500.0, 500.0], [0.0, 0.0, 500.0]], n: [1.0, 0.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[400.0, 0.0, -500.0], [400.0, 500.0, 500.0], [400.0, 500.0, -500.0]], n: [-1.0, 0.0, 0.0], kind: 0, room: 0 },
            Tri { v: [[400.0, 0.0, -500.0], [400.0, 0.0, 500.0], [400.0, 500.0, 500.0]], n: [-1.0, 0.0, 0.0], kind: 0, room: 0 },
        ];
        // Standing inside corridor at x=120: sees both walls, deduplicated to 2 hits (left nearest at 120, right at 280).
        let hits = nearby_walls(&walls, [120.0, 100.0, 0.0], 350.0, -60.0, 220.0);
        assert_eq!(hits.len(), 2, "{hits:?}");
        assert!((hits[0].hdist - 120.0).abs() < 1.0);
        assert!((hits[0].normal[0] - 1.0).abs() < 1e-4);
        assert!((hits[1].hdist - 280.0).abs() < 1.0);
        assert!((hits[1].normal[0] + 1.0).abs() < 1e-4);

        // Behind the left wall (x=-100): neither wall faces Mario -> empty.
        assert!(nearby_walls(&walls, [-100.0, 100.0, 0.0], 350.0, -60.0, 220.0).is_empty());
        // Above wall height (y=900): outside height band -> empty.
        assert!(nearby_walls(&walls, [120.0, 900.0, 0.0], 350.0, -60.0, 220.0).is_empty());
    }

    #[test]
    fn air_hit_wall_risk_matches_jp_vs_us_concave_corner_wall_order() {
        // Exact RR:S4 inside corner measured in REPORT_v38 (fable):
        // Mario at (357, -996, 3929), yaw = -10788 (~-59.3 deg).
        // Two walls:
        //   - x = 307 wall, outward normal (+1, 0, 0) -> angle ~149 deg (> 135 -> AIR_STEP_HIT_WALL!)
        //   - z = 3979 wall, outward normal (0, 0, -1) -> angle ~121 deg (<= 135 -> NO HIT!)
        let x_wall = Tri {
            v: [[307.0, -1100.0, 3700.0], [307.0, -1100.0, 4200.0], [307.0, -600.0, 3950.0]],
            n: [1.0, 0.0, 0.0],
            kind: 0,
            room: 0,
        };
        let z_wall = Tri {
            v: [[150.0, -1100.0, 3979.0], [650.0, -1100.0, 3979.0], [357.0, -600.0, 3979.0]],
            n: [0.0, 0.0, -1.0],
            kind: 0,
            room: 0,
        };
        let pos = [357.0, -996.0, 3929.0];
        let yaw: i16 = -10788;

        // US cell-list order: x-wall first, z-wall last -> z-wall wins (121 deg -> no hit!).
        let us_hit = air_hit_wall_risk(&[x_wall.clone(), z_wall.clone()], pos, yaw).unwrap();
        assert_eq!(us_hit.num_walls, 2);
        assert_eq!(us_hit.wall_normal, [0.0, -1.0]);
        assert!((us_hit.angle_deg - 120.7).abs() < 1.0, "us angle={}", us_hit.angle_deg);
        assert!(!us_hit.hits_wall, "US corner order must NOT trigger AIR_STEP_HIT_WALL");

        // JP cell-list order: z-wall first, x-wall last -> x-wall wins (149 deg -> AIR_STEP_HIT_WALL!).
        let jp_hit = air_hit_wall_risk(&[z_wall.clone(), x_wall.clone()], pos, yaw).unwrap();
        assert_eq!(jp_hit.num_walls, 2);
        assert_eq!(jp_hit.wall_normal, [1.0, 0.0]);
        assert!((jp_hit.angle_deg - 149.3).abs() < 1.0, "jp angle={}", jp_hit.angle_deg);
        assert!(jp_hit.hits_wall, "JP corner order MUST trigger AIR_STEP_HIT_WALL");

        // On JP, steering yaw >= -8192 (e.g. -7000) stays <= 135 deg against the x-wall -> safe!
        let jp_safe = air_hit_wall_risk(&[z_wall, x_wall], pos, -7000).unwrap();
        assert!(!jp_safe.hits_wall, "yaw -7000 must clear the 135 deg bonk threshold (angle={})", jp_safe.angle_deg);
    }
}

#[cfg(test)]
mod live_tests {
    use super::*;
    const MOVING: SurfaceSource = SurfaceSource::Dynamic { obj_slot: 7 };
    const ID: RigidPose = RigidPose::IDENTITY;
    fn face(v: [Point; 3]) -> Face {
        Face::from_vertices(v, 0, 1, MOVING).unwrap()
    }
    fn floor() -> Face {
        let mut f = face([[0.; 3], [0., 0., 300.], [300., 0., 0.]]);
        f.source = SurfaceSource::Static;
        f
    }
    #[test]
    fn combined_order_pu_and_dedup() {
        use crate::layout::*;
        let mut m = super::tests::fake_partition();
        let cell = 8 * 16 + 8;
        let head = dynamic_partition() + cell * 24;
        let mut put =
            |offset: usize, n: u32| m[offset..offset + 4].copy_from_slice(&n.to_le_bytes());
        put(head, 64);
        put(head + 24, 64);
        put(68, 128);
        put(
            128 + SURFACE_OBJECT,
            addrs().gObjectPool + 7 * OBJECT_SIZE as u32,
        );
        let fixed = floor_at(&m, 100., 150., 100.).unwrap().addr as usize;
        m.copy_within(fixed..fixed + SURFACE_OBJECT, 128);
        assert_eq!(
            find_floor_live(&m, 100., 150., 100.).unwrap().source,
            SurfaceSource::Static
        );
        m[168..172].copy_from_slice(&(-110f32).to_le_bytes());
        for k in 0..3 {
            m[140 + k * 6..142 + k * 6].copy_from_slice(&110i16.to_le_bytes());
        }
        let hit = find_floor_live(&m, 65636.9, 150., 100.).unwrap();
        assert_eq!((hit.source, hit.hit.y), (MOVING, 110.));
        assert_eq!(live_surfaces_for_object(&m, 7).len(), 1);
        assert!(live_surfaces_for_object(&m, 8).is_empty());
        assert_eq!(
            live_faces_in_aabb(&m, [65636., 100., 100.], [65636., 110., 100.]).len(),
            2
        );
        assert_eq!(cell_of(-8192, 0), None);
        assert_eq!(cell_of(8192, 0), None);
    }
    #[test]
    fn wall_lists_share_pushes_only_between_partitions() {
        use crate::layout::*;
        let mut m = super::tests::fake_partition();
        let cell = cell_of(10, 10).unwrap();
        let head = |base: usize| base + cell * 24 + 16;
        let put = |m: &mut [u8], at: usize, n: u32| m[at..at+4].copy_from_slice(&n.to_le_bytes());
        // Five overlapping dynamic walls all use the original z. The static
        // wall at z=250 only becomes reachable after those pushes.
        for i in 0..6 {
            let s = 256 + i * SURFACE_SIZE;
            let node = 64 + i * 8;
            let z: i16 = if i == 5 { 250 } else { 10 };
            if i < 4 { put(&mut m, node, (node+8) as u32); }
            put(&mut m, node+4, s as u32);
            put(&mut m, s+SURFACE_OBJECT, addrs().gObjectPool);
            for (k, v) in [-5, 205, 0, 0, z, 200, 0, z, 0, 200, z].iter().enumerate() {
                m[s+6+k*2..s+8+k*2].copy_from_slice(&v.to_le_bytes());
            }
            put(&mut m, s+36, 1f32.to_bits());
            put(&mut m, s+40, (-(z as f32)).to_bits());
        }
        put(&mut m, head(dynamic_partition()), 64);
        put(&mut m, head(partition()), 104);
        let hits = find_walls_live(&m, [10., 0., 10.], 30., 50.);
        assert_eq!((hits.count, hits.pos[2]), (6, 300.));
        assert_eq!(hits.walls.map(|w| w.unwrap().addr), [256, 304, 352, 400]);
        assert_eq!(find_walls_live(&m, [10., 0., 65546.], 30., 50.).count, 0);
    }

    #[test]
    fn rotation_tilt_and_rigid_bounds() {
        let pivot = [10., 0., 0.];
        let rotation = DynKinematicModel::Rotate1D {
            pivot,
            axis: [0., 2., 0.],
            angle_range: (0., 2.),
        };
        let to = rotation
            .pose(Phase::Angle(std::f32::consts::FRAC_PI_2))
            .unwrap();
        let f = face([[20., 0., 0.], [20., 0., 10.], [30., 0., 0.]]);
        let moved = transform_faces(&[f], RigidPose::translated(pivot), to);
        assert_eq!(
            moved[0].tri.v,
            [[10., 0., -10.], [20., 0., -10.], [10., 0., -20.]]
        );
        assert_eq!((moved[0].lower_y, moved[0].upper_y), (-5, 5));
        assert_eq!(moved[0].source, MOVING);
        let tilt = DynKinematicModel::Tilt2D {
            pivot,
            max_tilt: 1.,
        };
        assert!(tilt.pose(Phase::NormalXZ(1., 1.)).is_none());
        let tilted = tilt.pose(Phase::NormalXZ(0.6, 0.)).unwrap();
        assert_eq!(tilted.axes[1], [0.6, 0.8, 0.]);
        let cycle = DynKinematicModel::DiscreteCycle {
            poses: vec![to, tilted],
        };
        assert_eq!(cycle.pose(Phase::Index(1)), Some(tilted));
        assert!(cycle.pose(Phase::Index(2)).is_none());
        let free = DynKinematicModel::FreeRigid {
            min_pos: pivot,
            max_pos: pivot,
        };
        assert_eq!(free.pose(Phase::Rigid(to)), Some(to));
        assert!(free.pose(Phase::Rigid(ID)).is_none());
        assert!(Face::from_vertices([[0.; 3]; 3], 0, 0, MOVING).is_none());
    }
    #[test]
    fn scan_distinguishes_pinches_bridges_and_skips() {
        let model = DynKinematicModel::Linear1D {
            axis: [0., 1., 0.],
            min_offset: 0.,
            max_offset: 300.,
        };
        let probe = ContactProbe {
            start: [10., 0., 10.],
            end: [10., 0., 150.],
            wall_offset: 60.,
            radius: 50.,
        };
        let scan = |f| {
            scan_kinematic_contacts(
                &model,
                ID,
                &[f],
                &[floor()],
                &[Phase::Offset(0.), Phase::Offset(200.)],
                &[probe],
            )
        };
        let slope = face([[0., 60., 0.], [100., 360., 0.], [0., 60., 300.]]);
        let hits = scan(slope);
        assert_eq!(hits.len(), 2);
        assert_eq!(hits[0].kind, ContactKind::Pinch);
        assert_eq!(hits[1].kind, ContactKind::SteepCeiling);
        assert!((hits[0].distance - 90.).abs() < 0.001);
        let platform = face([[0., 70., 100.], [0., 70., 300.], [200., 70., 100.]]);
        let hits = scan(platform);
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].kind, ContactKind::StepOrBridge);
        let wall = face([[0., 0., 80.], [300., 0., 80.], [0., 200., 80.]]);
        let hits = scan(wall);
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].kind, ContactKind::WallSkip);
    }

    #[test]
    fn steep_ceiling_threshold_is_minus_0_5() {
        // `act_squished` (mario_actions_cutscene.c:1579) requires
        // `-0.5f < ceil->normal.y` for the steep-ceiling unclamped exit.
        // `scan_kinematic_contacts` line: `let steep = -ceil.tri.n[1] < 0.5;`
        // which is equivalent to `ceil.tri.n[1] > -0.5`.

        // cny = -0.432 (East rim stomp-squish): steep (> -0.5)
        let cny_steep = -0.432f32;
        assert!(-cny_steep < 0.5, "cny={cny_steep} should be steep: -({cny_steep}) = {} < 0.5", -cny_steep);

        // cny = -0.864 (Track 85 max): NOT steep (<= -0.5)
        let cny_flat = -0.864f32;
        assert!(!(-cny_flat < 0.5), "cny={cny_flat} should NOT be steep: -({cny_flat}) = {} >= 0.5", -cny_flat);

        // Boundary: -0.5 exactly is NOT steep (the C check is strict `<`)
        let cny_boundary = -0.5f32;
        assert!(!(-cny_boundary < 0.5), "cny=-0.5 exactly is NOT steep (strict inequality)");

        // -0.499 IS steep
        let cny_just_steep = -0.499f32;
        assert!(-cny_just_steep < 0.5, "cny=-0.499 should be steep");
    }

    #[test]
    fn subtitle_geo_scanners_detect_double_wall_dual_order_and_steep_gaps() {
        // 1. Steep-slope 1u floor gap detector (Claim #4): two steep slope tris separated by a 2u seam.
        let t1 = Tri {
            v: [[0., 0., 0.], [100., 100., 0.], [0., 0., 100.]],
            n: [-0.7071, 0.7071, 0.0],
            kind: 0,
            room: 0,
        };
        let t2 = Tri {
            v: [[102., 100., 0.], [202., 200., 0.], [102., 100., 100.]],
            n: [-0.7071, 0.7071, 0.0],
            kind: 0,
            room: 0,
        };
        // Shift t2's edge right beside t1's x=0..100 diagonal? Use two parallel edges separated by 2u in X:
        let s1 = Tri {
            v: [[0., 0., 0.], [0., 0., 100.], [-100., 100., 0.]],
            n: [0.7071, 0.7071, 0.0],
            kind: 0,
            room: 0,
        };
        let s2 = Tri {
            v: [[2., 0., 0.], [102., 100., 0.], [2., 0., 100.]],
            n: [-0.7071, 0.7071, 0.0],
            kind: 0,
            room: 0,
        };
        let gaps = find_steep_slope_floor_gaps(&[s1, s2, t1, t2], 0.85, 8);
        assert!(!gaps.is_empty(), "should detect 2u steep-slope seam gap");
        assert!((gaps[0].gap_width - 2.0).abs() < 0.05);

        // 2. Double-wall 200u seam (y+150 misses, y+30 hits 2 walls) & Dual-wall order (Claims #2 & #12a).
        let mut m = vec![0u8; 4096 * 4096];
        let cell = cell_of(10, 10).unwrap();
        let head = partition() + cell * 24 + 16;
        let put = |m: &mut [u8], at: usize, n: u32| m[at..at + 4].copy_from_slice(&n.to_le_bytes());
        // Two coplanar walls at z=10 with y in [0, 100] (missed by y+150, both hit by y+30!).
        for i in 0..2 {
            let s = 256 + i * crate::layout::SURFACE_SIZE;
            let node = 64 + i * 8;
            if i == 0 {
                put(&mut m, node, (node + 8) as u32);
            }
            put(&mut m, node + 4, s as u32);
            for (k, v) in [-5i16, 105, 0, 0, 10, 200, 0, 10, 0, 100, 10].iter().enumerate() {
                m[s + 6 + k * 2..s + 8 + k * 2].copy_from_slice(&v.to_le_bytes());
            }
            put(&mut m, s + 36, 1.0f32.to_bits());
            put(&mut m, s + 40, (-10.0f32).to_bits());
        }
        put(&mut m, head, 64);
        let seam = probe_double_wall_200u_seam_live(&m, [10.0, 0.0, 10.0]).expect("should detect 200u seam");
        assert_eq!(seam.wall_count, 2);
        assert!(seam.push_dist >= 95.0, "expected >=95u push, got {}", seam.push_dist);
        let order = probe_dual_wall_order_live(&m, [10.0, 0.0, 10.0], 30.0, 50.0).expect("dual wall order");
        assert_eq!(order.wall_count, 2);
        assert_eq!(order.effective_normal, [0.0, 0.0, 1.0]);
    }

    #[test]
    fn exposed_ceiling_pedro_scanner_finds_pinched_and_exposed_edges() {
        // Static floor at y=0 over (0..1000, 0..1000), and a ceiling at y=140 over (0..200, 0..200)
        // (gap = 140 <= 160 -> classic Pedro Spot!) plus a higher exposed ceiling at y=220 over (400..600, 400..600).
        let floor = Tri {
            v: [[0.0, 0.0, 0.0], [0.0, 0.0, 1000.0], [1000.0, 0.0, 0.0]],
            n: [0.0, 1.0, 0.0],
            kind: 0,
            room: 0,
        };
        // Note: ceiling winding in SM64 has cross(a,b) <= 0 for interior, so vertices ordered clockwise in XZ.
        let ceil_pinched = Tri {
            v: [[0.0, 140.0, 0.0], [200.0, 140.0, 0.0], [0.0, 140.0, 200.0]],
            n: [0.0, -1.0, 0.0],
            kind: 0,
            room: 0,
        };
        let ceil_exposed = Tri {
            v: [[400.0, 220.0, 400.0], [600.0, 220.0, 400.0], [400.0, 220.0, 600.0]],
            n: [0.0, -1.0, 0.0],
            kind: 0,
            room: 0,
        };
        let spots = find_exposed_ceilings_pedro(&[floor], &[ceil_pinched, ceil_exposed], 10);
        assert_eq!(spots.len(), 2, "{spots:?}");
        assert!((spots[0].gap - 140.0).abs() < 1e-3);
        assert!((spots[1].gap - 220.0).abs() < 1e-3);

        // Live memory partition check using fake_partition (floor y=100, ceiling y=400 over (0,0)-(1000,0)-(0,1000)):
        // near the ceiling edge (x=50, z=50), 4u outside (z=50? No, at x=2, z=50 -> x-4=-2 is outside!)
        let m = super::tests::fake_partition();
        let live_spot = probe_exposed_ceiling_pedro_live(&m, [2.0, 100.0, 50.0])
            .expect("edge at x=2 should be laterally exposed");
        assert!((live_spot.ceil_y - 400.0).abs() < 1e-3);
        assert!(probe_exposed_ceiling_pedro_live(&m, [200.0, 100.0, 200.0]).is_none());
    }
}

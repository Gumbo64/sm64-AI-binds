//! Departure is a moving boundary problem. Materialize the trajectory once
//! at bind time, then score candidate flights without cloning the track.
use super::{
    dyngeo::{TiltingPyramid, TrackStep, WhompKinematics},
    *,
};
mod control;
pub use super::dyngeo::{PhaseControlLever, phase_lever};
pub use control::*;
use geo::{DynKinematicModel, Phase, SurfaceSource};
use obrrt_core::{
    Obj,
    buttons::*,
    layout::*,
    target::{BoundDirective, TargetVolume},
};

#[derive(Clone, Copy, Debug)]
pub struct Sample {
    pub pos: Point,
    pub velocity: Point,
    pub top_y: f32,
    pub edge: Point,
    pub rise: Option<u16>,
    pub exposed: bool,
}

pub struct PlatformForecast {
    slot: u16,
    samples: Vec<Sample>,
}

fn horizontal(v: Point) -> f32 {
    (v[0] * v[0] + v[2] * v[2]).sqrt()
}
fn direction(v: Point) -> Point {
    let d = horizontal(v).max(0.001);
    [v[0] / d, 0., v[2] / d]
}

impl PlatformForecast {
    pub fn at(&self, t: u16) -> Option<Sample> {
        self.samples.get(t as usize).copied()
    }

    /// Strict next-tick boarding for a descending jump onto a translating
    /// lift. Collision moves before Mario's four probes. Test in the current
    /// partition, then return the contact in next tick's world coordinates.
    pub fn coast_board(&self, s: &St, mem: &[u8]) -> Option<Board> {
        if !matches!(s.action, 0x0300_0880 | 0x0300_0881 | 0x0100_0882) || s.vel[1] >= 0. {
            return None;
        }
        let delta = sub(self.at(1)?.pos, self.at(0)?.pos);
        let speed = crate::extra::collectibles::shell_kin::air_step(s.forward_vel, 0., 0.);
        let mut v = scale(quarter_step::direction(s.yaw), speed);
        v[1] = s.vel[1];
        let mut board =
            plan_bare_clip_board(mem, self.slot, sub(s.pos, delta), [v], Approach::Air)?;
        board.pos = add(board.pos, delta);
        Some(board)
    }

    fn push(&mut self, pos: Point, edge: Point, rise: Option<u16>) {
        let velocity = self.samples.last().map_or([0.; 3], |p| sub(pos, p.pos));
        self.samples.push(Sample {
            pos,
            edge,
            velocity,
            top_y: edge[1],
            rise,
            exposed: true,
        });
    }

    pub fn whomp(slot: u16, mut w: WhompKinematics, dest: Point, horizon: u16, gp: bool) -> Self {
        let mut out = Self {
            slot,
            samples: Vec::with_capacity(34 + horizon.min(102) as usize),
        };
        let mut faces = w.faces();
        for t in 0..=horizon {
            // Closest point along the shared back/head edge, inset from the ends.
            let [a, b, ..] = faces.head;
            let v = sub(b, a);
            let edge = add(
                a,
                scale(v, (dot(sub(dest, a), v) / dot(v, v)).clamp(0.04, 0.96)),
            );
            out.push(w.pos, edge, Some(((0x4000 - w.pitch) / 512) as u16));
            if t == horizon {
                break;
            }
            let Some(next) = w.step(t == 0 && gp && w.sub_action == 0) else {
                break;
            };
            faces = next;
        }
        out
    }

    /// Fast snapshot projection under constant contact. Unknown RNG draws
    /// truncate deterministic cycles. Use conditioned for arbitrary scripts,
    /// controller changes, time stops and exact future collision meshes.
    pub fn live(s: &St, mem: &[u8], o: &Obj, dest: Point, horizon: u16) -> Option<Self> {
        let base = resolve::object_address(o);
        let word = |offset| resolve::word(mem, base + offset);
        if is_whomp(o) {
            if o.action != 6 {
                return None;
            }
            let mut w = WhompKinematics::from_object(o);
            w.sub_action = word(OBJ_oSubAction)? as i32;
            w.vy = f32::from_bits(word(OBJ_oVelY)?);
            w.shake = word(0xf8)? as i32;
            return Some(Self::whomp(o.slot, w, dest, horizon, false));
        }
        let mut out = Self {
            slot: o.slot,
            samples: Vec::with_capacity(horizon as usize + 1),
        };
        let mut motion = resolve::platform_translation(mem, o, s.ttc_speed);
        if o.bhv_name() == "bhvPlatformOnTrack" && o.action != 2 {
            // Waiting carpets require sustained contact before departure.
            // Keep boarding/holding until MOVE supplies a usable trajectory.
            return None;
        }
        if let Some(Translation::Track(track)) = &mut motion {
            for t in 0..=horizon {
                let center = add(track.pos, [0., 20., 0.]);
                let offset = scale(direction(sub(dest, track.pos)), 130.);
                // A carpet can pass straight through an island. Its leading
                // edge may be embedded even when the trailing edge is usable.
                let exposed = |p: Point| {
                    let [x, y, z] = p;
                    let foreign = |src| {
                        src != SurfaceSource::Dynamic {
                            obj_slot: o.slot as usize,
                        }
                    };
                    !geo::find_floor_live(mem, x, dest[1].max(y), z).is_some_and(|h| {
                        foreign(h.source) && h.hit.y > y + 1. && (h.hit.y - dest[1]).abs() < 2.
                    }) && !geo::find_walls_live(mem, p, 30., 50.)
                        .walls
                        .iter()
                        .flatten()
                        .any(|w| foreign(w.source))
                };
                let mut edge = add(center, offset);
                let mut free = exposed(edge);
                if !free {
                    edge = sub(center, offset);
                    free = exposed(edge);
                }
                out.push(track.pos, edge, None);
                out.samples.last_mut()?.exposed = free;
                if t == horizon || track.step() == TrackStep::Stopped {
                    break;
                }
            }
            out.samples[0].velocity =
                [OBJ_oVelX, OBJ_oVelY, OBJ_oVelZ].map(|k| f32::from_bits(word(k).unwrap_or(0)));
            return Some(out);
        }
        // Other platforms use an actual exposed floor vertex and the current
        // angular/linear rates. Refit on each restored state.
        let v = [OBJ_oVelX, OBJ_oVelY, OBJ_oVelZ].map(|k| f32::from_bits(word(k).unwrap_or(0)));
        if o.bhv_name() == "bhvCheckerboardPlatformSub" {
            let mut checker = dyngeo::Checkerboard {
                pos: o.pos,
                action: o.action,
                timer: o.timer,
                travel: word(0xfc)? as i32,
                turn_speed: f32::from_bits(word(0x1ac)?),
                axis: quarter_step::direction(word(OBJ_oMoveAngleYaw)? as i16),
                pitch: o.pitch_roll[0] as i16,
                move_pitch: word(0xc4)? as i16,
            };
            let model = resolve::motion(mem, o, true, s.ttc_speed)?;
            let mut angles = face(o);
            let vertex = support_vertex(mem, o, dest);
            let contact = if aboard(s, o) { Some(s.pos) } else { vertex };
            for t in 0..=horizon {
                angles[0] = checker.pitch as f32 * std::f32::consts::TAU / 65536.;
                let edge = contact.map(|p| model.project(p, angles, checker.pos));
                out.push(checker.pos, edge.unwrap_or(checker.pos), None);
                // A single top-face contact cannot be carried through a flip.
                out.samples.last_mut()?.exposed =
                    edge.is_some() && checker.pitch == o.pitch_roll[0] as i16;
                if t == horizon || !checker.step() {
                    break;
                }
            }
            return Some(out);
        }
        let linear_cycle = matches!(
            o.bhv_name(),
            "bhvHmcElevatorPlatform"
                | "bhvRrElevatorPlatform"
                | "bhvElevator"
                | "bhvWdwExpressElevator"
                | "bhvSlidingPlatform2"
                | "bhvBitfsSinkingPlatforms"
                | "bhvWfSlidingPlatform"
                | "bhvWfSlidingTowerPlatform"
                | "bhvWfElevatorTowerPlatform"
                | "bhvThwomp"
                | "bhvThwomp2"
                | "bhvGrindel"
        );
        let vertex = support_vertex(mem, o, dest);
        let rel = sub(
            if linear_cycle {
                vertex.unwrap_or(o.pos)
            } else {
                vertex?
            },
            o.pos,
        );
        if linear_cycle {
            let raw = word(0xf4)?;
            let mut cycle = dyngeo::LinearCycle {
                limits: [
                    f32::from_bits(raw),
                    f32::from_bits(word(0xf8)?),
                    f32::from_bits(word(0xfc)?),
                ],
                mode: word(0x100)? as i32,
                mario_y: s.pos[1],
                airborne: s.action_has(ACT_FLAG_AIR),
                pos: o.pos,
                action: o.action,
                timer: o.timer,
                velocity: if o.bhv_name() == "bhvSlidingPlatform2" {
                    f32::from_bits(word(0x100)?)
                } else if o.bhv_name() == "bhvWfSlidingPlatform" {
                    v[0]
                } else {
                    v[1]
                },
                random_timer: raw as i32,
            };
            let axis = quarter_step::direction(word(OBJ_oMoveAngleYaw)? as i16);
            let speed = f32::from_bits(if o.bhv_name() == "bhvWfSlidingTowerPlatform" {
                word(0x10c)?
            } else {
                raw
            });
            let rider = aboard(s, o);
            let contact = if rider { sub(s.pos, o.pos) } else { rel };
            for t in 0..=horizon {
                out.push(cycle.pos, add(cycle.pos, contact), None);
                out.samples.last_mut()?.exposed = vertex.is_some();
                if t == horizon || !cycle.step(o, rider, axis, speed) {
                    break;
                }
            }
            out.samples[0].velocity = v;
            return Some(out);
        }
        if matches!(
            o.bhv_name(),
            "bhvTTCPendulum"
                | "bhvSeesawPlatform"
                | "bhvWfRotatingWoodenPlatform"
                | "bhvFerrisWheelAxle"
        ) {
            let model = resolve::motion(mem, o, true, s.ttc_speed)?;
            let mut angles = face(o);
            let unit = std::f32::consts::TAU / 65536.;
            let mut pendulum = model.pendulum;
            let mut plank = dyngeo::Seesaw {
                pitch: o.pitch_roll[0],
                vel: model.seesaw_velocity.unwrap_or_default(),
            };
            let lever = aboard(s, o).then(|| {
                dyngeo::seesaw_lever(
                    o.pos,
                    word(OBJ_oMoveAngleYaw).unwrap_or_default() as i32,
                    s.pos,
                )
            });
            let mut phase = o.timer + if o.action == 1 { 62 } else { 0 };
            let point = if aboard(s, o) { s.pos } else { vertex? };
            for t in 0..=horizon {
                out.push(
                    o.pos,
                    if t == 0 {
                        point
                    } else {
                        model.project(point, angles, o.pos)
                    },
                    None,
                );
                if let Some(p) = &mut pendulum {
                    if p.step(&mut |_| None).is_err() {
                        break;
                    }
                    angles[2] = p.roll() as i16 as f32 * unit;
                } else if model.seesaw_velocity.is_some() {
                    plank.step(lever);
                    angles[0] = plank.pitch as i16 as f32 * unit;
                } else if o.bhv_name() == "bhvFerrisWheelAxle" {
                    angles[2] += 400. * unit;
                } else {
                    if phase % 190 >= 62 {
                        angles[1] += 256. * unit;
                    }
                    phase += 1;
                }
            }
            return Some(out);
        }
        let spin = [0x114, OBJ_oAngleVelYaw, 0x11c].map(|k| word(k).unwrap_or(0) as i16 as f32);
        let rate = dot(spin, spin).sqrt() * std::f32::consts::TAU / 65536.;
        let rot = DynKinematicModel::Rotate1D {
            pivot: o.pos,
            axis: spin,
            angle_range: (0., f32::MAX),
        };
        let linear = DynKinematicModel::Linear1D {
            axis: v,
            min_offset: 0.,
            max_offset: f32::MAX,
        };
        let tilt = DynKinematicModel::Tilt2D {
            pivot: o.pos,
            max_tilt: 1.57,
        };
        let mut pyramid = TiltingPyramid {
            normal: o.pyramid_normal,
            mario_on: o.pyramid_mario_on_platform != 0,
        };
        let rel = if aboard(s, o) { sub(s.pos, o.pos) } else { rel };
        let local = dyngeo::align_terrain_normal(pyramid.normal).map(|a| dot(a, rel));
        for t in 0..=horizon {
            let dt = t as f32;
            let pos = if let Some(m) = &motion {
                let Some(p) = m.at(o.pos, t.into()) else {
                    break;
                };
                p
            } else {
                add(
                    o.pos,
                    linear
                        .pose(Phase::Offset(dt * dot(v, v).sqrt()))
                        .map_or([0.; 3], |p| p.pos),
                )
            };
            let r = if o.bhv_name().ends_with("TiltingInvertedPyramid") {
                let [x, _, z] = pyramid.normal;
                pyramid.step(aboard(s, o).then(|| sub(s.pos, o.pos)));
                dyngeo::linear_mul(&tilt.pose(Phase::NormalXZ(x, z))?.axes, local)
            } else if rate > 0. {
                dyngeo::linear_mul(&rot.pose(Phase::Angle(dt * rate))?.axes, rel)
            } else {
                rel
            };
            out.push(pos, add(pos, r), None);
        }
        Some(out)
    }
}

fn is_elevator(o: &Obj) -> bool {
    matches!(
        o.bhv_name(),
        "bhvWfElevatorTowerPlatform"
            | "bhvCheckerboardPlatformSub"
            | "bhvElevator"
            | "bhvHmcElevatorPlatform"
            | "bhvRrElevatorPlatform"
            | "bhvTTCElevator"
            | "bhvWdwExpressElevatorPlatform"
            | "bhvWdwExpressElevator"
            | "bhvMeshElevator"
            | "bhvPyramidElevator"
    )
}

fn is_whomp(o: &Obj) -> bool {
    matches!(o.bhv_name(), "bhvWhompKingBoss" | "bhvSmallWhomp")
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Move {
    Jump,
    DoubleJump,
    Rollout,
    LongJump,
    LongJumpDive,
    JumpDive,
    TripleJump,
    Sideflip,
    Backflip,
    WallKick1Bounce,
}
use Move::*;
#[derive(Clone, Copy, Debug)]
pub struct Launch {
    pub t: u16,
    pub air: u16,
    pub yaw: i16,
    pub movement: Move,
    pub edge: Point,
    pub hit: Point,
    pub rise: Option<u16>,
    pub bounce: Option<u16>,
    vy: f32,
    gravity: f32,
}
fn height(v: f32, g: f32, t: f32) -> f32 {
    t * (v - 0.5 * g * (t - 1.))
}
impl Launch {
    pub fn point(&self, t: f32) -> Point {
        let mut p = add(
            self.edge,
            scale(sub(self.hit, self.edge), t / self.air as f32),
        );
        let k = self.bounce.map_or(t, |k| t.min(k as f32));
        p[1] = self.edge[1] + height(self.vy, self.gravity, k) + height(62., 4., t - k);
        p
    }

    fn clear(&self, mem: &[u8], slot: u16) -> bool {
        let source = SurfaceSource::Dynamic {
            obj_slot: slot as usize,
        };
        for i in 1..=self.air {
            let p @ [x, y, z] = self.point(i as f32);
            if geo::find_ceil_live(mem, x, y + 80., z)
                .is_some_and(|c| c.source != source && c.hit.y < y + 160.)
                || geo::find_floor_live(mem, x, y, z)
                    .is_some_and(|f| f.source != source && f.hit.y > y + 1.)
            {
                return false;
            }
            let walls = geo::find_walls_live(mem, p, 30., 50.);
            if walls.walls.iter().flatten().any(|w| w.source != source)
                && !self.bounce.is_some_and(|k| k.abs_diff(i) <= 2)
            {
                return false;
            }
        }
        true
    }
}

/// Optional vertical barrier, normal to X. A wall kick requires a real wall.
#[derive(Clone, Copy, Debug, Default)]
pub struct Options {
    /// First legal departure, then shortest flight.
    pub earliest: bool,
    /// Restrict the envelope to the move the controller has prepared.
    pub only_move: Option<Move>,
    /// Earliest tick at which boarding has completed.
    pub boarded_at: u16,
    /// Enable a plain held-A jump using measured forward speed.
    pub jump_speed: Option<f32>,
    pub rim: Option<(f32, f32)>,
    pub edge_grind: bool,
    pub wallkick: bool,
    pub triple_ready: bool,
    /// A landing surface needs the descending branch, unlike a star hitbox.
    pub landing: bool,
    /// Measured speed on the rotating slab. Restrict the envelope to moves
    /// that can actually be initiated at this contact.
    pub rider_speed: Option<f32>,
}

/// Analytic envelopes, not a replacement for controller replay. Sample
/// discrete takeoff times, solve arrival at the destination's horizontal
/// center, and collision-test only improvements to the incumbent.
pub fn solve_optimal_launch(
    f: &PlatformForecast,
    dest: &Volume,
    opt: Options,
    mem: Option<&[u8]>,
) -> Option<Launch> {
    let mut best = None;
    let mut limit = u32::MAX;
    let goal = dest.center();
    for (t, sample) in f.samples.iter().enumerate() {
        if t < usize::from(opt.boarded_at) {
            continue;
        }
        if opt.earliest && best.is_some() {
            break;
        }
        if t as u32 >= limit {
            break;
        }
        if !sample.exposed {
            continue;
        }
        if !opt.edge_grind && sample.rise.is_some_and(|k| k >= 14) {
            continue;
        }
        let edge = sample.edge;
        let delta = sub(goal, edge);
        let d = horizontal(delta);
        if d > 4100. || delta[1] > 750. || d < 1. {
            continue;
        }
        let carry = dot(direction(delta), sample.velocity);
        for (movement, speed, vy, g) in [
            (
                Jump,
                32.,
                42. + opt.jump_speed.unwrap_or_default() * 0.25,
                4.,
            ),
            (
                DoubleJump,
                32.,
                52. + opt.jump_speed.unwrap_or_default() * 0.25,
                4.,
            ),
            (Rollout, 32., 30., 4.),
            (LongJump, 42., 30., 2.),
            (LongJumpDive, 46., 30., 2.),
            (JumpDive, 39., 50., 4.),
            (TripleJump, 32., 69., 4.),
            (Sideflip, 25., 62., 4.),
            (Backflip, 16., 62., 4.),
            (WallKick1Bounce, 30., 50., 4.),
        ] {
            if opt.only_move.is_some_and(|m| m != movement) {
                continue;
            }
            // These require specific landing actions, never assume either
            // from an unconditioned mesh forecast.
            if matches!(movement, DoubleJump | Rollout) && opt.only_move != Some(movement) {
                continue;
            }
            if matches!(movement, Jump | DoubleJump) && opt.jump_speed.is_none() {
                continue;
            }
            let (speed, vy, reach, loss) = if let Some(fv) = opt.rider_speed {
                // A slide jump keeps 80% speed. Model the dive after the
                // ascent, allowing a hit just inside the near cylinder lip.
                let Volume::Cylinder { r, .. } = *dest else {
                    continue;
                };
                match movement {
                    JumpDive => {
                        let vy = 42. + fv * 0.25;
                        let before = ((vy - 12.) / 4.).ceil();
                        let run = (fv * 0.8 + 4.).min(32.);
                        let dive = run + 16.;
                        (dive, vy, (d - r + 20.).max(1.), before * (dive - run))
                    }
                    LongJump if fv > 10. && sample.rise.is_some_and(|k| k < 14) => {
                        ((fv * 1.5).min(48.), vy, (d - r + 20.).max(1.), 0.)
                    }
                    _ => continue,
                }
            } else {
                (speed, vy, d, 0.)
            };
            if movement == TripleJump && !opt.triple_ready {
                continue;
            }
            if movement == WallKick1Bounce && (!opt.wallkick || mem.is_none()) {
                continue;
            }
            let mut n = ((reach + loss - carry) / speed).ceil().max(1.);
            // Vertical translation already enters through this tick’s top_y.
            // platform_displacement.c adds velocity only in XZ. A slowed
            // approach may reach the target later in the same jump.
            if opt.earliest
                && !opt.landing
                && opt.rider_speed.is_none()
                && movement != WallKick1Bounce
            {
                while n <= 90. && !dest.contains([goal[0], edge[1] + height(vy, g, n), goal[2]]) {
                    n += 1.;
                }
            }
            if opt.landing {
                // Last integer frame at or above the landing plane. Air
                // control can bleed excess horizontal speed before touchdown.
                let b = vy + 0.5 * g;
                let disc = b * b - 2. * g * delta[1];
                if disc < 0. {
                    continue;
                }
                let last = ((b + disc.sqrt()) / g).floor();
                if last < n {
                    continue;
                }
                n = last;
            }
            if n > 90. || t as u32 + n as u32 >= limit {
                continue;
            }
            let mut plan = Launch {
                t: t as u16,
                air: n as u16,
                edge,
                movement,
                yaw: solver::angle(delta[0], delta[2]),
                hit: if opt.rider_speed.is_some() {
                    add(edge, scale(direction(delta), (n * speed - loss).min(d)))
                } else {
                    goal
                },
                vy,
                gravity: g,
                rise: sample.rise,
                bounce: None,
            };
            if let Some((x, y)) = opt.rim
                && delta[0] != 0.
            {
                let at = n * (x - edge[0]) / (plan.hit[0] - edge[0]);
                if (0. ..=n).contains(&at) {
                    if movement == WallKick1Bounce {
                        let k = (at - 2.).floor().max(1.);
                        let p = plan.point(k);
                        if !geo::find_walls_live(mem?, p, 60., 70.)
                            .walls
                            .iter()
                            .flatten()
                            .any(|w| w.source == SurfaceSource::Static)
                        {
                            continue;
                        }
                        plan.bounce = Some(k as u16);
                    }
                    if plan.point(at)[1] < y {
                        continue;
                    }
                }
            }
            if movement == WallKick1Bounce && plan.bounce.is_none() {
                // Outside the WF rim case, require a measured static contact
                // on the outgoing leg before admitting a rebound.
                plan.bounce = (1..plan.air).find(|&k| {
                    geo::find_walls_live(mem.unwrap(), plan.point(f32::from(k)), 60., 50.)
                        .walls
                        .iter()
                        .flatten()
                        .any(|w| {
                            w.source == SurfaceSource::Static
                                && dot(w.tri.n, direction(delta)) < -0.5
                        })
                });
                if plan.bounce.is_none() {
                    continue;
                }
            }
            plan.hit = plan.point(n);
            if !dest.contains(plan.hit) || mem.is_some_and(|m| !plan.clear(m, f.slot)) {
                continue;
            }
            limit = t as u32 + n as u32;
            best = Some(plan);
        }
    }
    best
}

fn star(s: &St, filter: impl Fn(i16, u8) -> bool) -> Option<&Obj> {
    s.objects()
        .iter()
        .filter(|o| {
            o.intangible_timer == 0
                && o.interact_type & INTERACT_STAR_OR_KEY != 0
                && crate::star::star_of(s, o).is_some_and(|(c, i)| {
                    filter(c, i) && !s.has_star(c, i) && !crate::star::star_blocked(s, c, i)
                })
        })
        .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))
}

fn aboard(s: &St, o: &Obj) -> bool {
    s.floor_obj == Some(o.slot) && !s.action_has(ACT_FLAG_AIR) && (s.pos[1] - s.floor_y).abs() < 5.
}

#[derive(Clone)]
struct Ride {
    zone: (u16, u8),
    slot: u16,
    bhv: u32,
    dest: Volume,
    weight: f64,
    gp: bool,
    cage: bool,
    allow_gp: bool,
    allow_wallkick: bool,
    edge_grind: bool,
    horizon: usize,
    plan: Option<Launch>,
    elevator_chain: bool,
    top_offset: f32,
    departure_origin: Point,
    pickup: Option<(i16, u8)>,
}

pub(super) fn bind(
    s: &St,
    mem: &[u8],
    b: &BoundDirective,
    coins: bool,
) -> Option<Box<dyn Objective>> {
    let TargetVolume::DynLaunch {
        platform_bhv,
        slot,
        dest,
        horizon,
        allow_edge_grind,
        allow_gp_trigger,
        allow_wallkick,
    } = &b.target
    else {
        return None;
    };
    let o = s
        .objects()
        .iter()
        .filter(|o| o.bhv_name() == platform_bhv && slot.is_none_or(|n| n == o.slot))
        .min_by(|a, b| dist(s.pos, a.pos).total_cmp(&dist(s.pos, b.pos)))?;
    let mut pickup = None;
    let landing = matches!(
        dest.as_ref(),
        TargetVolume::Platform { .. } | TargetVolume::Box { .. }
    );
    let dest = match dest.as_ref() {
        TargetVolume::ActiveStar => {
            let target = star(s, |_, i| !coins || i == 6)?;
            pickup = crate::star::star_of(s, target);
            resolve::overlap(mem, target)?
        }
        TargetVolume::Platform { beh_hint } => {
            let next = s
                .objects()
                .iter()
                .filter(|p| p.slot != o.slot && p.bhv_name().contains(beh_hint))
                .min_by(|a, b| dist(o.pos, a.pos).total_cmp(&dist(o.pos, b.pos)))?;
            let [x, y, z] = next.pos;
            let floor = geo::find_floor_live(mem, x, y + 500., z)?;
            if floor.source
                != (SurfaceSource::Dynamic {
                    obj_slot: next.slot as usize,
                })
            {
                return None;
            }
            Volume::Cylinder {
                center: [x, floor.hit.y + 30., z],
                r: 100.,
                half_y: 30.,
            }
        }
        _ => dest.explicit()?,
    };
    let opt = Options {
        earliest: !is_whomp(o) && o.bhv_name() != "bhvPlatformOnTrack",
        boarded_at: 0,
        only_move: None,
        jump_speed: None,
        edge_grind: *allow_edge_grind,
        wallkick: *allow_wallkick,
        rider_speed: None,
        triple_ready: s.action == 0x04000472,
        landing,
        rim: cage_rim(s, dest.center()),
    };
    let gp = *allow_gp_trigger
        && o.bhv_name() == "bhvWhompKingBoss"
        && o.health > 1
        && o.action == 6
        && resolve::word(mem, resolve::object_address(o) + OBJ_oSubAction) == Some(0)
        && o.timer < 70;
    // GP time is relative to the observed health drop. Do not guess the
    // duration of a jump/pound or start the countdown on a missed pound.
    let forecast = if gp {
        let mut w = WhompKinematics::from_object(o);
        w.sub_action = 1;
        w.health -= 1;
        Some(PlatformForecast::whomp(
            o.slot,
            w,
            dest.center(),
            *horizon,
            false,
        ))
    } else {
        PlatformForecast::live(s, mem, o, dest.center(), *horizon)
    };
    let top = forecast
        .as_ref()
        .and_then(|f| f.at(0))
        .map_or(add(o.pos, [0., 20., 0.]), |p| [p.pos[0], p.top_y, p.pos[2]]);
    let plan = forecast
        .as_ref()
        .and_then(|f| solve_optimal_launch(f, &dest, opt, Some(mem)));
    // An unoccupied lift forecast cannot predict departure. Require
    // strict boarding or existing support, then track actual contact.
    let elevator_chain = is_elevator(o)
        && landing
        && (aboard(s, o)
            || forecast
                .as_ref()
                .is_some_and(|f| f.coast_board(s, mem).is_some()));
    Some(Box::new(Ride {
        elevator_chain,
        zone: s.zone(),
        slot: o.slot,
        bhv: o.bhv,
        dest,
        weight: b.weight,
        gp,
        cage: o.bhv_name() == "bhvWhompKingBoss" && opt.rim.is_some(),
        allow_wallkick: *allow_wallkick,
        allow_gp: *allow_gp_trigger && (o.action != 6 || gp),
        edge_grind: *allow_edge_grind,
        horizon: usize::from(*horizon),
        plan,
        top_offset: top[1] - o.pos[1],
        departure_origin: plan
            .and_then(|p| forecast.as_ref()?.at(p.t))
            .map_or(o.pos, |p| p.pos),
        pickup,
    }))
}

fn cage_rim(s: &St, dest: Point) -> Option<(f32, f32)> {
    (s.zone() == (24, 1) && horizontal(sub(dest, [2880., 4300., 190.])) < 300.)
        .then_some((2624., 4372.))
}

impl Ride {
    fn object<'a>(&self, s: &'a St) -> Option<&'a Obj> {
        if self.zone != s.zone() {
            return None;
        }
        s.objects()
            .iter()
            .find(|o| o.bhv == self.bhv && o.slot == self.slot)
    }
    fn target(&self, s: &St, o: &Obj) -> Point {
        let goal = self.dest.center();
        if is_whomp(o) {
            let d = direction(sub(goal, o.pos));
            match o.action {
                0 => return o.pos,
                1 | 2 => {
                    // Hold outside slam range until the desired overhang is possible.
                    let lead = if o.bhv_name() == "bhvWhompKingBoss"
                        && horizontal(sub(goal, o.pos)) > 1730.
                    {
                        350.
                    } else {
                        220.
                    };
                    let mut p = add(o.pos, scale(d, lead));
                    if s.zone() == (24, 1) {
                        p[0] = p[0].min(1510.);
                    }
                    return p;
                }
                3..=5 => {
                    return add(
                        [o.pos[0], o.home[1], o.pos[2]],
                        [420. * d[2], 0., -420. * d[0]],
                    );
                }
                _ => {}
            }
            if !aboard(s, o) || self.gp {
                let mut p = add(o.pos, scale(d, if self.gp { 410. } else { 260. }));
                p[1] += if o.bhv_name() == "bhvWhompKingBoss" {
                    200.
                } else {
                    100.
                };
                return p;
            }
        }
        if aboard(s, o)
            && let Some(p) = self.plan
        {
            return p.edge;
        }
        [o.pos[0], o.pos[1] + self.top_offset, o.pos[2]]
    }
}

fn stick(s: &St, yaw: i16, buttons: u16) -> GamePad {
    let a = yaw.wrapping_sub(s.cam_yaw) as f32 * std::f32::consts::TAU / 65536.;
    crate::moves::modes::pad(buttons, a.sin() * 96., -a.cos() * 96.)
}

fn launch_pad(s: &St, p: Launch, dt: i32) -> GamePad {
    if dt < 0 {
        return match p.movement {
            LongJump | LongJumpDive if dt == -1 => stick(s, p.yaw, Z_TRIG),
            Backflip => GamePad::new(Z_TRIG, 0, 0),
            Sideflip if dt < -1 => stick(s, p.yaw.wrapping_add(i16::MIN), 0),
            _ => stick(s, p.yaw, 0),
        };
    }
    if dt == 0 {
        if p.movement == Backflip {
            return GamePad::new(Z_TRIG | A_BUTTON, 0, 0);
        }
        let z = if matches!(p.movement, LongJump | LongJumpDive) {
            Z_TRIG
        } else {
            0
        };
        let (x, y, _) = exact_stick_for_yaw(p.yaw, s.cam_yaw, 32.);
        return GamePad::new(A_BUTTON | z, x, y);
    }
    let button = match p.movement {
        WallKick1Bounce if s.action == 0x000008a7 => A_BUTTON,
        WallKick1Bounce if dt > 2 => 0,
        // Scout pad timings. B is an attempted follow-up only. Vanilla
        // ACT_LONG_JUMP itself does not accept an aerial dive transition.
        JumpDive if dt == 14 => B_BUTTON,
        LongJumpDive if dt == 15 => B_BUTTON,
        _ => A_BUTTON,
    };
    stick(s, p.yaw, button)
}

impl Objective for Ride {
    fn kind(&self) -> &'static str {
        "Inverse::DynLaunch"
    }
    fn allows_spatial_snap(&self) -> bool {
        false
    }
    fn key(&self) -> String {
        format!("{}:{}:{:?}", self.kind(), self.slot, self.dest.center())
    }
    fn obj_weight(&self, _: &St) -> f64 {
        self.weight
    }
    fn base_criteria(&self, s: &St) -> bool {
        self.object(s).is_some() && !self.dest.contains(s.pos)
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget {
            population: 16,
            generations: 5,
            horizon: if self.cage {
                self.horizon
            } else {
                self.plan
                    .map_or(180, |p| usize::from(p.t) + usize::from(p.air) + 48)
            },
        })
    }
    fn needs_objects(&self) -> bool {
        true
    }
    fn steer_target(&self, s: &St) -> Option<Point> {
        Some(self.target(s, self.object(s)?))
    }
    fn eta(&self, s: &St, start: &St, _: &mut Mem) -> Eta {
        // Entering the cage can precede the save-bit update by one tick.
        // Materialization stops at Done, so keep that last input.
        if self.cage && s.has_star(2, 4) || self.pickup.is_some_and(|(c, i)| s.has_star(c, i)) {
            return Eta::Done;
        }
        let Some(o) = self.object(s) else {
            return Eta::Lost;
        };
        let elapsed = s.frame.saturating_sub(start.frame);
        let expired = elapsed as usize >= self.horizon;
        if self.cage
            && expired
            && let Some(initial) = self.object(start)
            && (o.action == 2 && o.pos[0] - initial.pos[0] >= 400. && s.pos[0] > o.pos[0] + 300.
                || o.pos[0] >= 1150.
                    && aboard(s, o)
                    && (!aboard(start, initial) || o.health < initial.health))
        {
            return Eta::Done;
        }
        // The lift backflip passes through the target on its way up.
        // Retain the landing input and reject grabs at the lip.
        if self.elevator_chain && s.action == 0x0800_034b {
            return Eta::Lost;
        }
        if self.dest.contains(s.pos)
            && (!self.cage || expired)
            && (!self.elevator_chain || !s.action_has(ACT_FLAG_AIR))
        {
            return Eta::Done;
        }
        let goal = self.dest.center();
        if s.action_has(ACT_FLAG_AIR)
            && (!is_whomp(o) || o.action == 6 && o.pitch_roll[0] < 0x4000)
            && dot(s.vel, sub(goal, s.pos)) > 0.
            && s.pos[1] > o.pos[1] + self.top_offset - 40.
        {
            return Eta::Frames(frames_for(dist(s.pos, goal)));
        }
        let approach = frames_for(dist(s.pos, self.target(s, o)));
        if is_whomp(o) && o.action < 6 {
            return Eta::Frames(
                350. + approach
                    + frames_for(horizontal(sub(goal, o.pos)))
                    + 10. * (6 - o.action) as f64,
            );
        }
        if !aboard(s, o) {
            return Eta::Frames(300. + approach);
        }
        let pending_gp = self.gp && self.object(start).is_some_and(|p| p.health == o.health);
        let wait = self.plan.map_or_else(
            || {
                if is_whomp(o) {
                    (o.pitch_roll[0] / 512).max(0) as f64
                } else {
                    frames_for(dist(o.pos, goal))
                }
            },
            |p| {
                let left = if self.gp {
                    // The shake and pitch depend on contact, not rollout age.
                    if pending_gp {
                        p.t
                    } else if o.pitch_roll[0] == 0x4000 {
                        p.t.saturating_sub(1)
                    } else {
                        p.rise
                            .unwrap_or_default()
                            .saturating_sub(((0x4000 - o.pitch_roll[0]) / 512) as u16)
                    }
                } else {
                    u32::from(p.t).saturating_sub(elapsed) as u16
                };
                f64::from(left) + f64::from(p.air)
            },
        );
        Eta::Frames(60. + wait + approach + if pending_gp { 90. } else { 0. })
    }
    fn gen0_policies(&self, start: &St) -> Vec<(usize, PadPolicy)> {
        let Some(o) = self.object(start) else {
            return vec![];
        };
        if self.cage {
            let initial_health = o.health;
            let ride = self.clone();
            return vec![(
                self.horizon,
                PadPolicy::new(move |states, _| {
                    let s = states.last().unwrap();
                    ride.object(s).map_or(GamePad::new(0, 0, 0), |o| {
                        ride.king_pad(s, o, initial_health)
                    })
                }),
            )];
        }
        if self.elevator_chain {
            let ride = self.clone();
            return vec![(
                self.horizon,
                PadPolicy::new(move |states, _| {
                    let s = states.last().unwrap();
                    let Some(o) = ride.object(s) else {
                        return GamePad::new(0, 0, 0);
                    };
                    // A strict approach was forecast with a neutral stick.
                    // Do not steer it away when the previous floor differs.
                    if states.len() == 1
                        && !aboard(s, o)
                        && s.vel[1] < 0.
                        && matches!(s.action, 0x0300_0880 | 0x0300_0881 | 0x0100_0882)
                    {
                        return GamePad::new(0, 0, 0);
                    }
                    if s.action == 0x0100_0882
                        && let Some(start) = states.iter().rev().find(|st| aboard(st, o))
                        && let Some(opt) = Options::elevator(start)
                        && let Some(plan) =
                            ConditionedForecast::contact(start, o).departure(&ride.dest, opt)
                        && plan.movement == TripleJump
                    {
                        return triple_pad(s, plan);
                    }
                    ride.elevator_pad(s, o)
                }),
            )];
        }
        let ready = aboard(start, o);
        let health = o.health;
        let plan = self.plan.filter(|_| ready);
        let variants: &[i32] = if plan.is_some() && is_whomp(o) {
            &[0, -2, 2]
        } else {
            &[0]
        };
        variants
            .iter()
            .map(|&shift| {
                let ride = self.clone();
                let limit = plan.map_or(120, |p| {
                    p.t as usize + p.air as usize + if self.gp { 48 } else { 8 }
                });
                (
                    limit,
                    PadPolicy::new(move |states, pads| {
                        let s = states.last().unwrap();
                        let Some(o) = ride.object(s) else {
                            return GamePad::new(0, 0, 0);
                        };
                        let epoch = if !ride.gp {
                            Some(0)
                        } else if o.health < health {
                            states
                                .iter()
                                .position(|st| ride.object(st).is_some_and(|q| q.health < health))
                        } else {
                            None
                        };
                        if let (Some(p), Some(epoch)) = (plan, epoch) {
                            let dt = pads.len() as i32 - epoch as i32 - (p.t as i32 + shift).max(0);
                            if dt >= -5
                                && (dt >= 0
                                    || is_whomp(o)
                                    || dot(
                                        direction(sub(ride.dest.center(), p.edge)),
                                        sub(p.edge, ride.departure_origin),
                                    ) > 0.)
                            {
                                return launch_pad(s, p, dt);
                            }
                            let stage = if is_whomp(o) {
                                add(
                                    p.edge,
                                    scale(direction(sub(ride.dest.center(), p.edge)), -145.),
                                )
                            } else {
                                let d = direction(sub(ride.dest.center(), p.edge));
                                let edge_offset = sub(p.edge, ride.departure_origin);
                                let runup = if dot(d, edge_offset) > 0. { 160. } else { 0. };
                                add(o.pos, sub(edge_offset, scale(d, runup)))
                            };
                            let d = sub(stage, s.pos);
                            return if horizontal(d) < 35. {
                                GamePad::new(0, 0, 0)
                            } else {
                                stick(s, solver::angle(d[0], d[2]), 0)
                            };
                        }
                        let delta = sub(ride.target(s, o), s.pos);
                        let button = if ride.gp
                            && s.action_has(ACT_FLAG_AIR)
                            && s.vel[1] < 15.
                            && s.floor_obj == Some(o.slot)
                        {
                            Z_TRIG
                        } else if ride.gp && aboard(s, o) && pads.is_empty()
                            || !aboard(s, o) && delta[1] > 50. && horizontal(delta) < 420.
                        {
                            A_BUTTON
                        } else {
                            0
                        };
                        if horizontal(delta) < 30. {
                            GamePad::new(button, 0, 0)
                        } else {
                            stick(s, solver::angle(delta[0], delta[2]), button)
                        }
                    }),
                )
            })
            .collect()
    }
}

/// Snapshot-only counterpart for the archive and legacy objectives, which
/// receive St but no WASM memory. Project onto the nearest path segment.
pub fn snapshot_plan(s: &St, o: &Obj, dest: Point, top: f32) -> Option<Launch> {
    let forecast = if is_whomp(o) {
        if o.action != 6 {
            return None;
        }
        let mut w = WhompKinematics::from_object(o);
        w.sub_action = 10;
        PlatformForecast::whomp(o.slot, w, dest, 32, false)
    } else if o.bhv_name() == "bhvPlatformOnTrack" {
        if s.zone() != (15, 1) || o.action != 2 {
            return None;
        }
        let path = crate::extra::rides::rr::path_of((o.beh_params >> 16) & 15)?;
        let mut prev = path
            .windows(2)
            .enumerate()
            .min_by(|(_, a), (_, b)| {
                let err = |w: &[Point]| {
                    let v = sub(w[1], w[0]);
                    dist(
                        o.pos,
                        add(
                            w[0],
                            scale(v, (dot(sub(o.pos, w[0]), v) / dot(v, v)).clamp(0., 1.)),
                        ),
                    )
                };
                err(a).total_cmp(&err(b))
            })?
            .0;
        let mut f = PlatformForecast {
            slot: o.slot,
            samples: Vec::with_capacity(241),
        };
        let mut pos = o.pos;
        for _ in 0..=240 {
            f.push(
                pos,
                add(
                    add(pos, [0., 20., 0.]),
                    scale(direction(sub(dest, pos)), 130.),
                ),
                None,
            );
            let mut budget = 10.;
            while let Some(&next) = path.get(prev + 1) {
                let d = dist(next, pos);
                if d > budget {
                    pos = add(pos, scale(sub(next, pos), budget / d));
                    break;
                }
                budget -= d;
                pos = next;
                prev += 1;
            }
            if prev + 1 == path.len() {
                break;
            }
        }
        f
    } else {
        let mut f = PlatformForecast {
            slot: o.slot,
            samples: Vec::with_capacity(61),
        };
        let vy = s.floor_obj_vy.unwrap_or_default();
        for t in 0..=60 {
            let pos = add(o.pos, [0., t as f32 * vy, 0.]);
            f.push(pos, [s.pos[0], top + t as f32 * vy, s.pos[2]], None);
            if vy == 0. {
                break;
            }
        }
        f
    };
    solve_optimal_launch(
        &forecast,
        &Volume::Cylinder {
            center: dest,
            r: 100.,
            half_y: 100.,
        },
        Options {
            rim: cage_rim(s, dest),
            edge_grind: true,
            ..Default::default()
        },
        None,
    )
}

pub(crate) fn legacy(s: &St, o: &Obj, top: f32, wanted: Option<(i16, u8)>) -> Option<Launch> {
    if !aboard(s, o) {
        return None;
    }
    let target = star(s, |c, i| wanted.is_none_or(|id| id == (c, i)))?;
    if dist(target.pos, o.pos) > 4400. {
        return None;
    }
    snapshot_plan(s, o, target.pos, top)
}

pub(crate) fn policies(plan: Launch) -> Vec<(usize, PadPolicy)> {
    vec![(
        plan.t as usize + plan.air as usize + 2,
        PadPolicy::new(move |states, pads| {
            let s = states.last().unwrap();
            let dt = pads.len() as i32 - plan.t as i32;
            if dt < -5 {
                GamePad::new(0, 0, 0)
            } else {
                launch_pad(s, plan, dt)
            }
        }),
    )]
}

impl Options {
    /// A pressed A has one meaning on each prepared support frame.
    /// Never spend a triple jump before its double-jump landing or
    /// substitute an unprepared flip just because it would reach.
    pub fn elevator(s: &St) -> Option<Self> {
        let movement = match s.action {
            0x0400_0472 if s.forward_vel > 20. => TripleJump,
            0x0400_0470 | 0x0400_0471 => DoubleJump,
            0x0000_0443 => Sideflip,
            0x0c00_8220 => Backflip,
            0x0088_0456 if s.forward_vel > 0. => Rollout,
            0x0400_0472 | 0x0400_0440 | ACT_IDLE => Jump,
            _ => return None,
        };
        Some(Self {
            landing: true,
            only_move: Some(movement),
            triple_ready: movement == TripleJump,
            jump_speed: Some(s.forward_vel),
            ..Self::default()
        })
    }
}

// Triple jumps retain the takeoff yaw. The stick supplies at most ten
// units of lateral drift per frame. Reserve some forward acceleration
// even when the cross-track miss consumes the whole flight.
fn triple_pad(s: &St, plan: Launch) -> GamePad {
    let cross = plan.yaw.wrapping_sub(s.yaw) as f32 * std::f32::consts::TAU / 65536.;
    let lateral = horizontal(sub(plan.hit, plan.edge)) * cross.sin() / f32::from(plan.air);
    let correction = (lateral / 10.).clamp(-0.978, 0.978).asin();
    let heading = (s.yaw as f32 * 360. / 65536. + correction.to_degrees()).round();
    let a = heading.to_radians() - s.cam_yaw as f32 * std::f32::consts::TAU / 65536.;
    GamePad::new(A_BUTTON, (a.sin() * 100.) as i8, (-a.cos() * 100.) as i8)
}

impl Ride {
    // Re-check the actual rider each tick. Facing away sets up a backflip
    // without a running start. Crouching also brakes the short run-up.
    fn elevator_pad(&self, s: &St, o: &Obj) -> GamePad {
        const BACKFLIP: u32 = 0x0100_0883;
        const CROUCHING: u32 = 0x0c00_8220;
        const JUMP_LAND: u32 = 0x0400_0470;
        const WALKING: u32 = 0x0400_0440;
        const CROUCH_SLIDE: u32 = 0x0480_8459;
        const START_CROUCHING: u32 = 0x0c00_8221;
        let d = sub(self.dest.center(), s.pos);
        let yaw = solver::angle(d[0], d[2]);
        if matches!(s.action, BACKFLIP | 0x0100_0887 | 0x0100_08a6)
            || (matches!(s.action, 0x0300_0880 | 0x0300_0881 | 0x0100_0882)
                && (s.vel[1] > 0. || s.floor_obj != Some(o.slot)))
        {
            return stick(s, yaw, A_BUTTON);
        }
        if !aboard(s, o) {
            return GamePad::new(0, 0, 0);
        }
        if let Some(plan) = ConditionedForecast::contact(s, o).departure(
            &self.dest,
            Options {
                landing: true,
                ..Options::default()
            },
        ) {
            return if plan.movement == TripleJump {
                triple_pad(s, plan)
            } else {
                launch_pad(s, plan, 0)
            };
        }
        match s.action {
            // A light input exits the landing animation without a long
            // crouch slide when boarding with no horizontal momentum.
            JUMP_LAND if s.forward_vel.abs() < 1. => {
                let a = yaw.wrapping_sub(s.cam_yaw) as f32 * std::f32::consts::TAU / 65536.;
                crate::moves::modes::pad(0, -a.sin() * 14., a.cos() * 14.)
            }
            ACT_IDLE => stick(s, yaw.wrapping_add(i16::MIN), 0),
            WALKING | CROUCH_SLIDE | START_CROUCHING | CROUCHING => GamePad::new(Z_TRIG, 0, 0),
            _ => GamePad::new(0, 0, 0),
        }
    }

    // Re-evaluate the departure with live rider contact. A plan from the
    // ideal mesh edge can be unreachable while still climbing the back.
    fn king_departure(&self, s: &St, o: &Obj, k: i32) -> Option<Launch> {
        if !(5..=28).contains(&k) || !aboard(s, o) || s.forward_vel <= 0. {
            return None;
        }
        let mut w = WhompKinematics::from_object(o);
        let mut f = PlatformForecast {
            slot: o.slot,
            samples: Vec::with_capacity(1),
        };
        let edge = w.faces().head[0];
        let displacement = sub(w.step(false)?.head[0], edge);
        f.push(o.pos, add(s.pos, displacement), Some(k as u16));
        solve_optimal_launch(
            &f,
            &self.dest,
            Options {
                rim: cage_rim(s, self.dest.center()),
                edge_grind: self.edge_grind,
                rider_speed: Some(s.forward_vel),
                ..Default::default()
            },
            None,
        )
    }

    fn king_pad(&self, s: &St, o: &Obj, initial_health: i32) -> GamePad {
        let [x, y, z] = s.pos;
        let east = o.pos[0];
        let goal = self.dest.center();
        let yaw = solver::angle(goal[0] - x, goal[2] - z);
        let neutral = GamePad::new(0, 0, 0);
        // The cage is above the mounting arc. Keep steering after the King
        // returns to chase, even when the flight outlasts his rise.
        if self.allow_wallkick && s.action == 0x0000_08a7 && (x - 2624.).abs() < 100. {
            return stick(s, yaw, A_BUTTON);
        }
        if x > 1500.
            && (y > 4100. || o.action == 6 && o.pitch_roll[0] < 0x4000)
            && s.action_has(ACT_FLAG_AIR)
        {
            return stick(s, yaw, if s.vel[1] < 12. { B_BUTTON } else { A_BUTTON });
        }
        // Cancel westward momentum before chase acceleration at timer 31.
        if o.action == 2 && o.timer < 15 && s.action_has(ACT_FLAG_AIR) && s.vel[0] < 0. {
            return GamePad::new(Z_TRIG, 0, 0);
        }
        let (tx, tz, b) = match o.action {
            2 if east < 1150. => {
                if o.timer < 55 {
                    return stick(s, 0x4000, 0);
                }
                // Coast to the lip. King closes the final 65 units himself.
                if x >= 1415. || x - east > 365. {
                    return neutral;
                }
                (east + 400., 168., 0)
            }
            2 if (o.yaw - 0x4000).abs() < 0x1800 && x - east < 370. => return neutral,
            2 => (east + 240., 168., 0),
            3..=5 => (east + 100., -265., 0),
            6 => {
                let k = (0x4000 - o.pitch_roll[0]) / 512;
                if self.allow_gp
                    && o.health > 1
                    && o.health == initial_health
                    && k == 0
                    && o.timer < 70
                    && s.floor_obj == Some(o.slot)
                    && x > east + 630.
                {
                    return GamePad::new(if aboard(s, o) { A_BUTTON } else { Z_TRIG }, 0, 0);
                }
                if aboard(s, o) || o.health < initial_health {
                    let button = match self.king_departure(s, o, k) {
                        Some(p) if p.movement == LongJump => {
                            if s.action == 0x0480_8459 {
                                A_BUTTON | Z_TRIG
                            } else {
                                Z_TRIG
                            }
                        }
                        Some(_) => A_BUTTON,
                        None => 0,
                    };
                    return stick(s, yaw, button);
                }
                (east + 780., 160., A_BUTTON)
            }
            _ => return neutral,
        };
        stick(s, solver::angle(tx - x, tz - z), b)
    }
}

fn support_vertex(mem: &[u8], o: &Obj, dest: Point) -> Option<Point> {
    geo::live_surfaces_for_object(mem, o.slot as usize)
        .iter()
        .filter(|f| f.tri.n[1] > 0.5)
        .flat_map(|f| f.tri.v)
        .min_by(|a, b| dist(*a, dest).total_cmp(&dist(*b, dest)))
}

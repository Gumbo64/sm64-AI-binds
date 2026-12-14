//! Atlas target expressions and resolved three-dimensional collision volumes.
//! A Stage or lens may include the following in its atlas parameters:
//! ```json
//! {"bound_directives": [{"kind": "Inverse::GoTo", "weight": 3,
//!   "target": {"kind": "Cylinder", "x": 40, "z": 60, "r": 80, "y_min": 5, "y_max": 120}}]}
//! ```
use serde::Deserialize;

pub type Point = [f32; 3];
pub fn add(a: Point, b: Point) -> Point {
    std::array::from_fn(|i| a[i] + b[i])
}
pub fn sub(a: Point, b: Point) -> Point {
    std::array::from_fn(|i| a[i] - b[i])
}
pub fn scale(a: Point, k: f32) -> Point {
    a.map(|x| x * k)
}
pub fn dot(a: Point, b: Point) -> f32 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}
fn cross(a: Point, b: Point) -> Point {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}
fn unit(a: Point) -> Point {
    scale(a, 1.0 / a[0].hypot(a[1]).hypot(a[2]))
}

fn default_horizon() -> u16 { 240 }

/// A live object interaction. Board, Cross and Exit refer to collision surfaces.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
pub enum ContactMode {
    Board,
    Cross,
    Exit,
    Launch,
    Throw,
    AirThrow,
    Drop,
    Pound,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "kind", deny_unknown_fields)]
pub enum TargetVolume {
    Painting {
        course: u8,
    },
    RuntimeRng,
    TtcFastDraw { slot: u16 },
    PyramidTilt { slot: u16, nx: f32, nz: f32, squish: Option<Point> },
    SeesawPitch { slot: u16, pitch: i32 },
    PedroLaunch { slot: u16 },
    ElevatorRide { slot: u16 },
    Contact { slot: u16, behavior: String, mode: ContactMode, pos: Point },
    NearestDoor,
    Warp {
        id: u8,
    },
    ActiveStar,
    NearestCoin,
    NearestRedCoin,
    /// Pose to steer a live enemy toward during its chase branch.
    EnemyPose {
        behavior: String,
        pos: Point,
        yaw: u16,
        frames: u16,
    },
    DynLaunch {
        platform_bhv: String,
        slot: Option<u16>,
        dest: Box<TargetVolume>,
        #[serde(default)]
        allow_gp_trigger: bool,
        #[serde(default)]
        allow_edge_grind: bool,
        #[serde(default)]
        allow_wallkick: bool,
        #[serde(default = "default_horizon")]
        horizon: u16,
    },
    Platform {
        beh_hint: String,
    },
    GuideTransition {
        lookahead_min: u32,
        lookahead_max: u32,
        pad: f32,
    },
    Box {
        min: Point,
        max: Point,
    },
    /// Local axes are tangent, bitangent, normal. A +Z normal gives world XYZ.
    Slab {
        center: Point,
        normal: Point,
        half_extents: Point,
    },
    Cylinder {
        x: f32,
        z: f32,
        r: f32,
        y_min: f32,
        y_max: f32,
    },
}

#[derive(Clone, Copy, Debug, Deserialize)]
pub enum BoundKind {
    #[serde(rename = "Inverse::GoTo", alias = "inverse_goto")]
    InverseGoTo,
    #[serde(rename = "Inverse::RngSteer")]
    RngSteer,
    #[serde(rename = "Inverse::DynGeo")]
    DynGeo,
    #[serde(rename = "Inverse::DynLaunch")]
    DynLaunch,
    #[serde(rename = "Inverse::Arc")]
    Arc,
    #[serde(rename = "Inverse::Wallkick")]
    Wallkick,
    #[serde(rename = "Inverse::Wallclip")]
    Wallclip,
    #[serde(rename = "Inverse::PusherClip")]
    PusherClip,
    #[serde(rename = "Inverse::EnemyLure")]
    EnemyLure,
    #[serde(rename = "Inverse::Cannon")]
    Cannon,
    #[serde(rename = "Inverse::SpeedBuild")]
    SpeedBuild,
    #[serde(rename = "WallKick::Climb")]
    WallKickClimb,
}

impl BoundKind {
    pub fn name(self) -> &'static str {
        match self {
            Self::RngSteer => "Inverse::RngSteer",
            Self::DynLaunch => "Inverse::DynLaunch",
            Self::DynGeo => "Inverse::DynGeo",
            Self::InverseGoTo => "Inverse::GoTo",
            Self::Arc => "Inverse::Arc",
            Self::Wallkick => "Inverse::Wallkick",
            Self::Wallclip => "Inverse::Wallclip",
            Self::PusherClip => "Inverse::PusherClip",
            Self::EnemyLure => "Inverse::EnemyLure",
            Self::Cannon => "Inverse::Cannon",
            Self::SpeedBuild => "Inverse::SpeedBuild",
            Self::WallKickClimb => "WallKick::Climb",
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BoundDirective {
    pub kind: BoundKind,
    pub target: TargetVolume,
    pub weight: f64,
    /// Optional explicit volume to carry momentum toward after contact.
    #[serde(default)]
    pub next_target: Option<TargetVolume>,
    /// Minimum horizontal speed (`|fv|`) required on arrival (`Inverse::SpeedBuild`).
    #[serde(default)]
    pub min_speed: Option<f32>,
    /// Optional target heading yaw (SM64 s16 units) on arrival (`Inverse::SpeedBuild`).
    #[serde(default)]
    pub target_yaw: Option<i16>,
    /// Optional required SM64 action ID on arrival (`Inverse::SpeedBuild`).
    #[serde(default)]
    pub required_action: Option<u32>,
    /// Restrict enemy steering or radial push to this live pool slot.
    #[serde(default)]
    pub actor_slot: Option<u16>,
}

impl BoundDirective {
    pub fn validate(&self) -> Result<(), &'static str> {
        if !self.weight.is_finite() || self.weight < 0.0 {
            return Err("weight must be finite and nonnegative");
        }
        self.target.validate()?;
        if matches!(self.kind, BoundKind::DynLaunch) != matches!(self.target, TargetVolume::DynLaunch { .. }) {
            return Err("Inverse::DynLaunch requires a DynLaunch target");
        }
        if self.actor_slot.is_some() && !matches!(self.kind, BoundKind::EnemyLure | BoundKind::PusherClip) {
            return Err("actor_slot requires EnemyLure or PusherClip");
        }
        if matches!(self.kind, BoundKind::RngSteer) != matches!(self.target, TargetVolume::RuntimeRng | TargetVolume::TtcFastDraw { .. }) {
            return Err("Inverse::RngSteer requires RuntimeRng or TtcFastDraw");
        }
        let surface = matches!(self.target, TargetVolume::Contact { mode: ContactMode::Board | ContactMode::Cross | ContactMode::Exit, .. });
        if matches!(self.kind, BoundKind::DynGeo) != (surface || matches!(self.target, TargetVolume::PyramidTilt { .. } | TargetVolume::SeesawPitch { .. } | TargetVolume::PedroLaunch { .. } | TargetVolume::ElevatorRide { .. })) {
            return Err("Inverse::DynGeo requires a dynamic surface target");
        }
        if matches!(self.target, TargetVolume::Contact { .. })
            && (self.actor_slot.is_some() || !matches!(self.kind, BoundKind::EnemyLure | BoundKind::DynGeo)) {
            return Err("Contact requires EnemyLure or DynGeo and specifies its own slot");
        }
        if let Some(target) = &self.next_target {
            target.validate()?;
            if target.explicit().is_none() || matches!(self.kind, BoundKind::EnemyLure | BoundKind::RngSteer | BoundKind::DynGeo | BoundKind::DynLaunch) {
                return Err("next_target requires an explicit Box, Slab or Cylinder on a movement binding");
            }
        }
        if let Some(spd) = self.min_speed {
            if !spd.is_finite() || spd < 0.0 {
                return Err("min_speed must be finite and nonnegative");
            }
        }
        if (self.min_speed.is_some() || self.target_yaw.is_some() || self.required_action.is_some())
            && !matches!(self.kind, BoundKind::SpeedBuild)
        {
            return Err("min_speed, target_yaw and required_action are only valid on Inverse::SpeedBuild");
        }
        match (&self.kind, &self.target) {
            (BoundKind::Wallclip | BoundKind::PusherClip, TargetVolume::Slab { normal, .. })
                if normal[1] == 0. => (),
            (BoundKind::Wallclip | BoundKind::PusherClip, _) => return Err(
                "clip directives require a Slab with a horizontal normal pointing toward the exit",
            ),
            (BoundKind::EnemyLure, TargetVolume::EnemyPose { .. } | TargetVolume::Contact { .. }) => (),
            (BoundKind::EnemyLure, _) | (_, TargetVolume::EnemyPose { .. }) => {
                return Err("Inverse::EnemyLure requires EnemyPose or actor Contact");
            }
            _ => (),
        }
        Ok(())
    }
}

impl TargetVolume {
    pub fn validate(&self) -> Result<(), &'static str> {
        let finite = |p: &Point| p.iter().all(|x| x.is_finite());
        match self {
            Self::DynLaunch { platform_bhv, dest, horizon, .. } => {
                if platform_bhv.trim().is_empty() || !(1..=4096).contains(horizon)
                    || !matches!(dest.as_ref(), Self::ActiveStar | Self::Box { .. } | Self::Cylinder { .. } | Self::Platform { .. }) {
                    return Err("DynLaunch requires behavior, horizon 1..4096 and ActiveStar, Box, Cylinder or Platform destination");
                }
                dest.validate()
            }
            Self::Box { min, max }
                if !finite(min)
                    || !finite(max)
                    || (0..3).any(|i| min[i] >= max[i] || !(max[i] - min[i]).is_finite()) =>
            {
                Err("box requires finite min < max on every axis")
            }
            Self::Slab {
                center,
                normal,
                half_extents,
            } if !finite(center)
                || !finite(normal)
                || !dot(*normal, *normal).is_normal()
                || !finite(half_extents)
                || half_extents.iter().any(|x| *x <= 0.0) =>
            {
                Err("slab requires a finite center, nonzero normal and positive half_extents")
            }
            Self::Cylinder {
                x,
                z,
                r,
                y_min,
                y_max,
            } if ![x, z, r, y_min, y_max].iter().all(|x| x.is_finite())
                || *r <= 0.0
                || y_min >= y_max =>
            {
                Err("cylinder requires positive radius and y_min < y_max")
            }
            Self::GuideTransition {
                lookahead_min,
                lookahead_max,
                pad,
            } if lookahead_min > lookahead_max
                || *lookahead_max == 0
                || !pad.is_finite()
                || *pad <= 0.0 =>
            {
                Err("guide requires an ordered forward window and positive pad")
            }
            Self::PyramidTilt { nx, nz, squish, .. } if !(0.0..1.0).contains(&(nx*nx + nz*nz))
                || (*nx == 0. && *nz == 0.) || squish.as_ref().is_some_and(|p| !finite(p)) =>
                Err("pyramid requires a nonzero tilt inside the unit disc and a finite squish point"),
            Self::Painting { course } if !(1..=25).contains(course) => Err("course must be 1..25"),
            Self::Contact { behavior, pos, .. } if behavior.trim().is_empty() || !finite(pos) =>
                Err("contact requires a behavior and finite target"),
            Self::Platform { beh_hint } if beh_hint.trim().is_empty() => {
                Err("platform requires a behavior hint")
            }
            Self::EnemyPose { behavior, pos, frames, .. }
                if behavior.trim().is_empty() || !finite(pos) || !(1..=120).contains(frames) =>
            {
                Err("enemy pose requires a behavior, finite position and 1..120 frames")
            }
            _ => Ok(()),
        }
    }

    pub fn explicit(&self) -> Option<Volume> {
        self.validate().ok()?;
        match *self {
            Self::Box { min, max } => Some(Volume::cuboid(
                add(scale(min, 0.5), scale(max, 0.5)),
                scale(sub(max, min), 0.5),
            )),
            Self::Slab {
                center,
                normal,
                half_extents,
            } => {
                let n = unit(normal);
                let up = if n[1].abs() < 0.999 {
                    [0., 1., 0.]
                } else {
                    [0., 0., 1.]
                };
                let u = unit(cross(up, n));
                Some(Volume::Box {
                    center,
                    axes: [u, cross(n, u), n],
                    half: half_extents,
                })
            }
            Self::Cylinder {
                x,
                z,
                r,
                y_min,
                y_max,
            } => Some(Volume::Cylinder {
                center: [x, 0.5 * y_min + 0.5 * y_max, z],
                r,
                half_y: 0.5 * y_max - 0.5 * y_min,
            }),
            _ => None,
        }
    }
}

#[derive(Clone, Debug)]
pub enum Volume {
    Box {
        center: Point,
        axes: [Point; 3],
        half: Point,
    },
    Cylinder {
        center: Point,
        r: f32,
        half_y: f32,
    },
    /// Vertical extrusion of an actual floor triangle (including sloped triangles).
    Floor {
        vertices: [Point; 3],
        height: f32,
    },
}

impl Volume {
    pub fn contains(&self, p: Point) -> bool {
        match *self {
            Self::Box { center, axes, half } => {
                let offset = sub(p, center);
                (0..3).all(|i| dot(offset, axes[i]).abs() <= half[i])
            }
            Self::Cylinder { center, r, half_y } => {
                let [x, y, z] = sub(p, center);
                x.hypot(z) <= r && y.abs() <= half_y
            }
            Self::Floor { .. } => self.project(p) == p,
        }
    }

    pub fn cuboid(center: Point, half: Point) -> Self {
        Self::Box {
            center,
            half,
            axes: [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]],
        }
    }
    pub fn center(&self) -> Point {
        match *self {
            Self::Box { center, .. } | Self::Cylinder { center, .. } => center,
            Self::Floor {
                vertices: [a, b, c],
                height,
            } => {
                let edge = |u: Point, v: Point| (u[0] - v[0]).hypot(u[2] - v[2]);
                let (ab, bc, ca) = (edge(a, b), edge(b, c), edge(c, a));
                let incenter = scale(
                    add(add(scale(a, bc), scale(b, ca)), scale(c, ab)),
                    1. / (ab + bc + ca),
                );
                add(incenter, [0., height / 2., 0.])
            }
        }
    }

    /// Radius available at the interior sample, used to choose among several
    /// collision faces belonging to the same painting or platform.
    pub fn margin(&self) -> f32 {
        match *self {
            Self::Box { half, .. } => half.into_iter().fold(f32::INFINITY, f32::min),
            Self::Cylinder { r, half_y, .. } => r.min(half_y),
            Self::Floor {
                vertices: [a, b, c],
                height,
            } => {
                let edge = |u: Point, v: Point| (u[0] - v[0]).hypot(u[2] - v[2]);
                let twice_area = cross(sub(b, a), sub(c, a))[1].abs();
                (twice_area / (edge(a, b) + edge(b, c) + edge(c, a))).min(height / 2.)
            }
        }
    }

    /// For floors, clamp horizontally first, then vertically to the floor column.
    pub fn project(&self, p: Point) -> Point {
        match *self {
            Self::Box { center, axes, half } => {
                let d = sub(p, center);
                (0..3).fold(center, |q, i| {
                    add(q, scale(axes[i], dot(d, axes[i]).clamp(-half[i], half[i])))
                })
            }
            Self::Cylinder { center, r, half_y } => {
                let [x, y, z] = sub(p, center);
                let k = r / x.hypot(z).max(r);
                add(center, [x * k, y.clamp(-half_y, half_y), z * k])
            }
            Self::Floor {
                vertices: [a, b, c],
                height,
            } => {
                let n = cross(sub(b, a), sub(c, a));
                let mut q = [
                    p[0],
                    a[1] - ((p[0] - a[0]) * n[0] + (p[2] - a[2]) * n[2]) / n[1],
                    p[2],
                ];
                if [(a, b), (b, c), (c, a)]
                    .iter()
                    .any(|&(l, h)| cross(sub(h, l), sub(q, l))[1] * n[1] < 0.)
                {
                    q = [(a, b), (b, c), (c, a)]
                        .map(|(l, h)| {
                            let e = sub(h, l);
                            let t = ((p[0] - l[0]) * e[0] + (p[2] - l[2]) * e[2])
                                / (e[0] * e[0] + e[2] * e[2]);
                            add(l, scale(e, t.clamp(0., 1.)))
                        })
                        .into_iter()
                        .min_by(|l, h| {
                            (p[0] - l[0])
                                .hypot(p[2] - l[2])
                                .total_cmp(&(p[0] - h[0]).hypot(p[2] - h[2]))
                        })
                        .unwrap();
                }
                q[1] = p[1].clamp(q[1], q[1] + height);
                q
            }
        }
    }

    /// Near boundary, interior margin, and continuation along incoming momentum.
    pub fn samples(&self, from: Point, velocity: Point) -> [Point; 3] {
        let c = self.center();
        let d = if dot(velocity, velocity) > 1. {
            velocity
        } else {
            sub(c, from)
        };
        let far = self.project(add(c, scale(d, 65536.)));
        // Keep a boundary witness reachable even for very tall painting
        // columns or PU boxes. A percentage-only inset can cost thousands of units.
        let inset = |q| {
            let inward = sub(c, q);
            add(
                q,
                scale(
                    inward,
                    0.02_f32.min(1.0 / dot(inward, inward).sqrt().max(1.0)),
                ),
            )
        };
        [inset(self.project(from)), c, inset(far)]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn samples_stay_in_oriented_slab_and_cylinder() {
        for v in [
            TargetVolume::Slab {
                center: [10.; 3],
                normal: [1., 0., 1.],
                half_extents: [80., 12., 1.],
            },
            TargetVolume::Cylinder {
                x: 20.,
                z: -5.,
                r: 17.,
                y_min: 4.,
                y_max: 20.,
            },
        ] {
            let v = v.explicit().unwrap();
            let [near, center, far] = v.samples([-90.; 3], [1.; 3]);
            assert!(crate::dist(near, center) > 1. && crate::dist(far, center) > 1.);
            for p in [near, center, far] {
                assert!(crate::dist(v.project(p), p) < 0.001);
            }
        }
    }
    #[test]
    fn sloped_triangle_excludes_empty_half_of_bounding_box() {
        let v = Volume::Floor {
            vertices: [[0., 0., 0.], [10., 10., 0.], [0., 0., 10.]],
            height: 2.,
        };
        assert_eq!(v.project([2., 3., 2.]), [2., 3., 2.]);
        assert_eq!(v.project([8., 10., 8.]), [5., 7., 5.]);
    }

    #[test]
    fn speedbuild_bound_directive_validates_optional_constraints() {
        let ok = BoundDirective {
            kind: BoundKind::SpeedBuild,
            target: TargetVolume::Cylinder {
                x: 0.0,
                z: 0.0,
                r: 200.0,
                y_min: -100.0,
                y_max: 200.0,
            },
            weight: 4.0,
            next_target: None,
            min_speed: Some(150.0),
            target_yaw: Some(0x4000),
            actor_slot: None,
            required_action: Some(0x0100_088C),
        };
        assert!(ok.validate().is_ok());
        assert_eq!(ok.kind.name(), "Inverse::SpeedBuild");

        let neg_speed = BoundDirective {
            min_speed: Some(-10.0),
            ..ok.clone()
        };
        assert!(neg_speed.validate().is_err());

        let wrong_kind = BoundDirective {
            kind: BoundKind::InverseGoTo,
            ..ok
        };
        assert!(wrong_kind.validate().is_err());
    }
}

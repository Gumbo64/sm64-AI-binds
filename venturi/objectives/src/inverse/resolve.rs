#[path = "rng_steer.rs"]
mod rng_steer;
use super::*;
use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Obj, geo, layout::*};

pub(super) fn word(mem: &[u8], addr: usize) -> Option<u32> {
    Some(u32::from_le_bytes(
        mem.get(addr..addr + 4)?.try_into().ok()?,
    ))
}

pub(super) fn pointer(mem: &[u8], addr: usize) -> Option<usize> {
    word(mem, addr)
        .filter(|&p| p > 0 && (p as usize) < mem.len())
        .map(|p| p as usize)
}

pub(super) fn object_address(o: &Obj) -> usize {
    addrs().gObjectPool as usize + o.slot as usize * OBJECT_SIZE
}

pub(super) fn motion(mem: &[u8], o: &Obj, platform: bool, ttc_speed: u8) -> Option<Motion> {
    let addr = object_address(o);
    let f = |k| word(mem, addr + k).map(f32::from_bits);
    let a = |k| word(mem, addr + k).map(|x| x as i32 as f32);
    let rad = std::f32::consts::TAU / 65536.;
    let pitch = if o.bhv_name() == "bhvSeesawPlatform" {
        f(0xf4)?.trunc()
    } else {
        a(0x114)?
    };
    Some(Motion {
        id: o.id,
        slot: o.slot,
        origin: o.pos,
        velocity: [f(OBJ_oVelX)?, f(OBJ_oVelY)?, f(OBJ_oVelZ)?],
        basis: [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]].map(|v| rotate(v, face(o))),
        spin: scale([pitch, a(OBJ_oAngleVelYaw)?, a(0x11c)?], rad),
        platform,
        seesaw_velocity: (o.bhv_name() == "bhvSeesawPlatform")
            .then(|| f(0xf4))
            .flatten(),
        pendulum: if o.bhv_name() == "bhvTTCPendulum" {
            Some(Pendulum {
                angle: f(0xf8)?,
                vel: f(0xfc)?,
                accel: f(0x100)?,
                accel_dir: f(0xf4)?,
                delay: word(mem, addr + 0x104)? as i32,
                setting: ttc_speed,
            })
        } else {
            None
        },
    })
}

pub(super) fn platform_translation(mem: &[u8], o: &Obj, setting: u8) -> Option<Translation> {
    let base = object_address(o);
    let f = |k| word(mem, base + k).map(f32::from_bits);
    match o.bhv_name() {
        "bhvTTCElevator" => {
            let high = f(0xf8)?;
            let low = o.home[1];
            if !(low <= high) {
                return None;
            }
            Some(Translation::Elevator {
                low,
                high,
                speed: *[6., 10., 6., 0.].get(setting as usize)?,
                direction: f(0xf4)?,
                random_until: (setting == 2).then_some(word(mem, base + 0xfc)? as i32),
                timer: word(mem, base + OBJ_oTimer)? as i32,
            })
        }
        "bhvActivatedBackAndForthPlatform" if word(mem, base + 0x108)? != 0 => {
            Some(Translation::Activated(dyngeo::BackAndForth {
                max_offset: f(0xf4)?, offset: f(0xf8)?, vel: f(0xfc)?,
                countdown: word(mem, base + 0x100)? as i32,
            }))
        }
        "bhvPlatformOnTrack" if o.action == 2 => {
            let start = pointer(mem, base + 0xfc)?;
            let offset = pointer(mem, base + 0x100)?.checked_sub(start)?;
            if offset % 8 != 0 { return None; }
            let mut waypoints = Vec::new();
            for i in 0..256 {
                let w = mem.get(start + i * 8..start + i * 8 + 8)?;
                let short = |j| i16::from_le_bytes([w[j], w[j + 1]]);
                let flags = short(0);
                waypoints.push(dyngeo::Waypoint { flags, pos: [2,4,6].map(|j| short(j) as f32) });
                if flags == -1 { break; }
            }
            if waypoints.last()?.flags != -1 || offset / 8 >= waypoints.len() - 1 { return None; }
            Some(Translation::Track(dyngeo::TrackPlatform {
                pos: o.pos, speed: f(0xb8)?, waypoints, prev: offset / 8,
                prev_flags: word(mem, base + 0x104)? as i32,
                return_to_start: o.beh_params & (1 << 24) != 0,
                ski_lift: o.raw_1ac[0] == 0,
            }))
        }
        _ => None,
    }
}

pub(super) fn hitbox(mem: &[u8], obj: usize) -> Option<(f32, f32, f32)> {
    let f = |k| word(mem, obj + k).map(f32::from_bits);
    let (r, h, down) = (f(OBJ_hitboxRadius)?, f(OBJ_hitboxHeight)?, f(0x208)?);
    (r.is_finite() && h.is_finite() && down.is_finite() && r > 0. && h > 0.).then_some((r, h, down))
}

pub(super) fn overlap(mem: &[u8], o: &Obj) -> Option<Volume> {
    let mario = pointer(mem, addrs().gMarioStates as usize + MARIO_marioObj)?;
    let (mr, mh, md) = hitbox(mem, mario)?;
    let (r, h, d) = hitbox(mem, object_address(o))?;
    TargetVolume::Cylinder {
        x: o.pos[0],
        z: o.pos[2],
        r: r + mr,
        y_min: o.pos[1] - d + md - mh,
        y_max: o.pos[1] - d + md + h,
    }
    .explicit()
}

fn warp_object(mem: &[u8], area: usize, id: u8) -> Option<usize> {
    let mut ptr = pointer(mem, area + 0x14)?;
    for _ in 0..256 {
        if *mem.get(ptr)? == id {
            return pointer(mem, ptr + 4);
        }
        ptr = pointer(mem, ptr + 8)?;
    }
    None
}

fn painting(mem: &[u8], area: usize, course: u8, types: &mut Vec<i16>) -> Option<Vec<Volume>> {
    let warps = pointer(mem, area + 0x18)?;
    let mut volumes = Vec::new();
    for tri in geo::read_floors(mem).0 {
        let index = i32::from(tri.kind) - 0xd3;
        if !(0..0x2d).contains(&index) {
            continue;
        }
        let node = warps + 4 * index as usize;
        if *mem.get(node)? != 0
            && obrrt_core::course_of_level((*mem.get(node + 1)? & 0x7f) as u32) == course as i16
            && tri.n[1] > 0.01
        {
            // get_painting_warp_node caps only the last three warp indices.
            types.push(tri.kind);
            volumes.push(Volume::Floor {
                vertices: tri.v,
                height: if index >= 0x2a { 80. } else { 65536. },
            });
        }
    }
    Some(volumes)
}

/// Bind against the current worker's restored memory. Missing geometry, guide
/// events or tangible objects leave this binding dormant for this expansion.
pub fn bind(
    st: &St,
    mem: &[u8],
    binding: &BoundDirective,
    guide: Option<Volume>,
) -> Option<Box<dyn Objective>> {
    bind_for_search(st, mem, binding, guide, false)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum RejectReason {
    Zone,
    Dist,
    VelOrAction,
    PhaseOrRng,
    NoSolution,
    Other,
}

impl RejectReason {
    fn name(self) -> &'static str {
        match self {
            Self::Zone => "Zone",
            Self::Dist => "Dist",
            Self::VelOrAction => "VelOrAction",
            Self::PhaseOrRng => "PhaseOrRng",
            Self::NoSolution => "NoSolution",
            Self::Other => "Other",
        }
    }
}

// Scope collection to actual expansion picks. The binding adapter calls
// bind_for_search through a fixed Option API shared with non-search clients.
type Rejects = Vec<(&'static str, &'static str)>;
thread_local! {
    static REJECTS: std::cell::RefCell<Option<Rejects>> = const { std::cell::RefCell::new(None) };
}

impl InverseGoTo {
    pub fn capture_rejects<T>(resolve: impl FnOnce() -> T) -> (T, Rejects) {
        struct Restore(Option<Rejects>);
        impl Drop for Restore {
            fn drop(&mut self) {
                REJECTS.set(self.0.take());
            }
        }
        let _guard = Restore(REJECTS.replace(Some(Vec::new())));
        (resolve(), REJECTS.take().unwrap_or_default())
    }
}

// Classify only failed bindings. Never repeat a solver or read WASM again.
fn reason(s: &St, b: &BoundDirective, outside_horizon: bool) -> RejectReason {
    use RejectReason::*;
    use obrrt_core::target::ContactMode;
    match &b.target {
        TargetVolume::PedroLaunch { slot } => return if s.level != 14 {
            Zone
        } else if s.ttc_speed != dyngeo::TTC_SPEED_RANDOM {
            PhaseOrRng
        } else if s.hdist(dynamic::PEDRO) >= 24. {
            Dist
        } else if !matches!(s.action, 0x0300_0888 | 0x0000_0479) {
            VelOrAction
        } else {
            let Some(bob) = s.objects().iter().find(|o| o.slot == *slot && o.bhv_name() == "bhvTTCPendulum") else {
                return Other;
            };
            if !(64..=160).contains(&bob.timer) {
                PhaseOrRng
            } else if (s.pos[1] - dynamic::PEDRO[1]).abs() >= 1. {
                Dist
            } else {
                NoSolution
            }
        },
        TargetVolume::TtcFastDraw { .. } if s.zone() != (14, 1) => return Zone,
        TargetVolume::Contact { mode, behavior, slot, .. }
            if matches!(behavior.as_str(), "bhvSmallBully" | "bhvBigBully")
                && matches!(mode, ContactMode::Launch | ContactMode::Throw) => {
            if !s.controllable() || s.holding {
                return VelOrAction;
            }
            let Some(o) = s.objects().iter().find(|o| o.slot == *slot && o.bhv_name() == behavior) else {
                return Other;
            };
            let dy = (s.pos[1] - o.pos[1]).abs();
            return match mode {
                ContactMode::Launch if o.action >= 100 => VelOrAction,
                ContactMode::Launch if s.hdist(o.home) > 1000. || dy > 300. => Dist,
                ContactMode::Throw if !(0..=3).contains(&o.action) => VelOrAction,
                ContactMode::Throw if s.hdist(o.pos) > 900. || dy > 350. => Dist,
                _ => Other,
            };
        }
        TargetVolume::ElevatorRide { slot } if s.floor_obj != Some(*slot) => return VelOrAction,
        _ => {}
    }
    match b.kind {
        BoundKind::RngSteer if !s.controllable() => VelOrAction,
        BoundKind::RngSteer => PhaseOrRng,
        BoundKind::Cannon if s.action != ACT_IN_CANNON || s.action_state != 2 => VelOrAction,
        BoundKind::Wallkick if !s.action_has(ACT_FLAG_AIR) => VelOrAction,
        BoundKind::Wallkick => {
            let kick_ready = s.action == 0x0000_08a7
                && s.action_timer < 2
                && s.prev_action & ACT_FLAG_AIR != 0;
            if !kick_ready && s.forward_vel.abs() <= 16. {
                VelOrAction
            } else {
                NoSolution
            }
        }
        BoundKind::Arc if matches!(s.action, ACT_IN_CANNON | ACT_FLYING) => VelOrAction,
        BoundKind::EnemyLure if !s.controllable() => VelOrAction,
        BoundKind::InverseGoTo if outside_horizon => Dist,
        BoundKind::InverseGoTo => Other,
        _ => NoSolution,
    }
}

/// Search steering respects the atlas's current 100-coin routing lane.
pub fn bind_for_search(
    st: &St,
    mem: &[u8],
    binding: &BoundDirective,
    guide: Option<Volume>,
    coin_star_only: bool,
) -> Option<Box<dyn Objective>> {
    let mut outside_horizon = false;
    let result = resolve(st, mem, binding, guide, coin_star_only, &mut outside_horizon);
    if result.is_none() && binding.weight > 0. {
        REJECTS.with_borrow_mut(|events| {
            if let Some(events) = events {
                events.push((binding.kind.name(), reason(st, binding, outside_horizon).name()));
            }
        });
    }
    result
}

fn resolve(
    st: &St,
    mem: &[u8],
    binding: &BoundDirective,
    guide: Option<Volume>,
    coin_star_only: bool,
    outside_horizon: &mut bool,
) -> Option<Box<dyn Objective>> {
    binding.validate().ok()?;
    if let TargetVolume::Contact { slot, behavior, mode, pos } = &binding.target {
        use obrrt_core::target::ContactMode;
        if *mode == ContactMode::Throw && matches!(binding.kind, BoundKind::EnemyLure) && behavior == "bhvSmallBully" {
            let uphill = st.zone() == (19, 1) && *slot == 27 && matches!(pos[1], -2457. | -2149.);
            return super::bullyfst::escort(st, binding, *slot, *pos, uphill);
        }
        if *mode == ContactMode::Launch && matches!(behavior.as_str(), "bhvSmallBully" | "bhvBigBully") {
            return super::bullyfst::bind(st, binding, *slot, behavior, *pos);
        }
        return super::contact::bind(st, mem, binding, *slot, behavior, *mode, *pos);
    }
    match binding.kind {
        BoundKind::RngSteer => return rng_steer::bind(st, binding),
        BoundKind::DynLaunch => return dyn_launch::bind(st, mem, binding, coin_star_only),
        BoundKind::DynGeo => return dynamic::bind(st, mem, binding),
        BoundKind::Wallclip | BoundKind::PusherClip => return clip::bind(st, mem, binding),
        BoundKind::EnemyLure => return enemy::bind(st, mem, binding),
        BoundKind::SpeedBuild if speedbuild::is_moat_target(st, binding) => {
            return speedbuild::bind_moat(st, mem, binding);
        }
        BoundKind::SpeedBuild => return speedbuild::bind(st, mem, binding, guide, coin_star_only),
        BoundKind::Cannon if st.action != ACT_IN_CANNON || st.action_state != 2 => return None,
        BoundKind::Wallkick => {
            if !st.action_has(ACT_FLAG_AIR) {
                return None;
            }
            let kick_ready = st.action == 0x0000_08a7
                && st.action_timer < 2
                && st.prev_action & ACT_FLAG_AIR != 0;
            if !kick_ready && st.forward_vel.abs() <= 16. {
                return None;
            }
        }
        BoundKind::Arc if matches!(st.action, ACT_IN_CANNON | ACT_FLYING) => return None,
        _ => (),
    }
    geo::want_static_floors();
    geo::observe_floors(mem, st);
    let mut moving = None;
    let mut translation = None;
    let mut painting_types = Vec::new();
    let mut pickup = None;
    let area = || pointer(mem, addrs().gCurrentArea as usize);
    let target = &binding.target;
    let shapes = match target {
        TargetVolume::GuideTransition { .. } => vec![guide?],
        TargetVolume::Painting { course } => painting(mem, area()?, *course, &mut painting_types)?,
        TargetVolume::Platform { beh_hint } => {
            let mut objects: Vec<_> = st
                .objects()
                .iter()
                .filter(|o| o.bhv_name().contains(beh_hint))
                .collect();
            objects.sort_by(|a, b| dist(a.pos, st.pos).total_cmp(&dist(b.pos, st.pos)));
            let (o, tris) = objects.into_iter().find_map(|o| {
                let tris = geo::platform_floors(mem, object_address(o) as u32);
                (!tris.is_empty()).then_some((o, tris))
            })?;
            moving = Some(motion(mem, o, true, st.ttc_speed)?);
            translation = platform_translation(mem, o, st.ttc_speed);
            tris.into_iter()
                .filter(|tri| tri.n[1] > 0.01)
                .map(|t| Volume::Floor {
                    vertices: t.v,
                    height: 78.,
                })
                .collect()
        }
        TargetVolume::NearestDoor
        | TargetVolume::Warp { .. }
        | TargetVolume::NearestCoin
        | TargetVolume::NearestRedCoin
        | TargetVolume::ActiveStar => {
            let warp = if let TargetVolume::Warp { id } = target {
                Some(warp_object(mem, area()?, *id)?)
            } else {
                None
            };
            let (o, shape) = st
                .objects()
                .iter()
                .filter(|o| {
                    o.intangible_timer == 0
                        && match target {
                            TargetVolume::NearestDoor => {
                                o.interact_type & (INTERACT_DOOR | INTERACT_WARP_DOOR) != 0
                            }
                            TargetVolume::Warp { .. } => Some(object_address(o)) == warp,
                            TargetVolume::NearestCoin => o.interact_type & INTERACT_COIN != 0,
                            TargetVolume::NearestRedCoin => {
                                o.interact_type & INTERACT_COIN != 0 && o.bhv_name() == "bhvRedCoin"
                            }
                            _ => {
                                o.interact_type & INTERACT_STAR_OR_KEY != 0
                                    && !o.bhv_name().contains("Key")
                                    && crate::star::star_of(st, o).map_or(!coin_star_only, |(c, i)| {
                                        (!coin_star_only || i == 6)
                                            && !st.has_star(c, i)
                                            && !crate::star::star_blocked(st, c, i)
                                    })
                            }
                        }
                })
                .filter_map(|o| Some((o, overlap(mem, o)?)))
                .min_by(|a, b| {
                    dist(a.1.project(st.pos), st.pos).total_cmp(&dist(b.1.project(st.pos), st.pos))
                })?;
            moving = Some(motion(mem, o, false, st.ttc_speed)?);
            pickup = match target {
                TargetVolume::NearestCoin | TargetVolume::NearestRedCoin => Some(Pickup::Coin),
                TargetVolume::ActiveStar => Some(Pickup::Star(crate::star::star_of(st, o))),
                _ => None,
            };
            vec![shape]
        }
        _ => vec![target.explicit()?],
    };
    if shapes.is_empty() {
        return None;
    }
    // A wide box or multi-triangle platform needs only one reachable edge.
    // Painting and guide bindings have their own approach windows.
    if matches!(binding.kind, BoundKind::InverseGoTo)
        && !matches!(target, TargetVolume::Painting { .. } | TargetVolume::GuideTransition { .. })
        // ABC Trials uses long runway-to-ledge boxes in its replacement BoB.
        && !(st.zone() == (9, 1)
            && matches!(target, TargetVolume::Box { .. })
            && std::env::var_os("VENTURI_WASM_OVERRIDE").is_some())
        && shapes.iter().all(|shape| {
            let near = shape.project(st.pos);
            let dy = near[1] - st.pos[1];
            st.hdist(near) > 1500. || dy > 600. || dy < -900.
        })
    {
        *outside_horizon = true;
        return None;
    }
    // Feasibility gate: reject Wallkick / Arc when the target is unreachable.
    if matches!(binding.kind, BoundKind::Wallkick | BoundKind::Arc) {
        if let Some(shape) = shapes.first() {
            let center = shape.center();
            let dy = center[1] - st.pos[1];
            let hdist = st.hdist(center);
            match binding.kind {
                BoundKind::Wallkick => {
                    // A kick followed by a dive can touch the bottom of a
                    // pickup beyond the plain kick's center-distance horizon.
                    if (dy > 500. || hdist > st.forward_vel.abs() * 16. + 200.)
                        && solver::dive_policies(st, shape, binding.kind).is_empty()
                    {
                        return None;
                    }
                }
                BoundKind::Arc => {
                    // Max arc peak ≈ 800u; horizontal ≈ 48 × 35 + approach.
                    if dy > 800. || hdist > 3000. {
                        return None;
                    }
                }
                _ => {}
            }
        }
    }
    if matches!(binding.kind, BoundKind::WallKickClimb) {
        let vol = shapes.into_iter().next()?;
        return crate::extra::tech::wallkick::Climb::bound(st, vol, binding.weight)
            .map(|c| Box::new(c) as Box<dyn Objective>);
    }
    Some(Box::new(InverseGoTo {
        kind: binding.kind,
        zone: st.zone(),
        shapes,
        collision: Collision::from_memory(st, mem),
        motion: moving,
        translation,
        weight: binding.weight,
        label: format!("{target:?}"),
        painting_types,
        pickup,
        next_target: binding.next_target.as_ref().and_then(TargetVolume::explicit),
    }))
}

#[cfg(test)]
mod telemetry_tests {
    use super::*;

    fn binding(kind: BoundKind, target: TargetVolume) -> BoundDirective {
        BoundDirective {
            kind, target, weight: 1., next_target: None, actor_slot: None,
            min_speed: None, target_yaw: None, required_action: None,
        }
    }

    #[test]
    fn wallkick_dive_can_reach_a_high_volume_by_its_lower_edge() {
        let mut st = St {
            action: 0x0000_08a7,
            prev_action: 0x0100_088c,
            forward_vel: 30.,
            ..Default::default()
        };
        let target = TargetVolume::Cylinder { x: 900., z: 0., r: 100., y_min: 480., y_max: 720. };
        let wall = binding(BoundKind::Wallkick, target);
        assert!(bind(&st, &[], &wall, None).is_some());
        st.action_timer = 2;
        assert!(bind(&st, &[], &wall, None).is_none());
    }

    #[test]
    fn reject_capture_is_scoped_and_does_not_change_binding() {
        let st = St::default();
        let wall = binding(BoundKind::Wallkick, TargetVolume::Box { min: [0.; 3], max: [5.; 3] });
        let rng = binding(BoundKind::RngSteer, TargetVolume::TtcFastDraw { slot: 12 });
        assert!(bind(&st, &[], &wall, None).is_none());
        let (inner, outer) = InverseGoTo::capture_rejects(|| {
            assert!(bind(&st, &[], &wall, None).is_none());
            let (_, inner) = InverseGoTo::capture_rejects(|| bind(&st, &[], &rng, None));
            assert!(bind(&st, &[], &wall, None).is_none());
            inner
        });
        assert_eq!(inner, [("Inverse::RngSteer", "Zone")]);
        assert_eq!(outer, [("Inverse::Wallkick", "VelOrAction"); 2]);
        assert!(InverseGoTo::capture_rejects(|| ()).1.is_empty());
    }

    #[test]
    fn pedro_rejections_follow_the_launch_gates() {
        let b = binding(BoundKind::DynGeo, TargetVolume::PedroLaunch { slot: 12 });
        let mut s = St { level: 14, area: 1, ttc_speed: 0, ..Default::default() };
        let reject = |s: &St| {
            let (result, events) = InverseGoTo::capture_rejects(|| bind(s, &[], &b, None));
            assert!(result.is_none());
            assert_eq!(events[0].0, "Inverse::DynGeo");
            events[0].1
        };
        assert_eq!(reject(&s), "PhaseOrRng");
        s.ttc_speed = dyngeo::TTC_SPEED_RANDOM;
        assert_eq!(reject(&s), "Dist");
        s.pos = dynamic::PEDRO;
        assert_eq!(reject(&s), "VelOrAction");
        s.action = 0x0300_0888;
        assert_eq!(reject(&s), "Other");
    }
}

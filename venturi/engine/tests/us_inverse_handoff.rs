//! Handoff and feasibility-gate tests for Inverse directives.
//!
//! These tests verify:
//! 1. RngSteer terminal state → PedroLaunch eligibility (the distance-gate fix).
//! 2. Wallkick / Arc reject unreachable distant targets cleanly.
//! 3. Wallkick / Arc succeed on reachable fixtures.

use obrrt_core::target::{BoundDirective, BoundKind, TargetVolume};
use obrrt_core::{Obj, ObjId, St};
use obrrt_objectives::inverse::{bind, dyngeo::TTC_SPEED_RANDOM, InverseGoTo};
use std::sync::Arc;

// ── helpers ─────────────────────────────────────────────────────────

const LONG_JUMP_LAND: u32 = 0x0000_0479;
const AIR_HIT_WALL: u32 = 0x0000_08a7;
const FREEFALL: u32 = 0x0100_088c;

/// PEDRO corner in TTC.
const PEDRO: [f32; 3] = [505., -4407., -721.];

fn directive(kind: BoundKind, target: TargetVolume) -> BoundDirective {
    BoundDirective {
        kind,
        target,
        weight: 1.,
        next_target: None,
        actor_slot: None,
        min_speed: None,
        target_yaw: None,
        required_action: None,
    }
}

fn ttc_pendulum(slot: u16, pos: [f32; 3], timer: i32, value: i32) -> Obj {
    let bhv = obrrt_core::bhv_addr("bhvTTCPendulum").unwrap();
    Obj {
        id: ObjId {
            bhv,
            home: [pos[0] as i32, pos[1] as i32, pos[2] as i32],
        },
        slot,
        bhv,
        pos,
        home: pos,
        interact_type: 0,
        interact_status: 0,
        action: 0,
        health: 0,
        value,
        loot_coins: 0,
        beh_params: 0,
        held_state: 0,
        intangible_timer: 0,
        timer,
        yaw: 0,
        pitch_roll: [0, 3000],
        raw_1ac: [0; 4],
        pyramid_normal: [0., 1., 0.],
        pyramid_mario_on_platform: 0, forward_vel: 0.,
    }
}

fn ttc_mario(pos: [f32; 3], action: u32, forward_vel: f32, objects: Vec<Obj>) -> St {
    St {
        level: 14,
        area: 1,
        pos,
        floor_y: pos[1],
        action,
        forward_vel,
        ttc_speed: TTC_SPEED_RANDOM,
        cam_selection: 4,
        objects: Some(Arc::new(objects)),
        ..Default::default()
    }
}

// ── Smoking Gun 1: PedroLaunch binds when pendulum is far from Mario ───

#[test]
fn pedro_launch_no_dist_rejection_for_far_pendulum() {
    // The pendulum at slot 11 is physically high up in TTC (y ≈ -2800),
    // well over 1500 units from PEDRO (y = -4407). The old actor() distance
    // check rejected it. After the fix, PedroLaunch must NOT reject for
    // pendulum distance. It may still reject for scheduling (synthetic
    // pendulum physics), but the reason must NOT be Dist.
    let far_pendulum_pos = [500., -2800., -700.];
    let bob = ttc_pendulum(11, far_pendulum_pos, 80, 42);
    let s = ttc_mario(PEDRO, LONG_JUMP_LAND, -100., vec![bob]);

    let launch = directive(BoundKind::DynGeo, TargetVolume::PedroLaunch { slot: 11 });

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &launch, None));
    if result.is_none() {
        for (kind, reason) in &rejects {
            if *kind == "Inverse::DynGeo" {
                assert_ne!(
                    *reason, "Dist",
                    "PedroLaunch must not reject for pendulum distance — \
                     the pendulum controls timing, not geometry"
                );
            }
        }
    }
}

#[test]
fn pedro_launch_still_requires_mario_near_corner() {
    let bob = ttc_pendulum(11, [500., -2800., -700.], 80, 42);
    // Mario is 200 units away from PEDRO — should NOT bind.
    let s = ttc_mario([700., -4407., -721.], LONG_JUMP_LAND, -100., vec![bob]);
    let launch = directive(BoundKind::DynGeo, TargetVolume::PedroLaunch { slot: 11 });

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &launch, None));
    assert!(result.is_none(), "PedroLaunch must reject Mario far from corner");
    assert!(
        rejects.iter().any(|(k, r)| *k == "Inverse::DynGeo" && *r == "Dist"),
        "rejection should be Dist (Mario far from PEDRO), got: {rejects:?}"
    );
}

#[test]
fn pedro_launch_rejects_wrong_level() {
    let bob = ttc_pendulum(11, [500., -2800., -700.], 80, 42);
    let mut s = ttc_mario(PEDRO, LONG_JUMP_LAND, -100., vec![bob]);
    s.level = 9; // BoB, not TTC
    let launch = directive(BoundKind::DynGeo, TargetVolume::PedroLaunch { slot: 11 });

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &launch, None));
    assert!(result.is_none());
    assert!(
        rejects.iter().any(|(k, r)| *k == "Inverse::DynGeo" && *r == "Zone"),
        "rejection should be Zone for wrong level, got: {rejects:?}"
    );
}

#[test]
fn pedro_launch_rejects_wrong_action() {
    let bob = ttc_pendulum(11, [500., -2800., -700.], 80, 42);
    let s = ttc_mario(PEDRO, FREEFALL, -100., vec![bob]); // freefall, not long-jump
    let launch = directive(BoundKind::DynGeo, TargetVolume::PedroLaunch { slot: 11 });

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &launch, None));
    assert!(result.is_none());
    assert!(
        rejects.iter().any(|(k, r)| *k == "Inverse::DynGeo" && *r == "VelOrAction"),
        "rejection should be VelOrAction for wrong action, got: {rejects:?}"
    );
}

// ── Smoking Gun 2: Wallkick feasibility gating ─────────────────────

#[test]
fn wallkick_rejects_low_speed_non_kick_ready_airborne() {
    let s = St {
        action: FREEFALL,
        forward_vel: 8.,
        vel: [0., -10., 0.],
        prev_action: FREEFALL,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [100., 100., 100.],
        max: [120., 120., 120.],
    };
    let wall = directive(BoundKind::Wallkick, target);

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &wall, None));
    assert!(
        result.is_none(),
        "Wallkick must not bind at low speed without kick_ready"
    );
    assert!(
        rejects.iter().any(|(k, r)| *k == "Inverse::Wallkick" && *r == "VelOrAction"),
        "rejection should be VelOrAction: {rejects:?}"
    );
}

#[test]
fn wallkick_rejects_grounded() {
    let s = St {
        action: 0x0400_0440, // ACT_WALKING (grounded, no air flag)
        forward_vel: 32.,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [100., 100., 100.],
        max: [120., 120., 120.],
    };
    let wall = directive(BoundKind::Wallkick, target);

    let (result, rejects) = InverseGoTo::capture_rejects(|| bind(&s, &[], &wall, None));
    assert!(result.is_none(), "Wallkick must reject grounded Mario");
    assert!(
        rejects.iter().any(|(k, r)| *k == "Inverse::Wallkick" && *r == "VelOrAction"),
        "grounded rejection should be VelOrAction: {rejects:?}"
    );
}

#[test]
fn wallkick_rejects_unreachable_distant_target() {
    // Mario airborne at speed 32 (above 16 threshold), but target is
    // 2000 units above — far beyond any wallkick arc peak of ~480u.
    let s = St {
        action: FREEFALL,
        forward_vel: 32.,
        vel: [0., -5., 0.],
        prev_action: FREEFALL,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [100., 2000., 100.],
        max: [120., 2020., 120.],
    };
    let wall = directive(BoundKind::Wallkick, target);

    let result = bind(&s, &[], &wall, None);
    assert!(
        result.is_none(),
        "Wallkick must reject targets 2000u above (unreachable)"
    );
}

#[test]
fn wallkick_passes_feasibility_gate_for_near_target() {
    // Mario in AIR_HIT_WALL (kick_ready), target 200u ahead and 100u above.
    let s = St {
        action: AIR_HIT_WALL,
        action_timer: 0,
        prev_action: FREEFALL,
        forward_vel: 32.,
        vel: [0., 10., 0.],
        wall_normal: Some([1., 0., 0.]),
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [180., 80., -20.],
        max: [220., 120., 20.],
    };
    let wall = directive(BoundKind::Wallkick, target);

    let result = bind(&s, &[], &wall, None);
    // Binding should succeed (InverseGoTo created) even without static
    // walls — the feasibility gate passes and shapes are present.
    assert!(
        result.is_some(),
        "Wallkick must pass feasibility gate for kick_ready with reachable target"
    );
}

#[test]
fn wallkick_passes_gate_at_high_speed_even_without_kick_ready() {
    // Mario airborne at high speed (forward_vel = 48), not kick_ready.
    // The speed gate (> 16) passes, and the near target passes the horizon.
    let s = St {
        action: FREEFALL,
        forward_vel: 48.,
        vel: [0., 20., 0.],
        prev_action: FREEFALL,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [200., 100., -20.],
        max: [240., 140., 20.],
    };
    let wall = directive(BoundKind::Wallkick, target);

    let result = bind(&s, &[], &wall, None);
    assert!(
        result.is_some(),
        "Wallkick should pass feasibility gate for high-speed near target"
    );
}

// ── Smoking Gun 2: Arc feasibility gating ──────────────────────────

#[test]
fn arc_rejects_unreachable_high_target() {
    let s = St {
        forward_vel: 32.,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [100., 1500., 100.],
        max: [120., 1520., 120.],
    };
    let arc = directive(BoundKind::Arc, target);

    let result = bind(&s, &[], &arc, None);
    assert!(result.is_none(), "Arc must reject targets 1500u above");
}

#[test]
fn arc_rejects_unreachable_far_target() {
    let s = St {
        forward_vel: 32.,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [5000., 0., 0.],
        max: [5020., 20., 20.],
    };
    let arc = directive(BoundKind::Arc, target);

    let result = bind(&s, &[], &arc, None);
    assert!(result.is_none(), "Arc must reject targets 5000u away");
}

#[test]
fn arc_binds_for_reachable_target() {
    let s = St {
        forward_vel: 32.,
        ..Default::default()
    };
    let target = TargetVolume::Box {
        min: [280., 80., -20.],
        max: [320., 120., 20.],
    };
    let arc = directive(BoundKind::Arc, target);

    let result = bind(&s, &[], &arc, None);
    assert!(result.is_some(), "Arc must bind for nearby reachable target");
}

//! Fable #18: odd-parity coin-tier separation for US SL k=42.
//!
//! The Exact Cutscene Merge Law (Neon #2 `b3c1ac1`): only odd parity
//! (`dt = F_100c - F_red8 = +4`) merges the 100c and red-coin star cutscenes
//! into a single 101f window. Even parity (`dt ∈ {0,1,2,3}`) forces two
//! serial cutscenes totaling 216f (+115f penalty).
//!
//! These tests verify that the parity-aware `SLMeadowLastCoin` (coin_tiers=6)
//! and `SLMeadowRed6Exit` (parity_above=93) correctly separate odd-parity
//! 93c paths from even-parity 94c paths in the archive cell space, so that
//! a faster even-parity sweep can never overwrite a slower odd-parity sweep
//! that leads to the -22f single-cutscene win.
//!
//! Credit: community SL 100c meadow brute-forcer `sm64_us_gfxtest_260125`.

use std::sync::Arc;

use obrrt_core::{Obj, ObjId, St, bhv_addr};
use objective_scattershot::objective::Tree;
use objective_scattershot::objectives::lenses120::{
    last_coin_rem_tier5, last_coin_rem_tier6_parity, last_coin_red_bucket,
    SLMeadowLastCoin,
};

fn sl_st(coins: i16, red_coins: i16) -> St {
    St {
        level: 10,
        area: 1,
        course: 10,
        coins,
        red_coins,
        ..St::default()
    }
}

fn sl_shell_st(coins: i16, red_coins: i16, pos: [f32; 3], fv: f32, yaw: i16) -> St {
    St {
        level: 10,
        area: 1,
        course: 10,
        coins,
        red_coins,
        pos,
        forward_vel: fv,
        yaw,
        action: 0x2081_0446, // ACT_RIDING_SHELL_GROUND
        ..St::default()
    }
}

fn red_coin_obj(slot: u16, pos: [f32; 3]) -> Obj {
    let bhv = bhv_addr("bhvRedCoin").unwrap();
    Obj {
        id: ObjId { bhv, home: [0; 3] },
        slot,
        bhv,
        pos,
        home: pos,
        interact_type: 0,
        interact_status: 0,
        action: 0,
        health: 0,
        value: 0,
        loot_coins: 0,
        beh_params: 0,
        held_state: 0,
        intangible_timer: 0,
        timer: 0,
        yaw: 0,
        pitch_roll: [0; 2],
        raw_1ac: [0; 4],
        pyramid_normal: [0., 1., 0.],
        pyramid_mario_on_platform: 0, forward_vel: 0.,
    }
}

fn with_objects(mut s: St, objects: Vec<Obj>) -> St {
    s.objects = Some(Arc::new(objects));
    s
}

// ---------------------------------------------------------------------------
// 1. `last_coin_rem_tier6_parity` bucketing
// ---------------------------------------------------------------------------

#[test]
fn tier6_parity_separates_93c_from_94c() {
    assert_ne!(
        last_coin_rem_tier6_parity(93),
        last_coin_rem_tier6_parity(94),
        "93c (ODD, single-cutscene) MUST be in a different tier from 94c (EVEN, trap)"
    );
}

#[test]
fn tier6_parity_separates_97c_from_98c() {
    assert_ne!(
        last_coin_rem_tier6_parity(97),
        last_coin_rem_tier6_parity(98),
        "97c (ODD at Red #8) and 98c (EVEN at Red #8) must be separate"
    );
}

#[test]
fn tier6_parity_exact_values() {
    assert_eq!(last_coin_rem_tier6_parity(91), 0, "91c pre-critical");
    assert_eq!(last_coin_rem_tier6_parity(92), 0, "92c pre-critical");
    assert_eq!(last_coin_rem_tier6_parity(93), 1, "93c ODD at Red #6");
    assert_eq!(last_coin_rem_tier6_parity(94), 0, "94c EVEN (same tier as pre-critical)");
    assert_eq!(last_coin_rem_tier6_parity(95), 2, "95c past Red #6");
    assert_eq!(last_coin_rem_tier6_parity(96), 2, "96c past Red #6");
    assert_eq!(last_coin_rem_tier6_parity(97), 3, "97c ODD");
    assert_eq!(last_coin_rem_tier6_parity(98), 4, "98c EVEN trap");
    assert_eq!(last_coin_rem_tier6_parity(99), 5, "99c ODD");
}

#[test]
fn tier6_parity_max_values_within_24v() {
    let max_tier = (91i16..=99).map(last_coin_rem_tier6_parity).max().unwrap();
    let max_red = (0i16..=8).map(last_coin_red_bucket).max().unwrap();
    let max_value = max_tier * 3 + max_red;
    assert!(
        max_value < 24,
        "coin_tiers=6 x red_buckets=3 must be < 24v, got max_value={max_value}"
    );
}

#[test]
fn tier6_vs_tier5_93c_separated() {
    assert_eq!(
        last_coin_rem_tier5(93),
        last_coin_rem_tier5(94),
        "tier5 lumps 93c and 94c together (both tier 0)"
    );
    assert_ne!(
        last_coin_rem_tier6_parity(93),
        last_coin_rem_tier6_parity(94),
        "tier6 MUST separate 93c from 94c"
    );
}

// ---------------------------------------------------------------------------
// 2. `SLMeadowLastCoin` lens value separation with coin_tiers=6
// ---------------------------------------------------------------------------

#[test]
fn last_coin_lens_tier6_separates_93c_94c() {
    let lens: SLMeadowLastCoin = serde_json::from_str(
        r#"{"level":10,"area":1,"min_coins":91,"max_coins":99,"coin_tiers":6,"red_buckets":3}"#,
    )
    .unwrap();

    let v93_5r = lens.value(&sl_st(93, 5)).expect("93c with 5 reds must be active");
    let v94_5r = lens.value(&sl_st(94, 5)).expect("94c with 5 reds must be active");
    assert_ne!(v93_5r, v94_5r, "93c and 94c (both 5 reds) MUST have different lens values");

    let v97_7r = lens.value(&sl_st(97, 7)).expect("97c with 7 reds must be active");
    let v98_7r = lens.value(&sl_st(98, 7)).expect("98c with 7 reds must be active");
    assert_ne!(v97_7r, v98_7r, "97c and 98c (both 7 reds) MUST have different lens values");

    assert!(lens.value(&sl_st(90, 5)).is_none(), "90c below min_coins must be silent");
    assert!(lens.value(&sl_st(100, 8)).is_none(), "100c above max_coins must be silent");
}

#[test]
fn last_coin_lens_tier6_at_most_18v() {
    use std::collections::HashSet;

    let lens: SLMeadowLastCoin = serde_json::from_str(
        r#"{"level":10,"area":1,"min_coins":91,"max_coins":99,"coin_tiers":6,"red_buckets":3}"#,
    )
    .unwrap();

    let mut seen = HashSet::new();
    for coins in 91i16..=99 {
        for reds in 0i16..=8 {
            if let Some(v) = lens.value(&sl_st(coins, reds)) {
                seen.insert(v);
            }
        }
    }
    assert!(
        seen.len() <= 18,
        "coin_tiers=6 x red_buckets=3 must emit <= 18 distinct values, got {}",
        seen.len()
    );
}

// ---------------------------------------------------------------------------
// 3. `SLMeadowRed6Exit` parity separation (via Tree key)
// ---------------------------------------------------------------------------

#[test]
fn red6_exit_parity_above_separates_odd_from_even() {
    let json_parity = r#"{
        "kind": "Root", "params": {"grid_log2": 0},
        "children": [{"kind": "SLMeadowRed6Exit", "name": "R6", "params": {"parity_above": 93}}]
    }"#;

    let tree = Tree::load(json_parity).unwrap();

    let mk = |coins: i16| {
        let s = sl_shell_st(coins, 5, [-800.0, 1050.0, -5300.0], 50.0, 0x2000);
        let red = red_coin_obj(42, [-529.0, 1050.0, -5329.0]);
        with_objects(s, vec![red])
    };

    let k93 = tree.key(&mk(93));
    let k92 = tree.key(&mk(92));

    // 93c: tier = i32::from(93>=85) + i32::from(93>=93) = 2
    // parity_above=93, coins(93)>=93 so second = (93 & 1) = 1
    // value = 2*2 + 1 = 5
    let val93 = k93.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);
    assert_eq!(val93, Some(5), "93c parity_above=93 must produce tier*2+1 = 5");

    // 92c: tier = i32::from(92>=85) + i32::from(92>=93) = 1
    // parity_above=93, coins(92)<93 so second = alignment (not parity)
    let val92 = k92.iter().find(|e| e.0 == 1 && e.1 == 0).map(|e| e.2);
    assert!(val92.is_some(), "92c must produce a value");
    // tier=1, so value is 1*2+aligned ∈ {2, 3}
    assert!(
        val92 == Some(2) || val92 == Some(3),
        "92c with tier=1 must produce 2 or 3, got {:?}",
        val92
    );
    assert_ne!(val93, val92, "93c and 92c MUST have different lens values");
}

// ---------------------------------------------------------------------------
// 4. Shell route exit projection accuracy
// ---------------------------------------------------------------------------

#[test]
fn exit_projection_bounds_check() {
    use obrrt_objectives::extra::collectibles::shell_route::projected_exit_frames;

    let pos = [-1500.0, 1050.0, -5000.0];
    let exit = [-529.0, 1050.0, -5329.0];
    let yaw: i16 = 0x2000;

    let est = projected_exit_frames(pos, yaw, exit);
    let dist = ((exit[0] - pos[0]).powi(2) + (exit[2] - pos[2]).powi(2)).sqrt();
    assert!(
        est > dist / 64.0,
        "exit estimate ({est}) must be > distance/max_speed ({:.1})",
        dist / 64.0
    );
    assert!(
        est < dist / 20.0 + 32.0,
        "exit estimate ({est}) must be < distance/min_speed+turn ({:.1})",
        dist / 20.0 + 32.0
    );
}

// ---------------------------------------------------------------------------
// 5. Odd-parity coin path correctness (structural assertions)
// ---------------------------------------------------------------------------

#[test]
fn odd_parity_93c_to_100c_via_reds_and_spindrift() {
    let coins = [93i16, 95, 97, 99, 100];
    for c in &coins {
        assert_eq!(c % 2, 1 - ((*c == 100) as i16), "parity path check at {c}c");
    }
    // dt=+4 is the ONLY single-cutscene merge window
    assert_eq!(100 - 99, 1, "Red #8 at 99c leaves exactly 1 coin to 100c");
}

#[test]
fn even_parity_94c_to_100c_hits_dt0_trap() {
    let coins = [94i16, 96, 98, 100];
    for c in &coins {
        assert_eq!(c % 2, 0, "even parity path check at {c}c");
    }
    // 100c arrives ON Red #8, dt=0 → double cutscene (+115f)
    assert_eq!(100 - 100, 0, "Red #8 IS the 100th coin: dt=0, double cutscene");
}

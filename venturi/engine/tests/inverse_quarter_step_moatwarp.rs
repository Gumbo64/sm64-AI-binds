//! Retail JP WASM, fresh boot for each case. Only controller inputs advance
//! the game. The two fixtures stop at the bank before the BLJ setup.
use obrrt_core::{
    Eta, GamePad, Mem,
    buttons::{A_BUTTON, Z_TRIG},
    geo, read_state,
    target::BoundKind,
};
use obrrt_objectives::inverse::{bind_for_search, speedbuild::moat_release};
use venturi::objective::Tree;
const ATLAS: &str = include_str!("../atlases/star16_moatwarp_jp_v2.json");

#[test]
fn clean_atlas() {
    let r = venturi::validate::validate_atlas_str("star16_moatwarp_jp_v2.json", ATLAS);
    assert_eq!((r.errors, r.warnings), (0, 0), "{:?}", r.findings);
    let json: serde_json::Value = serde_json::from_str(ATLAS).unwrap();
    let grounds = json["atlas"]["children"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "CastleGrounds_0Star_MoatWarp")
        .unwrap();
    for name in ["MoatBankBLJ", "MoatClimbBLJ", "MoatWallStall"] {
        let p = &grounds["children"]
            .as_array()
            .unwrap()
            .iter()
            .find(|c| c["name"] == name)
            .unwrap()["params"];
        assert_eq!(p["grid_log2"], 0);
        assert_eq!(p["yaw_sectors"], 0);
        assert_eq!(p["actions"], serde_json::json!([]));
        assert_eq!(p["payoff_speed"], 0);
        assert!(2 * p["max_speed_bucket"].as_u64().unwrap() + 1 <= 12);
    }
}

#[test]
fn live_jp_bank_to_vcutm() -> anyhow::Result<()> {
    let root = std::env::var("VENTURI_INVERSE_ASSETS")
        .unwrap_or_else(|_| "/workspaces/sm64-combined".into());
    let root = format!("{root}/sm64-AI-binds");
    let g = obrrt_core::version::generator(&format!("{root}/baserom.jp.z64"))?;
    let jp = venturi::util::load_m64(&format!(
        "{root}/venturi/runs/ds_swarm/master_live_120star_jp.m64"
    ))?;
    let us = venturi::util::load_m64(&format!("{root}/venturi/ref/tas/full-120star-2026-U.m64"))?;
    let tree = Tree::load(ATLAS)?;
    let mut runs = Vec::new();
    for perturbed in [false, true] {
        let mut game = g.create_game()?;
        // JP control begins 67 inputs earlier. Only the approach comes from
        // the US movie. Change the setup tap before binding the live policy.
        for &pad in jp[..1579].iter().chain(&us[1646..1756]) {
            game.step_game(pad)?;
        }
        game.step_game(if perturbed {
            GamePad::new(0, 0, 11)
        } else {
            us[1756]
        })?;
        let s = read_state(&game, 1690, true);
        assert_eq!(s.zone(), (16, 1));
        assert_eq!(s.progress(), (0, 0));
        assert!(s.hdist([3442., -166., 787.]) < 2.);
        let key = tree.key(&s);
        let b = tree
            .active_bindings(&s, tree.group(&s) as usize, None, &key)
            .find(|b| matches!(b.kind, BoundKind::SpeedBuild))
            .unwrap();
        let obj = game
            .with_memory(|m| bind_for_search(&s, m, b, None, false))
            .unwrap();
        assert!(obj.base_criteria(&s));
        let (limit, policy) = obj
            .gen0_policies_with_buttons(&s, Default::default())
            .remove(0);
        let floors = geo::static_floors(s.zone()).unwrap();
        let walls = geo::static_walls(s.zone()).unwrap();
        let target = b.target.explicit().unwrap();
        let mut states = vec![s];
        let mut played = Vec::new();
        let mut mem = Mem::default();
        let mut pumps = vec![];
        let mut release = None;
        let mut landed = false;
        for _ in 0..limit {
            let s = states.last().unwrap();
            let pad = policy.pad(&states, &played);
            let at_stall = s.hdist([932., 717., -71.]) < 60. && s.pos[1] > 700.;
            if at_stall && s.play_mode == 0 && s.action == 0x479 {
                let plan =
                    moat_release(s, &target, &floors, &walls).expect("reachable release rung");
                if pad.button & A_BUTTON != 0 {
                    assert_ne!(pad.button & Z_TRIG, 0);
                    pumps.push(plan.pumps);
                } else if s.action_timer == 5 {
                    assert_eq!(plan.pumps, 0);
                    assert_eq!((pad.stick_x, pad.stick_y), plan.stick);
                    assert_eq!(plan.hit.hit_k, 4);
                    release = Some(plan);
                }
            }
            game.step_game(pad)?;
            played.push(pad);
            let next = read_state(&game, s.frame + 1, true);
            if at_stall && s.action == 0x04000440 {
                let plan = release.expect("the live solver must command the walking turn");
                assert_eq!(s.yaw, plan.facing);
                assert_eq!(pad.button, A_BUTTON);
                assert!(target.contains(next.pos));
                assert!((next.forward_vel + plan.hit.speed).abs() < 0.002);
                assert!(obrrt_core::dist(plan.hit.landing, next.pos) < 0.005);
                eprintln!(
                    "perturbed={perturbed} release f{} fv={} yaw={} q{} f{} fv={} pos={:?}",
                    s.frame,
                    s.forward_vel,
                    s.yaw,
                    plan.hit.hit_k,
                    next.frame,
                    next.forward_vel,
                    next.pos
                );
                landed = true;
            }
            let eta = obj.eta(&next, &states[0], &mut mem);
            assert_ne!(eta, Eta::Lost, "lost at f{}", next.frame);
            states.push(next);
            if eta == Eta::Done {
                break;
            }
        }
        let end = states.last().unwrap();
        assert_eq!(pumps, [4, 3, 2, 1]);
        assert!(landed);
        assert_eq!(end.zone(), (18, 1));
        assert_eq!(end.frame, 1785);
        eprintln!("first L18A1 f{}", end.frame);
        runs.push((
            states[0].pos,
            states[0].yaw,
            played,
            release.unwrap().facing,
        ));
    }
    let [a, b] = runs.as_slice() else {
        unreachable!()
    };
    assert_ne!(a.0, b.0);
    assert_ne!(a.1, b.1);
    assert_ne!(a.2, b.2);
    assert_ne!(a.3, b.3);
    Ok(())
}

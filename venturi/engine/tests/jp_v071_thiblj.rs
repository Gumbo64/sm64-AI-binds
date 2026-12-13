//! JP V071 regression probes. The neutral approach and guided continuation
//! are independent rollouts. Neither uses writes to game memory.
use obrrt_core::{Eta, GamePad, Mem, St, layout, read_state};
use obrrt_objectives::extra::{npcs, tech::thiblj::ThiBlj};
use obrrt_objectives::inverse::exact_stick_for_yaw;

const RACE: usize = 96959;
const REMATCH_CLOCK: u32 = 96943;

fn approach_flag(s: &St, flag: [f32; 3]) -> GamePad {
    // Test driver for the negative-speed exit. Stay on the ramp until
    // its crest. In the air aim along travel, on foot face backwards.
    let g = if s.pos[0] < 5150. {
        [5300., -1610., -5550.]
    } else {
        flag
    };
    let mut yaw = ((s.pos[0] - g[0]).atan2(s.pos[2] - g[2]) * 32768. / std::f32::consts::PI) as i16;
    if s.action_has(layout::ACT_FLAG_AIR) {
        yaw = yaw.wrapping_add(i16::MIN);
    }
    let (x, y, _) = exact_stick_for_yaw(yaw, s.cam_yaw, 31.5);
    GamePad::new(0, x, y)
}

#[test]
fn jp_v071_approach_and_guided_handoff() -> anyhow::Result<()> {
    let d = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes";
    let race = venturi::util::load_m64(&format!(
        "{d}/neon_jp_v137_thi_race_start_m16f_85star_96959_cf4_PREFIX.m64"
    ))?;
    let bridge = venturi::util::load_m64(&format!(
        "{d}/neon_jp_v137_thi_post_bridge_c85_m71f_85star_97231_cf4_PREFIX.m64"
    ))?;
    assert_eq!(race.len(), RACE);
    assert!(bridge.starts_with(&race));
    let generator = obrrt_core::version::generator("/workspaces/sm64-combined/baserom.jp.z64")?;
    let mut game = generator.create_game()?;
    let cf = layout::addrs().sSelectionFlags as usize;
    for (i, &p) in race.iter().enumerate() {
        game.step_game(p)?;
        if i >= 200 {
            assert_eq!(game.with_memory(|m| m[cf]) & 4, 4, "camera at {}", i + 1);
        }
    }
    let start = read_state(&game, RACE as u32, true);
    assert_eq!(
        (start.zone(), start.stars, start.coins, start.action),
        ((13, 1), 85, 66, layout::ACT_IDLE)
    );
    let mut goals = vec![];
    npcs::generate_level(&start, &mut goals);
    let goal = goals
        .iter()
        .find(|o| o.kind() == "KoopaRace::ReachFlag")
        .unwrap();
    assert!(goal.base_criteria(&start));

    // Replay to each checkpoint with real inputs. Snapshot restoration
    // separates probes and never supplies a result to another probe.
    for f in RACE..=97157 {
        if [RACE, 97151, 97153, 97155, 97157].contains(&f) {
            let saved = game.save_state();
            let s = read_state(&game, f as u32, true);
            let mut objs = vec![];
            ThiBlj::generate(&s, &mut objs);
            let o = objs
                .iter()
                .find(|o| o.key() == "Tech::ThiBlj thi-overhang")
                .unwrap();
            assert!(o.base_criteria(&s));
            let (limit, policy) = o.gen0_policies(&s).pop().unwrap();
            let mut traj = vec![s.clone()];
            let mut played = vec![];
            let mut mem = Mem::default();
            let mut eta = o.eta(&s, &s, &mut mem);
            for i in 1..=limit {
                let p = policy.pad(&traj, &played);
                game.step_game(p)?;
                let t = read_state(&game, (f + i) as u32, true);
                assert_eq!(t.cam_selection & 4, 4);
                eta = o.eta(&t, &s, &mut mem);
                traj.push(t);
                played.push(p);
                if !matches!(eta, Eta::Frames(_)) {
                    break;
                }
            }
            let peak = traj.iter().map(|t| t.forward_vel).fold(0., f32::min);
            let end = f + played.len();
            eprintln!(
                "neutral from {f} through {end} {eta:?} peak={peak} coins={}",
                traj.last().unwrap().coins
            );
            if f == RACE {
                assert!(traj.iter().take(91).any(|t| t.coins >= 76));
                assert!(
                    traj.iter()
                        .any(|t| t.action == 0x0300_0888 && t.pos[1] == -503.5 && t.vel[1] <= 0.)
                );
            } else {
                assert!(matches!(eta, Eta::Done) && peak < -350.);
                assert_eq!(end, 97159);
            }
            if f == 97151 {
                // Only the last four hops are generated in this probe.
                // Apply the unmodified bridge continuation, then steer to
                // ReachFlag's endpoint and check the actual outcome latch.
                let mut race_mem = Mem::default();
                let mut hit = None;
                let mut won = None;
                for j in end..97350 {
                    let t = read_state(&game, j as u32, true);
                    assert_eq!(t.cam_selection & 4, 4);
                    assert_eq!(t.stars, 85);
                    if j == bridge.len() {
                        eprintln!("bridge {j} {:?} coins={}", t.pos, t.coins);
                        assert!(t.coins >= 80 && t.pos[0] > 900.);
                    }
                    let flag = t
                        .objects()
                        .iter()
                        .find(|o| o.bhv_name() == "bhvKoopaRaceEndpoint")
                        .unwrap();
                    let eta = goal.eta(&t, &start, &mut race_mem);
                    if t.dist(flag.pos) < 400. && hit.is_none() {
                        hit = Some(t.frame);
                        eprintln!(
                            "flag {} t={} coins={} distance={} {eta:?}",
                            t.frame,
                            t.frame - REMATCH_CLOCK,
                            t.coins,
                            t.dist(flag.pos)
                        );
                        assert!(t.coins >= 80 && matches!(eta, Eta::Done));
                    }
                    if flag.value == obrrt_core::KOOPA_RACE_WON {
                        won = Some(j);
                        break;
                    }
                    let p = bridge
                        .get(j)
                        .copied()
                        .unwrap_or_else(|| approach_flag(&t, goal.steer_target(&t).unwrap()));
                    game.step_game(p)?;
                }
                eprintln!("Koopa win latched at {won:?}");
                assert!(hit.is_some_and(|f| f <= 97295) && won.is_some());
            }
            game.load_state(&saved)?;
        }
        game.step_game(bridge[f])?;
        assert_eq!(game.with_memory(|m| m[cf]) & 4, 4);
    }
    Ok(())
}

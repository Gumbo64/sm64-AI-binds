//! US SL live controls. The timer intervention exists only in a disposable copy.
use obrrt_core::{GamePad, St, layout::*, read_state};
use sm64_binds::{SM64Game, SaveState};
use std::path::Path;

const ROOT: &str = "/workspaces/sm64-combined/sm64-AI-binds";
const K: &str = "seed_k42_30bags_101628.m64";
const WR: &str = "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64";
const HOP: &str = "astra_k42_pre1714_red6_101834_95c_cf4.m64";

fn timers(s: &St) -> Vec<i32> {
    let mut v: Vec<_> = s
        .objects()
        .iter()
        .filter(|o| o.bhv_name() == "bhvMoneybag" && (1..4).contains(&o.action))
        .map(|o| o.timer)
        .collect();
    v.sort();
    v
}

// GraphNodeObject.pos, used by is_point_within_radius_of_mario.
// Shell riding raises gfx Y, so MarioState.pos alone gives false wakes.
fn approach(game: &SM64Game, s: &St, left: u32) -> usize {
    let (gfx, jump) = game.with_memory(|m| {
        let word = |a: usize| u32::from_le_bytes(m[a..a + 4].try_into().unwrap());
        let obj = word(addrs().gMarioStates as usize + MARIO_marioObj) as usize;
        let gfx = [0x20, 0x24, 0x28].map(|a| f32::from_bits(word(obj + a)));
        let jump = s
            .objects()
            .iter()
            .find(|o| o.bhv_name() == "bhvMoneybag" && o.action >= 2)
            .map(|o| word(addrs().gObjectPool as usize + o.slot as usize * OBJECT_SIZE + 0xf4));
        (gfx, jump)
    });
    let mut d: Vec<_> = s
        .objects()
        .iter()
        .filter(|o| o.bhv_name() == "bhvMoneybagHidden")
        .map(|o| {
            o.pos
                .iter()
                .zip(gfx)
                .map(|(a, b)| (a - b).powi(2))
                .sum::<f32>()
                .sqrt()
        })
        .collect();
    d.sort_by(f32::total_cmp);
    let born = s
        .objects()
        .iter()
        .filter(|o| o.bhv_name() == "bhvMoneybag" && o.action == 0 && o.timer == 0)
        .count();
    if (22..=25).contains(&left) {
        eprintln!("f{} gfx {gfx:?} born {born} distances {d:.2?}", s.frame);
    } else if (35..=42).contains(&left) {
        eprintln!(
            "left {left} f{} jump {jump:?} nearest {:?} rng {}",
            s.frame,
            d.first(),
            s.rng_seed
        );
    }
    born
}

fn check(s: &St) {
    assert_eq!(s.cam_selection & 4, 4);
    assert_eq!((s.level, s.area, s.stars), (10, 1, 89));
    assert!(s.action_has(ACT_FLAG_RIDING_SHELL));
}

fn red(s: &St) -> bool {
    s.objects()
        .iter()
        .any(|o| o.bhv_name() == "bhvRedCoin" && o.pos == [-529., 1050., -5329.])
}

fn route(
    game: &mut SM64Game,
    probe: &mut SM64Game,
    f: u32,
    guide: Option<&[GamePad]>,
) -> anyhow::Result<(Vec<GamePad>, Option<u32>)> {
    let mut pads = vec![];
    let mut s = read_state(game, f, true);
    let mut bursts = vec![];
    let mut first_93 = None;
    while pads.len() < 350 {
        let plan = if let Some(p) = guide {
            p[s.frame as usize..].to_vec()
        } else {
            let mut out = vec![];
            obrrt_objectives::extra::collectibles::generate_level(&s, &mut out);
            let obj = out
                .into_iter()
                .find(|o| o.kind() == "Coins::ShellMeadowSweep" && o.base_criteria(&s))
                .unwrap();
            obrrt_search::ga::materialize_gen0_policies(obj.as_ref(), &s, game, probe)?.remove(0)
        };
        assert!(!plan.is_empty());
        for pad in plan {
            check(&s);
            assert!(red(&s));
            game.step_game(pad)?;
            pads.push(pad);
            let next = read_state(game, s.frame + 1, true);
            check(&next);
            let fresh = next
                .objects()
                .iter()
                .filter(|o| o.bhv_name() == "bhvMovingYellowCoin" && o.timer == 1)
                .count();
            if next.coins >= 93 && first_93.is_none() {
                first_93 = Some(next.frame);
                eprintln!("first 93 f{} pos {:?}", next.frame, next.pos);
            }
            if fresh > 0 && bursts.len() < 5 {
                bursts.push(next.frame);
            }
            if [50, 80, 110, 130, 184, 245, 350].contains(&pads.len()) {
                let live = next
                    .objects()
                    .iter()
                    .filter(|o| o.bhv_name() == "bhvMovingYellowCoin" && o.intangible_timer == 0)
                    .count();
                eprintln!(
                    "+{} c{} live{} first birth frames {:?}",
                    pads.len(),
                    next.coins,
                    live,
                    bursts
                );
            }
            if pads.len() == 350 && next.red_coins == 5 {
                return Ok((pads, None));
            }
            if next.red_coins == 6 {
                assert!(
                    next.objects()
                        .iter()
                        .any(|o| o.bhv_name() == "bhvOrangeNumber" && o.beh_params == 0x60000)
                );
                assert!(!red(&next));
                assert_eq!((s.coins, next.coins), (93, 95));
                eprintln!("red6 {}", next.frame);
                return Ok((pads, Some(next.frame)));
            }
            s = next;
        }
    }
    anyhow::bail!("no red")
}

#[test]
fn landing_controls() -> anyhow::Result<()> {
    let root = Path::new(ROOT);
    let rom = root.join("baserom.us.z64");
    let notes = root.join("venturi/runs/ds_swarm/shared_notes");
    if !rom.is_file() || [K, WR, HOP].iter().any(|n| !notes.join(n).is_file()) {
        eprintln!("skipping private US fixtures");
        return Ok(());
    }
    let generator = obrrt_core::version::generator(rom.to_str().unwrap())?;
    let mut probe = generator.create_game()?;
    let load = |n: &str| venturi::util::load_m64(notes.join(n).to_str().unwrap());
    for (name, f) in [(WR, 101650u32), (K, 101628)] {
        let mut game = generator.create_game()?;
        let pads = load(name)?;
        let mut births = vec![];
        for (i, &p) in pads[..f as usize].iter().enumerate() {
            game.step_game(p)?;
            if i + 1 >= f as usize - 638 {
                let s = read_state(&game, i as u32 + 1, true);

                assert_eq!((s.level, s.area), (10, 1));
                assert_eq!(s.cam_selection & 4, 4);
                if s.frame == f - 638 {
                    eprintln!("entry {} rng {}", s.frame, s.rng_seed);
                }
                if f - s.frame <= 68 {
                    let n = approach(&game, &s, f - s.frame);
                    if (22..=24).contains(&(f - s.frame)) {
                        births.push(n);
                    }
                }
            }
        }
        let land = read_state(&game, f, true);
        assert_eq!(
            births,
            if name == WR {
                vec![2, 2, 24]
            } else {
                vec![0, 0, 28]
            }
        );
        let mut expected = vec![0; 28];
        expected.push(34);
        if name == WR {
            expected[24..28].copy_from_slice(&[1, 1, 2, 2]);
            assert_eq!(timers(&land), expected);
            assert_eq!(
                land.objects()
                    .iter()
                    .filter(|o| o.bhv_name() == "bhvMoneybag"
                        && o.action == 2
                        && o.intangible_timer < 0)
                    .count(),
                24
            );
            let mut wr = generator.create_game()?;
            wr.copy_from(&game)?;
            assert_eq!(
                route(&mut game, &mut probe, f, Some(&pads))?.1,
                Some(101813)
            );
            eprintln!("WR gen0");
            route(&mut wr, &mut probe, f, None)?;
            continue;
        }
        assert_eq!(timers(&land), expected);
        // Fixed controller-only controls spanning the 400-unit boundary.
        for (x, y, early) in [(0, 0, 27), (-30, 28, 6)] {
            let mut alt = generator.create_game()?;
            for (i, &p) in pads.iter().enumerate() {
                let mut p = p;
                if i == 101604 {
                    p.stick_x = x;
                    p.stick_y = y;
                }
                alt.step_game(p)?;
                if i >= 100989 {
                    let s = read_state(&alt, i as u32 + 1, true);
                    assert_eq!(s.cam_selection & 4, 4);
                    if (101603..=101605).contains(&i) {
                        let n = approach(&alt, &s, f - s.frame);
                        assert_eq!(n, [0, early, 28 - early][i - 101603]);
                    }
                }
            }
            let mut stagger = expected.clone();
            stagger[28 - early..28].fill(1);
            assert_eq!(timers(&read_state(&alt, f, true)), stagger);
            eprintln!("staggered {early} early");
            route(&mut alt, &mut probe, f, None)?;
        }
        eprintln!("control");
        let mut copy = generator.create_game()?;
        copy.copy_from(&game)?;
        let control = route(&mut copy, &mut probe, f, None)?;
        assert_eq!(control.1, Some(101882));
        // SM64SAVE v1 excludes the read-only range from the 44-byte-header payload.
        assert_eq!(
            land.objects()
                .iter()
                .filter(|o| o.bhv_name() == "bhvMoneybag"
                    && o.action == 2
                    && o.intangible_timer < 0)
                .count(),
            28
        );
        let mut bytes = game.save_state().into_bytes();
        for (o, t) in land
            .objects()
            .iter()
            .filter(|o| o.bhv_name() == "bhvMoneybag" && o.timer == 0 && (1..4).contains(&o.action))
            .zip([1i32, 1, 2, 2])
        {
            let a = 44 + addrs().gObjectPool as usize + o.slot as usize * OBJECT_SIZE + OBJ_oTimer
                - game.read_only_memory().len();
            assert_eq!(bytes[a..a + 4], [0; 4]);
            bytes[a..a + 4].copy_from_slice(&t.to_le_bytes());
        }
        copy.load_state(&SaveState::from_bytes(bytes)?)?;
        expected[24..28].copy_from_slice(&[1, 1, 2, 2]);
        assert_eq!(timers(&read_state(&copy, f, true)), expected);
        let changed = route(&mut copy, &mut probe, f, None)?;
        assert_eq!(changed, control);
        // The diagnostic game is never used for the controller-only replay.
        let mut hop = load(HOP)?;
        assert_eq!(hop[..pads.len()], pads);
        hop[101832..101834].fill(GamePad::new(0, 85, 84));
        assert_eq!(route(&mut game, &mut probe, f, Some(&hop))?.1, Some(101834));
    }
    Ok(())
}

"""Unit tests for tools/superset_audit.py (pure, fast, no full WASM replay needed)."""
from dataclasses import replace
import unittest

import superset_audit as sa
from venturi_cli import jc


def mk_frame(
    frame: int,
    *,
    course: int = 1,
    level: int = 9,
    area: int = 1,
    act_num: int = 1,
    action: int = 0x04000440,  # ACT_WALKING (controllable)
    fvel: float = 32.0,
    vy: float = 0.0,
    coins: int = 0,
    red_coins: int = 0,
    stars: int = 0,
    dialog: int = -1,
    dialog_state: int = 0,
    menu_mode: int = -1,
    play_mode: int = 0,
    transition: int = 0,
    act_select: bool = False,
    time_stop: int = 0,
    new_stars=(),
) -> sa.FrameSample:
    return sa.FrameSample(
        frame=frame,
        course=course,
        level=level,
        area=area,
        act_num=act_num,
        action=action,
        fvel=fvel,
        vy=vy,
        coins=coins,
        red_coins=red_coins,
        stars=stars,
        dialog=dialog,
        dialog_state=dialog_state,
        menu_mode=menu_mode,
        play_mode=play_mode,
        transition=transition,
        act_select=act_select,
        time_stop=time_stop,
        new_stars=tuple(new_stars),
    )


class ClassificationTests(unittest.TestCase):
    def test_controllable_vs_all_uncontrollable_categories(self):
        # Playable walking frame
        self.assertEqual(sa.classify_frame(mk_frame(1)), (True, "controllable"))
        # Save menu
        self.assertEqual(
            sa.classify_frame(mk_frame(2, menu_mode=jc.MENU_MODE_COURSE_COMPLETE)),
            (False, "save_menu"),
        )
        # Act select
        self.assertEqual(sa.classify_frame(mk_frame(3, act_select=True)), (False, "act_select"))
        # Level fade / transition / play_mode / action==0
        self.assertEqual(sa.classify_frame(mk_frame(4, transition=10)), (False, "transition"))
        self.assertEqual(sa.classify_frame(mk_frame(5, play_mode=2)), (False, "transition"))
        self.assertEqual(sa.classify_frame(mk_frame(6, action=0)), (False, "transition"))
        # Star dance
        self.assertEqual(
            sa.classify_frame(mk_frame(7, action=jc.ACT_STAR_DANCE_NO_EXIT)),
            (False, "star_dance"),
        )
        # Dialog action and blocking dialog box
        self.assertEqual(
            sa.classify_frame(mk_frame(8, action=jc.ACT_READING_NPC_DIALOG)),
            (False, "dialog"),
        )
        self.assertEqual(
            sa.classify_frame(mk_frame(9, dialog=13, dialog_state=1)),
            (False, "dialog"),
        )
        # Non-blocking closing dialog (dialog_state == 3 while walking) is controllable
        self.assertEqual(
            sa.classify_frame(mk_frame(10, dialog=13, dialog_state=3)),
            (True, "controllable"),
        )
        # Other cutscene group (e.g. door pull)
        self.assertEqual(sa.classify_frame(mk_frame(11, action=0x00001320)), (False, "cutscene"))
        # TIME_STOP_MARIO_AND_DOORS freezes Mario
        self.assertEqual(
            sa.classify_frame(mk_frame(12, time_stop=jc.TIME_STOP_MARIO_AND_DOORS)),
            (False, "time_stop"),
        )
        # TIME_STOP_ENABLED (0x42 without MARIO_AND_DOORS) while diving is still controllable!
        self.assertEqual(
            sa.classify_frame(mk_frame(13, action=0x0188088A, time_stop=0x42)),
            (True, "controllable"),
        )


class SegmentationAndAlignmentTests(unittest.TestCase):
    def _build_synthetic_run(
        self,
        *,
        rom: str,
        order: str,
        bob_s1_ctrl: int,
        bob_s1_unc: int,
        c100_ctrl: int,
        c100_dance: int,
        s2_ctrl: int,
        toad_ctrl: int,
    ) -> sa.RunAudit:
        """Build a synthetic multi-visit run with reversed order, 100c+S2 pairing, and a hub star."""
        frames = []
        f = 1

        # Boot (5 unc frames in hub)
        for _ in range(5):
            frames.append(mk_frame(f, course=0, level=6, action=0, play_mode=1))
            f += 1
        # Hub walking (3 ctrl frames)
        for _ in range(3):
            frames.append(mk_frame(f, course=0, level=6))
            f += 1

        def add_bob_s1():
            nonlocal f
            # 2 intro unc
            for _ in range(2):
                frames.append(mk_frame(f, course=1, level=9, transition=1))
                f += 1
            # bob_s1_ctrl playable frames with a wall kick, dive, and peak speed
            for i in range(bob_s1_ctrl):
                act = 0x03000886 if i == 1 else (0x0188088A if i in (2, 3) else 0x04000440)
                fv = 55.0 if i == 2 else 32.0
                vy = 62.0 if i == 1 else 0.0
                rc = 1 if i >= 2 else 0
                frames.append(mk_frame(f, course=1, level=9, action=act, fvel=fv, vy=vy, red_coins=rc))
                f += 1
            # Grab star + bob_s1_unc dance frames
            for i in range(bob_s1_unc):
                ns = (("BOB", 0),) if i == 0 else ()
                frames.append(
                    mk_frame(f, course=1, level=9, action=jc.ACT_STAR_DANCE_EXIT, stars=1, new_stars=ns)
                )
                f += 1

        def add_paired_100c_and_s2():
            nonlocal f
            # 2 intro unc
            for _ in range(2):
                frames.append(mk_frame(f, course=1, level=9, act_select=True))
                f += 1
            # c100_ctrl playable frames ramping coins 20..100 + cannon
            for i in range(c100_ctrl):
                coins = min(100, int((i + 1) * 100 / max(1, c100_ctrl)))
                act = 0x00880898 if i == 1 else 0x04000440
                frames.append(mk_frame(f, course=1, level=9, action=act, coins=coins))
                f += 1
            # 100c star grab + c100_dance unc frames (with DIALOG_013)
            for i in range(c100_dance):
                ns = (("BOB", 6),) if i == 0 else ()
                dlg = 13 if i >= 2 else -1
                frames.append(
                    mk_frame(
                        f,
                        course=1,
                        level=9,
                        action=jc.ACT_STAR_DANCE_NO_EXIT,
                        coins=100,
                        dialog=dlg,
                        dialog_state=1 if dlg == 13 else 0,
                        new_stars=ns,
                    )
                )
                f += 1
            # s2_ctrl playable frames (area change in middle)
            for i in range(s2_ctrl):
                area = 2 if i >= s2_ctrl // 2 else 1
                frames.append(mk_frame(f, course=1, level=9, area=area, coins=100))
                f += 1
            # S2 grab + 4 unc exit frames
            for i in range(4):
                ns = (("BOB", 1),) if i == 0 else ()
                frames.append(
                    mk_frame(f, course=1, level=9, area=2, action=jc.ACT_STAR_DANCE_EXIT, new_stars=ns)
                )
                f += 1

        def add_hub_with_toad():
            nonlocal f
            # 2 save-menu unc frames (should go to hub_overhead, NOT Toad1!)
            for _ in range(2):
                frames.append(mk_frame(f, course=0, level=6, menu_mode=jc.MENU_MODE_COURSE_COMPLETE))
                f += 1
            # toad_ctrl walking frames to Toad
            for _ in range(toad_ctrl):
                frames.append(mk_frame(f, course=0, level=6))
                f += 1
            # Toad1 grab + 3 unc dance frames
            for i in range(3):
                ns = (("CASTLE", 0),) if i == 0 else ()
                frames.append(
                    mk_frame(f, course=0, level=6, action=jc.ACT_STAR_DANCE_NO_EXIT, new_stars=ns)
                )
                f += 1
            # 2 post-Toad hub ctrl frames
            for _ in range(2):
                frames.append(mk_frame(f, course=0, level=6))
                f += 1

        if order == "us":
            add_bob_s1()
            add_hub_with_toad()
            add_paired_100c_and_s2()
        else:
            # Reversed visit order on JP!
            add_paired_100c_and_s2()
            add_hub_with_toad()
            add_bob_s1()

        # Non-star Bowser visit (4 ctrl + 2 unc)
        for i in range(6):
            act = 0x04000440 if i < 4 else jc.ACT_JUMBO_STAR_CUTSCENE
            frames.append(mk_frame(f, course=16, level=30, action=act))
            f += 1

        return sa.segment_frame_stream(frames, rom=rom, path=f"{rom}.m64")

    def test_alignment_fair_par_hidden_fat_and_full_frame_accounting(self):
        # US: BOB:S1 has 10 ctrl + 30 unc = 40f.
        # JP: BOB:S1 has 15 ctrl (+5f gameplay fat!) + 15 unc (-15f cutscene win!) = 30f (-10f total!).
        # -> BOB:S1 MUST be flagged as HIDDEN FAT (+5f delta_gameplay despite -10f delta_total)!
        us = self._build_synthetic_run(
            rom="us", order="us", bob_s1_ctrl=10, bob_s1_unc=30, c100_ctrl=12, c100_dance=5, s2_ctrl=8, toad_ctrl=4
        )
        jp = self._build_synthetic_run(
            rom="jp", order="jp", bob_s1_ctrl=15, bob_s1_unc=15, c100_ctrl=10, c100_dance=16, s2_ctrl=11, toad_ctrl=4
        )

        # Full frame accounting must be exact (zero lost frames!)
        for audit in (us, jp):
            star_sum = sum(s.total_frames for s in audit.stars.values())
            non_star_sum = sum(int(v["total_frames"]) for v in audit.non_star_visits)
            self.assertEqual(star_sum + non_star_sum + audit.hub_overhead_frames, audit.total_frames)
            self.assertEqual(len(audit.stars), 4)
            # Save menu before Toad1 must stay in hub_overhead, NOT Toad1
            self.assertEqual(audit.stars[("CASTLE", 0)].intro_unc_frames, 0)
            self.assertEqual(audit.stars[("CASTLE", 0)].controllable_frames, 4)

        comps = {c.label: c for c in sa.compare_runs(us, jp)}
        self.assertEqual(set(comps.keys()), {"BOB:S1", "BOB:100c", "BOB:S2", "CASTLE:Toad1"})

        # Hidden fat check on BOB:S1
        bob_s1 = comps["BOB:S1"]
        self.assertEqual(bob_s1.delta_total, -10)
        self.assertEqual(bob_s1.delta_gameplay, +5)
        self.assertEqual(bob_s1.delta_cutscene, -15)
        self.assertEqual(bob_s1.fair_par_jp, bob_s1.us.controllable_frames + bob_s1.jp.uncontrollable_frames)
        self.assertEqual(bob_s1.jp.total_frames - bob_s1.fair_par_jp, bob_s1.delta_gameplay)
        self.assertTrue(bob_s1.is_hidden_fat)
        self.assertEqual(bob_s1.jp.action_episodes["WALL_KICK"], 1)
        self.assertEqual(bob_s1.jp.action_episodes["DIVE"], 1)
        self.assertEqual(bob_s1.jp.action_frames["DIVE"], 2)
        self.assertAlmostEqual(bob_s1.jp.peak_abs_fv, 55.0)
        self.assertAlmostEqual(bob_s1.jp.peak_vy, 62.0)

        # 100c check: +11f star_dance cutscene difference, -2f gameplay win -> NOT hidden fat
        bob_100c = comps["BOB:100c"]
        self.assertEqual(bob_100c.delta_gameplay, -2)
        self.assertEqual(bob_100c.delta_cutscene, +11)
        self.assertEqual(bob_100c.delta_total, +9)
        self.assertFalse(bob_100c.is_hidden_fat)
        self.assertIn(100, bob_100c.jp.coin_milestones)
        self.assertEqual(bob_100c.jp.action_episodes["CANNON"], 1)

        # Paired S2 check: area_change milestone captured
        bob_s2 = comps["BOB:S2"]
        self.assertEqual(bob_s2.delta_gameplay, +3)
        self.assertTrue(any(ev[0] == "area_change" for ev in bob_s2.jp.event_milestones))

        # Markdown report and JSON serialization
        md = sa.render_markdown_report(us, jp, list(comps.values()), top_n=10)
        self.assertIn("HIDDEN-STAR", md)
        self.assertIn("BOB:S1", md)
        self.assertIn("JP-Adjusted Fair Par", md)

        payload = sa.serialize_audit_json(us, jp, list(comps.values()))
        self.assertEqual(payload["aligned_stars"], 4)
        self.assertEqual(payload["gross_positive_gameplay_fat"], 8)  # +5 (BOB:S1) + +3 (BOB:S2)

    def test_direct_course_to_course_transition_and_trick_diffs(self):
        # HMC (course 6) -> CotMC (course 20) directly without returning to hub (course 0)
        def make_hmc_cotmc(jp_kb: bool, cotmc_ctrl: int):
            frames = []
            f = 1
            for i in range(6):
                ns = (("HMC", 0),) if i == 4 else ()
                act = jc.ACT_STAR_DANCE_EXIT if i >= 4 else 0x04000440
                frames.append(mk_frame(f, course=6, level=7, action=act, new_stars=ns))
                f += 1
            for i in range(cotmc_ctrl):
                if jp_kb and i == 1:
                    act = 0x00020462  # ACT_BACKWARD_GROUND_KB (DAMAGE_KB)
                elif i == 2:
                    act = 0x00840452  # ACT_BUTT_SLIDE (FLOOR_SLIDE)
                elif i == 3:
                    act = 0x108008A4  # ACT_TWIRLING
                elif i == 4:
                    act = 0x03000888  # ACT_LONG_JUMP
                else:
                    act = 0x04000440
                rc = 1 if i >= 2 else 0
                frames.append(mk_frame(f, course=20, level=28, action=act, red_coins=rc))
                f += 1
            for i in range(3):
                ns = (("COTMC", 0),) if i == 0 else ()
                frames.append(
                    mk_frame(f, course=20, level=28, action=jc.ACT_STAR_DANCE_WATER, red_coins=1, new_stars=ns)
                )
                f += 1
            return sa.segment_frame_stream(frames, rom="jp" if jp_kb else "us", path="test.m64")

        us = make_hmc_cotmc(jp_kb=False, cotmc_ctrl=6)
        jp = make_hmc_cotmc(jp_kb=True, cotmc_ctrl=10)
        comps = {c.label: c for c in sa.compare_runs(us, jp)}
        self.assertEqual(set(comps.keys()), {"HMC:S1", "COTMC:S1"})
        cotmc = comps["COTMC:S1"]
        self.assertEqual(cotmc.delta_gameplay, +4)
        self.assertEqual(cotmc.jp.action_episodes["DAMAGE_KB"], 1)
        self.assertEqual(cotmc.jp.action_episodes["FLOOR_SLIDE"], 1)
        self.assertEqual(cotmc.jp.action_episodes["TWIRLING"], 1)
        self.assertEqual(cotmc.jp.action_episodes["LONG_JUMP"], 1)
        self.assertTrue(any("DAMAGE_KB:0(0f)->1(1f)" in n for n in cotmc.trick_notes))
        rollups = {r["course"]: r for r in sa.course_rollups(list(comps.values()))}
        self.assertEqual(rollups["COTMC"]["positive_gameplay_fat"], 4)


if __name__ == "__main__":
    unittest.main()

import ctypes
import json
import tempfile
from dataclasses import replace
import math
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import live_geom_analyzer as geo
from venturi_cli import Emu, WASM, build_header, jc, load_power_on_movie


CELL = geo.cell_at(0, 0)
OWNER_A = geo.Owner(3, 0x7F9890, "bhvSeesawPlatform", 0x700, 1, 13, 104000, 0, -50.0)
OWNER_B = geo.Owner(19, 0x7F99C0, "bhvTTCPendulum", 0x404, 0, 9, 0, 0)
KEY_A = (3, OWNER_A.behavior, OWNER_A.model, 0)
KEY_B = (19, OWNER_B.behavior, OWNER_B.model, 0)


def wall(x, *, owner=0, address=0x800, direction=1):
    return geo.Triangle(address, "wall", 0, ((x, 0, 0), (x, 100, 0), (x, 0, 100)),
                        (direction, 0, 0), -direction * x, owner, bool(owner))


def floor(y, *, owner=0, address=0x900, surface_type=0, ny=1.0):
    return geo.Triangle(address, "floor", surface_type, ((0, y, 0), (0, y, 400), (400, y, 0)),
                        (0, ny, 0), -ny * y, owner, bool(owner))


def scene(frame=20, *, dynamic=None, static=None, static_floors=(), dynamic_floors=(), pos=(20, 100, 20)):
    dynamic = dynamic or {}
    owners = {tri.owner: OWNER_A if key[0] == 3 else OWNER_B for key, tri in dynamic.items()}
    return geo.Scene(frame, (13, 1), 0, {"mario": pos}, static or {}, dynamic,
                     {CELL: static_floors}, {CELL: dynamic_floors}, owners)


class TriangleTests(unittest.TestCase):
    def test_triangle_distance_checks_edge_face_intersection(self):
        # No vertex is on the other triangle; an edge pierces its interior.
        a = ((0, 0, 0), (0, 100, 0), (0, 0, 100))
        b = ((-50, 20, 20), (50, 20, 20), (50, 60, 20))
        self.assertEqual(geo.triangle_distance(a, b), 0)
        self.assertEqual(geo.triangle_distance(a, wall(57).vertices), 57)

    def test_swept_surface_crosses_static_between_frames(self):
        fixed = wall(0)
        before = scene(20, dynamic={KEY_A: wall(-100, owner=0x1200)}, static={fixed.address: fixed})
        after = scene(21, dynamic={KEY_A: wall(100, owner=0x1200)}, static={fixed.address: fixed})
        rows = geo.analyze([before, after], 21, 150)["seams"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["frame"], row["kind"], row["pair"], row["distance"]), (21, "clip", "dynamic-static", 0))
        self.assertEqual(row["fraction_from_previous_frame"], 0.5)
        obj = row["moving"]["object"]
        self.assertEqual((obj["slot"], obj["face_angle_pitch"], obj["seesaw_pitch_velocity"]), (3, 104000, -50))

    def test_relative_dynamic_motion_and_strict_sixty_unit_limit(self):
        a = wall(0, owner=0x1200)
        b0 = wall(70, owner=0x1400, address=0x1100, direction=-1)
        previous = scene(dynamic={KEY_A: a, KEY_B: b0})
        for gap, expected in ((59, 1), (60, 0), (61, 0)):
            with self.subTest(gap=gap):
                b = wall(gap, owner=0x1400, address=0x1100, direction=-1)
                current = scene(21, dynamic={KEY_A: a, KEY_B: b})
                rows = geo.analyze([previous, current], 21, 150)["seams"]
                self.assertEqual(len(rows), expected)
                if rows:
                    self.assertEqual((rows[0]["kind"], rows[0]["pair"], rows[0]["distance"]),
                                     ("pinch", "dynamic-dynamic", gap))
                    self.assertEqual(rows[0]["moving"]["object"]["slot"], 19)

    def test_same_owner_triangles_never_form_a_seam(self):
        a = wall(0, owner=0x1200)
        b = wall(10, owner=0x1200, address=0x1100)
        self.assertEqual(geo.analyze([scene(dynamic={KEY_A: a, (*KEY_A[:-1], 1): b})], 20, 150)["seams"], [])

    def test_model_replacement_does_not_interpolate_unrelated_triangles(self):
        fixed = wall(0)
        old = scene(dynamic={KEY_A: wall(-100, owner=0x1200)}, static={fixed.address: fixed})
        new_key = (*KEY_A[:2], 0x1050, 0)
        new = scene(21, dynamic={new_key: wall(100, owner=0x1200)}, static={fixed.address: fixed})
        self.assertEqual(geo.analyze([old, new], 21, 150)["seams"], [])


class FloorTests(unittest.TestCase):
    def test_floor_order_buffer_intangible_and_dynamic_height(self):
        lower, higher = floor(40), floor(80)
        pos = (20, 40, 20)
        self.assertIs(scene(static_floors=[lower, higher]).floor(pos)[1], lower)
        transparent = floor(240, surface_type=geo.INTANGIBLE)
        dynamic = floor(70, owner=0x1200)
        s = scene(static_floors=[transparent, lower], dynamic_floors=[dynamic])
        self.assertEqual(s.floor((20, 190, 20)), ("floor", dynamic, 70))
        self.assertEqual(s.floor((20, -40, 20))[0], "null_floor")
        self.assertEqual(s.floor((8192, 40, 20))[0], "out_of_bounds")
        self.assertIs(s.floor((65536 + 20, 65536 + 190, 20))[1], dynamic)

    def test_death_floor_and_dynamic_floor_removal_are_reported(self):
        high = floor(90, owner=0x1200)
        death = floor(0, surface_type=0xA)
        old = scene(20, dynamic={KEY_A: high}, static_floors=[death], dynamic_floors=[high])
        new = scene(21, static_floors=[death])
        findings = geo.analyze([old, new], 21, 20)
        row, = findings["pockets"]
        self.assertEqual((row["kind"], row["frame"], row["floor_height"]), ("death_exit", 21, 0))
        self.assertEqual(row["lost_dynamic_floor"]["object"]["slot"], 3)
        phase, = findings["surface_changes"]
        self.assertEqual((phase["kind"], phase["frame"], phase["surface_frame"]), ("unloaded", 21, 20))

    def test_pockets_probe_around_live_star_and_mario(self):
        s = scene(pos=(8170, 100, 20))
        s.centers["star:6"] = (20, 100, 20)
        findings = geo.analyze([s], 20, 64)
        self.assertIn(("mario", "out_of_bounds"),
                      {(row["anchor"], row["kind"]) for row in findings["pockets"]})
        self.assertIn(("star:6", "null_floor"),
                      {(row["anchor"], row["kind"]) for row in findings["pockets"]})

    def test_dynamic_slope_thresholds_include_equality_and_floor_to_wall(self):
        flat = floor(90, owner=0x1200, surface_type=0x14, ny=geo.BUTT_BOUNCE_NY)
        steep = replace(flat, normal=(0, geo.steep_limit(0x14, 0), 0))
        a = scene(20, dynamic={KEY_A: replace(flat, normal=(0, 0.98, 0))})
        b = scene(21, dynamic={KEY_A: flat})
        c = scene(22, dynamic={KEY_A: steep})
        d = scene(23, dynamic={KEY_A: wall(20, owner=0x1200)})
        events = geo.analyze([a, b, c, d], 21, 100)["slope_windows"]
        self.assertEqual({(r["frame"], r["kind"], r["change"]) for r in events},
                         {(21, "butt_bounce", "entered"), (22, "butt_bounce", "left"),
                          (22, "steep_blj", "entered"), (23, "steep_blj", "left")})

    def test_edge_probes_sample_both_sides_of_live_floor(self):
        triangle = floor(20, owner=0x1200)
        points = set(geo.edge_probes([triangle, triangle], (0, 40, 200), 20))
        self.assertEqual(points, {(-8.0, 40, 200.0), (0.0, 40, 200.0), (8.0, 40, 200.0)})


class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.memory = ctypes.create_string_buffer(0x31000)
        self.emu = SimpleNamespace(b=ctypes.addressof(self.memory), mlen=len(self.memory), A={
            "gDynamicSurfacePartition": 0x1000, "gStaticSurfacePartition": 0x3000,
            "sDynamicSurfacePool": 0x5000, "gSurfaceNodesAllocated": 0x5004,
        })

    def put(self, address, fmt, *data):
        struct.pack_into("<" + fmt, self.memory, address, *data)

    def test_partition_deduplicates_triangles_but_preserves_floor_orders(self):
        a, b = 0x7100, 0x7200
        for address, tri in ((a, floor(0)), (b, floor(40))):
            self.put(address, "hhbbhh9h4fI", tri.surface_type, 0, 0, 0, -5, 100,
                     *(v for p in tri.vertices for v in p), *tri.normal, tri.offset, 0)
        self.put(0x5004, "I", 3)
        self.put(0x1000, "I", 0x6000)
        self.put(0x1018, "I", 0x6010)
        self.put(0x6000, "II", 0x6008, b)
        self.put(0x6008, "II", 0, a)
        self.put(0x6010, "II", 0, a)
        static, _ = geo.read_partition(self.emu, False, [(0, 0), (1, 0)])
        dynamic, floors = geo.read_partition(self.emu, True, [(0, 0), (1, 0)])
        self.assertEqual(static, {})
        self.assertEqual(len(dynamic), 2)
        self.assertEqual([s.address for s in floors[0, 0]], [b, a])
        self.assertIs(floors[0, 0][1], floors[1, 0][0])

    def test_pool_addresses_follow_allocation_order_across_blocks(self):
        self.put(0x5000, "I", 0x5100)
        self.put(0x7000, "II", 0, 0)
        self.put(0x5100, "III", 0x6200, 200, 48)
        self.put(0x6200, "II", 0x7000, 0)
        self.assertEqual(geo.dynamic_pool_order(self.emu), {0x7008: 0, 0x7038: 1, 0x6208: 2})

    def test_rejects_cyclic_list(self):
        self.put(0x5004, "I", 5)
        self.put(0x1000, "I", 0x6000)
        self.put(0x6000, "II", 0x6000, 0x7100)
        with self.assertRaisesRegex(geo.CliError, "invalid gDynamicSurfacePartition"):
            geo.read_partition(self.emu, True, [(0, 0)])

    def test_live_seesaw_reads_full_pitch_and_behavior_specific_velocity(self):
        emu = self.emu
        emu.A.update(gCurrentArea=0x100, gObjectPool=0x9000, sDelayedWarpOp=0x110)
        emu.rom, emu.frame = "jp", 21
        emu.st = SimpleNamespace(pos=(20, 100, 20), level=13, area=1, refresh_base=lambda: None)
        emu.game = SimpleNamespace(memory=SimpleNamespace(data_len=lambda _: emu.mlen), store=None)
        owner = emu.A["gObjectPool"] + 3 * jc.OBJECT_SIZE
        self.put(0x100, "I", 0x5200)
        self.put(0x5000, "I", 0x5100)
        self.put(0x5004, "I", 1)
        self.put(0x5100, "III", 0x7000, 100, 48)
        self.put(0x7000, "II", 0, 0)
        self.put(0x1000 + (8 * 16 + 8) * 24, "I", 0x6000)
        self.put(0x6000, "II", 0, 0x7008)
        tri = floor(90, owner=owner)
        self.put(0x7008, "hhbbhh9h4fI", 0, 0, 1, 0, 85, 95,
                 *(v for p in tri.vertices for v in p), *tri.normal, tri.offset, owner)
        self.put(owner + jc.OBJ_behavior, "I", OWNER_A.behavior)
        self.put(owner + jc.OBJ_collisionData, "I", OWNER_A.model)
        self.put(owner + jc.OBJ_oFaceAnglePitch, "i", -104000)
        self.put(owner + jc.OBJ_oSeesawPlatformPitchVel, "f", 50)
        scene = geo.read_scene(emu, 120)
        self.assertEqual(list(scene.dynamic), [KEY_A])
        self.assertEqual(scene.floor((20, 100, 20))[1].owner, owner)
        data = scene.owners[owner].report()
        self.assertEqual((data["name"], data["face_angle_pitch"], data["seesaw_pitch_velocity"]),
                         ("bhvSeesawPlatform", -104000, 50.0))


class InverseGeometryTests(unittest.TestCase):
    def test_cylinder_uses_radius_height_and_quarter_endpoints(self):
        face = wall(0)
        self.assertTrue(geo.cylinder_wall((50, -160, 10), (50, -160, 10), face.vertices))
        self.assertFalse(geo.cylinder_wall((51, 0, 10), (51, 0, 10), face.vertices))
        self.assertFalse(geo.cylinder_wall((0, -161, 10), (0, -161, 10), face.vertices))
        surface = floor(78)
        s = scene(static={face.address: face}, static_floors=[surface])
        q = geo.quarter_sweep(s, (-100, 0, 10), 0x4000, 800)[0]
        self.assertEqual(q["crossed_walls"], [face.address])
        self.assertEqual(q["contact_walls"], [])
        self.assertTrue(q["step_reachable"])
        self.assertFalse(geo.quarter_sweep(scene(static_floors=[floor(79)]),
                                         (-100, 0, 10), 0x4000, 800)[0]["step_reachable"])

    def test_pu_ray_wrap_and_extreme_speed(self):
        face = wall(0)
        s = scene(static={face.address: face})
        q = geo.quarter_sweep(s, (65436, 5, 10), 0x4000, 400)[0]
        self.assertEqual(q["pu"], (1, 0))
        self.assertEqual(q["contact_walls"], [face.address])
        q = geo.quarter_sweep(s, (0, 5, 10), 0x4000, 65536 * 1000)[0]
        self.assertIsNone(q["crossed_walls"])
        self.assertEqual(q["contact_walls"], [face.address])

    def test_projects_unclamped_pitch_translation_and_unknown_pendulum_phase(self):
        tri = floor(0)
        model = geo.project_platform(tri, OWNER_A, 2)
        self.assertEqual(model["face_angle_pitch"], 103794)
        self.assertAlmostEqual(math.dist(model["vertices"][0], model["vertices"][1]), 400.)
        carpet = replace(OWNER_B, name="bhvPlatformOnTrack", origin=(2., 0., 0.))
        translated = geo.project_platform(tri, carpet, 4, old_owner=replace(carpet, origin=(0., 0., 0.)))
        self.assertEqual(translated["vertices"][0], (8., 0., 0.))
        pendulum = replace(OWNER_B, pendulum=(-1., 100., 13., 13., 1, 2))
        self.assertIsNotNone(geo.project_platform(tri, pendulum, 1)["vertices"])
        self.assertIsNone(geo.project_platform(tri, pendulum, 2)["vertices"])

    def test_slope_braking_accounts_for_material_and_direction(self):
        tri = replace(floor(0, surface_type=0x13), normal=(0.32, 0.94, 0))
        self.assertEqual(geo.slope_motion(tri, (10, 0, 0), 0), "sliding_downhill")
        self.assertEqual(geo.slope_motion(tri, (-10, 0, 0), 0), "braking_uphill")
        self.assertEqual(geo.slope_motion(replace(tri, surface_type=0x15), (10, 0, 0), 0),
                         "braking_possible")

    def test_airborne_inverse_hits_the_next_frame_in_the_us_emulator(self):
        movie = Path(jc.US_M64)
        if not (movie.exists() and Path(geo.ATLAS_AUDIT).is_file() and Path(geo.ROM_FILE["us"]).exists()):
            self.skipTest("requires atlas_audit and the US reference fixture")
        # First castle-grounds long jump in 7310M. The arrival slab excludes
        # the source feet by 27u vertically and is crossed in one input.
        target = {"kind": "Box", "min": [-1264, 317, 4327], "max": [-1252, 319, 4339]}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "result.json"
            geo.main(["solve", str(movie), "--rom", "us", "--from", "1651", "--to", "1651",
                      "--target", json.dumps(target), "--out", str(output)])
            row, = json.loads(output.read_text())["solutions"]
            self.assertFalse(row["already_inside"])
            self.assertTrue(any(c["first_hit_after"] == 1 for c in row["candidates"]))

    def test_solver_cli_replays_source_and_detects_guide_rom(self):
        if not Path(geo.ATLAS_AUDIT).is_file() or not all(Path(p).exists() for p in geo.ROM_FILE.values()):
            self.skipTest("requires built atlas_audit and ROMs")
        with tempfile.TemporaryDirectory() as directory:
            source, guide, output = [Path(directory) / name for name in ("jp.m64", "us.m64", "result.json")]
            for path, rom in [(source, "jp"), (guide, "us")]:
                path.write_bytes(build_header(None, 1, rom) + bytes(4))
            args = ["solve", str(source), "--rom", "jp", "--from", "0", "--to", "0", "--out", str(output)]
            target = {"kind": "Box", "min": [-10000]*3, "max": [10000]*3}
            self.assertEqual(geo.main(args + ["--target", json.dumps(target)]), 0)
            row, = json.loads(output.read_text())["solutions"]
            self.assertTrue(row["resolved"] and row["already_inside"])
            target = {"kind": "GuideTransition", "lookahead_min": 1, "lookahead_max": 1, "pad": 5}
            self.assertEqual(geo.main(args + ["--target", json.dumps(target), "--guide-m64", str(guide)]), 0)
            row, = json.loads(output.read_text())["solutions"]
            self.assertFalse(row["resolved"])

    def test_solver_forwards_inverse_kind_and_reports_rejected_waypoint(self):
        rejection = {"frame": 14, "coins": 99, "action": 0x03000886, "reason": "lost"}
        rows = [{"frame": 13, "candidates": [{"first_hit_after": None,
                                              "first_rejected_waypoint": rejection}]}]
        next_target = {"kind": "Box", "min": [-10, 0, 25], "max": [10, 20, 50]}
        args = SimpleNamespace(m64="stop.m64", first=13, last=13, kind="Inverse::Wallkick",
                               target={"kind": "ActiveStar"}, next_target=next_target)
        response = SimpleNamespace(returncode=0, stdout=json.dumps(rows))
        with patch.object(geo.subprocess, "run", return_value=response) as run:
            result, = geo.solve_window(args, "jp")
        command, = run.call_args.args
        self.assertEqual(command[command.index("--kind") + 1], "Inverse::Wallkick")
        self.assertEqual(json.loads(command[command.index("--next-target") + 1]), next_target)
        self.assertEqual(result["candidates"][0]["first_rejected_waypoint"], rejection)


class BrakingHsgAndStickTests(unittest.TestCase):
    def test_three_way_braking_hsg_classifier_and_hyperspeed_crawling(self):
        # (c) Sub-slip-threshold neutral-stick HSG: VERY_SLIPPERY (0x13) at 7 deg
        # (0.9848077 < ny <= 0.9961947 on non-slide terrain):
        # slope_accel = 5.3 * sin(7 deg) = 0.646 > 0.4 braking friction, and NOT slippery!
        th7 = math.radians(7.0)
        tri_sub_slip = replace(floor(100, surface_type=0x13), normal=(math.sin(th7), math.cos(th7), 0.0))
        res_c = geo.classify_braking_hsg_slope(tri_sub_slip, terrain=0)
        self.assertTrue(res_c["can_hsg_brake"])
        self.assertEqual(res_c["bypasses"], ["sub_slip_neutral"])
        self.assertFalse(res_c["is_slippery"])
        self.assertFalse(res_c["can_hsg_crawl"])  # 0.646 < 1.1 crawl accel

        # (a) C-Up first-person bypass on dry steep VERY_SLIPPERY (15 deg):
        # slope_accel = 5.3 * sin(15 deg) = 1.372 > 0.4 braking AND > 1.1 crawl, slippery -> dry needs C-Up!
        th15 = math.radians(15.0)
        tri_15 = replace(floor(100, surface_type=0x13), normal=(math.sin(th15), math.cos(th15), 0.0))
        res_a = geo.classify_braking_hsg_slope(tri_15, terrain=0, water_level=-11000)
        self.assertTrue(res_a["can_hsg_brake"])
        self.assertEqual(res_a["bypasses"], ["c_up"])
        self.assertFalse(res_a["can_hsg_crawl"])
        self.assertTrue(res_a["crawl_needs_shallow_water"])

        # (b) Shallow-water bypass when water_level = 180 (180 - 140 = 40 <= y=100 <= 180 - 40 = 140):
        # skips INPUT_ABOVE_SLIDE for BOTH act_braking AND ACT_CRAWLING hyperspeed!
        res_b = geo.classify_braking_hsg_slope(tri_15, terrain=0, water_level=180)
        self.assertTrue(res_b["can_hsg_brake"])
        self.assertIn("shallow_water", res_b["bypasses"])
        self.assertIn("c_up", res_b["bypasses"])
        self.assertTrue(res_b["can_hsg_crawl"])
        self.assertEqual(res_b["crawl_bypasses"], ["shallow_water"])

        # SLIPPERY (0x14) at 35 deg: 2.7 * sin(35 deg) = 1.549 > 1.4 braking and > 1.1 crawl.
        th35 = math.radians(35.0)
        tri_slip = replace(floor(100, surface_type=0x14), normal=(math.sin(th35), math.cos(th35), 0.0))
        res_slip = geo.classify_braking_hsg_slope(tri_slip, terrain=0, water_level=180)
        self.assertTrue(res_slip["can_hsg_brake"])
        self.assertTrue(res_slip["can_hsg_crawl"])

        # DEFAULT surface (0x00) at 35 deg: braking_friction=4.0 > max slope_accel=1.7;
        # and ACT_CRAWLING downgrades default floor with ny > 0.5 to NOT_SLIPPERY (slope_accel=0).
        tri_def = replace(floor(100, surface_type=0x00), normal=(math.sin(th35), math.cos(th35), 0.0))
        res_def = geo.classify_braking_hsg_slope(tri_def, terrain=0, water_level=180)
        self.assertFalse(res_def["can_hsg_brake"])
        self.assertFalse(res_def["can_hsg_crawl"])

        # DEFAULT steep surface (ny = 0.4 <= 0.5, ~66.4 deg): crawling does NOT downgrade,
        # 1.7 * sin(66.4 deg) = 1.558 > 1.1 -> hyperspeed crawl in shallow water!
        ny_steep = 0.4
        tri_def_steep = replace(floor(100, surface_type=0x00), normal=(math.sqrt(1 - ny_steep ** 2), ny_steep, 0.0))
        res_def_steep = geo.classify_braking_hsg_slope(tri_def_steep, terrain=0, water_level=180)
        self.assertFalse(res_def_steep["can_hsg_brake"])
        self.assertTrue(res_def_steep["can_hsg_crawl"])
        self.assertEqual(res_def_steep["crawl_bypasses"], ["shallow_water"])

        # Verify analyze() emits hsg_slopes category.
        s = scene(20, static={tri_sub_slip.address: tri_sub_slip})
        findings = geo.analyze([s], 20, 500)
        self.assertEqual(len(findings["hsg_slopes"]), 1)
        self.assertEqual(findings["hsg_slopes"][0]["classification"]["bypasses"], ["sub_slip_neutral"])

    def test_discrete_n64_stick_sub_angles_camera_shift_and_pause_buffer(self):
        # Deadzone check
        self.assertIsNone(geo.n64_stick_intended_yaw(7, -7, 0))
        # Cardinal +Z (raw_x=0, raw_y=-127) -> yaw == cam_yaw
        self.assertEqual(geo.n64_stick_intended_yaw(0, -127, 0x1234), (0x1234, 32.0))

        # 80 AU off cardinal sits inside the ±171 AU N64 deadzone gap at cam_yaw=0.
        sol = geo.solve_discrete_stick_angle(80, 0, min_mag=32.0, max_err=16, mario_yaw=0x2000)
        self.assertTrue(sol["in_gap"])
        self.assertGreaterEqual(abs(sol["direct"]["yaw_error"]), 75)
        self.assertTrue(sol["pre_camera_shifts"])
        best_shift = sol["pre_camera_shifts"][0]
        self.assertIn(best_shift["pre_button_name"], ("C-Left", "C-Right", "R"))
        self.assertLessEqual(abs(best_shift["yaw_error"]), 16)

        # Pause buffer schedule
        sched = geo.pause_buffer_schedule((0x8000, 12, -127), pause_frames=2)
        self.assertEqual([step["role"] for step in sched],
                         ["pause_enter", "pause_hold", "pause_hold", "pause_exit", "unpause_frame1"])
        self.assertEqual(sched[0]["pad"], (0x1000, 0, 0))
        self.assertEqual(sched[-2]["pad"], (0x1000, 12, -127))
        self.assertEqual(sched[-1]["pad"], (0x8000, 12, -127))


class LiveReplayTests(unittest.TestCase):
    def test_jp_and_us_live_surface_partitions(self):
        cases = (
            ("jp", Path(jc.BASE_DIR) / "tools/jp_port/7310M-120star-jp-continuous.m64", 2500),
            ("us", Path(jc.US_M64).with_name("tasvideos-7310M-120star.m64"), 116546),
        )
        if not all(Path(WASM[rom]).exists() and path.exists() for rom, path, _ in cases):
            self.skipTest("JP/US headless WASM and reference movies are optional")
        for rom, path, frame in cases:
            with self.subTest(rom=rom):
                _, pads, _ = load_power_on_movie(path, rom)
                emu = Emu(rom)
                emu.run_to(pads, frame)
                s = geo.read_scene(emu, 1200)
                self.assertTrue(s.static)
                self.assertTrue(s.dynamic)
                self.assertTrue(all(owner.name and owner.slot is not None for owner in s.owners.values()))
                for tri in s.dynamic.values():
                    self.assertAlmostEqual(math.hypot(*tri.normal), 1, places=5)


if __name__ == "__main__":
    unittest.main()

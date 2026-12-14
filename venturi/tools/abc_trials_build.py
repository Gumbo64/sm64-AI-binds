"""Generate and build the experimental ABC Trials simulator in an isolated copy."""

import argparse
import shutil
import struct
import subprocess
from pathlib import Path

from abc_trials_extract import BINDS, TERRAIN, checked_rom, extract

ROOT = Path("/tmp/abc_trials_wasm_build/sm64-port")


def patch(name, before, after):
    path = ROOT / name
    text = path.read_text()
    if before not in text:
        raise ValueError(f"Missing {before} in {name}")
    path.write_text(text.replace(before, after))


def generate(rom, data):
    # Preserve retail linker addresses. New arrays in .data or .rodata shift
    # the state and behavior symbols used by Venturi. Emit level commands as
    # immediates into the level allocator, retaining retail asset references.
    bob = ROOT / "levels/bob"
    words = [w for (w,) in struct.iter_unpack(">h", rom[TERRAIN : data["terrain"]["end"]])]
    commands = []
    # Custom model IDs need real graph nodes for held-object transforms.
    models = {
        243: "mips",
        239: "penguin",
        105: "skeeter",
        65: "boo",
        66: "whomp",
        67: "heave_ho",
        55: "monty_mole",
        84: "spindrift",
        100: "swoop",
        101: "scuttlebug",
        206: "snufit",
        234: "thwomp",
    }
    for model, geo in models.items():
        commands += [f"CMD_BBH(34,8,{model})", f"CMD_PTR({geo}_geo)"]
    for o in data["objects"]:
        pose = o["pos"] + o["rot"]
        commands += [
            f"CMD_BBBB(36,24,{o['acts']},{o['model']})",
            *(f"CMD_HH({a},{b})" for a, b in zip(pose[::2], pose[1::2])),
            hex(o["param"]),
            f"CMD_PTR({o['behavior']})",
        ]
    for p in range(0x1257E20, 0x1257E40, 8):
        commands += ["CMD_BBBB(" + ",".join(map(str, rom[q : q + 4])) + ")" for q in (p, p + 4)]
    commands += [
        "CMD_BBH(46,8,0)",
        "CMD_PTR(mesh)",
        "CMD_BBH(49,4,0)",
        "CMD_BBH(5,8,0)",
        "CMD_PTR(resume)",
    ]
    with (bob / "areas/1/collision.inc.c").open("a") as f:
        f.write("\nvoid abc_mesh(volatile Collision *p) {\n")
        for w in words:
            f.write(f"    *p++ = {w};\n")
        f.write("}\n")
    with (bob / "script.c").open("a") as f:
        for geo in models.values():
            f.write(f"\nextern const GeoLayout {geo}_geo[];\n")
        f.write("\nvoid abc_script(volatile LevelScript *p, Collision *mesh, void *resume) {\n")
        for cmd in commands:
            f.write(f"    *p++ = {cmd};\n")
        f.write("}\n")
    patch(
        "levels/bob/script.c",
        "MARIO_POS(/*area*/ 1, /*yaw*/ 135, /*pos*/ -6558, 0, 6464)",
        "MARIO_POS(1, 180, -7000, 0, 7750)",
    )
    patch(
        "src/engine/level_script.c",
        """    sCurrentCmd = CMD_NEXT;
}

static void level_cmd_end_area""",
        f"""    sCurrentCmd = CMD_NEXT;
    if (gCurrLevelNum == LEVEL_BOB && areaIndex == 1) {{
        extern void abc_mesh(volatile Collision *);
        extern void abc_script(volatile LevelScript *, Collision *, void *);
        Collision *mesh = alloc_only_pool_alloc(sLevelPool, {len(words)} * sizeof(Collision));
        LevelScript *script = alloc_only_pool_alloc(sLevelPool, {len(commands)} * sizeof(LevelScript));
        while (sCurrentCmd->type != 0x20) sCurrentCmd = CMD_NEXT;
        abc_mesh(mesh);
        abc_script(script, mesh, sCurrentCmd);
        sCurrentCmd = (struct LevelCommand *)script;
    }}
}}

static void level_cmd_end_area""",
    )
    patch("levels/entry.c", "SLEEP(/*frames*/ 2)", "SLEEP(20)")
    patch("levels/entry.c", "SET_REG(/*value*/ 0)", "SET_REG(9)")
    patch(
        "levels/entry.c",
        '#include "levels/intro/header.h"',
        '#include "levels/intro/header.h"\n#include "levels/scripts.h"',
    )
    patch(
        "levels/entry.c",
        "EXECUTE(/*seg*/ 0x14, /*script*/ _introSegmentRomStart, /*scriptEnd*/ _introSegmentRomEnd, /*entry*/ level_intro_splash_screen)",
        "EXECUTE(0x15, _scriptsSegmentRomStart, _scriptsSegmentRomEnd, level_main_scripts_entry)",
    )
    patch(
        "src/game/level_update.c",
        "if (save_file_exists(gCurrSaveFileNum - 1)) {",
        "if (gCurrLevelNum == LEVEL_BOB || save_file_exists(gCurrSaveFileNum - 1)) {",
    )
    patch(
        "src/game/level_update.c",
        "gCurrLevelNum = levelNum;\n    gCurrCourseNum",
        "gCurrLevelNum = levelNum;\n    gCurrActNum = 1;\n    gCurrCourseNum",
    )
    patch(
        "levels/menu/script.c",
        "JUMP_IF(/*op*/ OP_EQ, /*arg*/ 0, level_main_menu_entry_2 + 42)",
        "JUMP_IF(OP_GEQ, 0, level_main_menu_entry_2 + 42)",
    )

    patch_camera()
    patch_behaviors(rom)


def patch_camera():
    # Only the Lakitu dispatch table is redirected. C-up and cannon retain
    # their own handlers, as does the independent Mario-camera switch.
    cam = ROOT / "src/game/camera.c"
    text = cam.read_text()
    start = text.index("switch (c->mode)", text.index("mode_mario_camera(c);"))
    end = text.index("// Start any Mario-related cutscenes", start)
    modes = text[start:end]
    for mode in (
        "behind_mario",
        "water_surface",
        "radial",
        "outward_radial",
        "lakitu",
        "boss_fight",
        "parallel_tracking",
        "slide",
        "fixed",
        "spiral_stairs",
    ):
        modes = modes.replace("mode_" + mode + "_camera(c);", "mode_8_directions_camera(c);")
    cam.write_text(text[:start] + modes + text[end:])


def patch_behaviors(rom):
    # 802f8dac uses the held pointer directly and never opens NPC dialog.
    patch(
        "src/game/behaviors/mips.inc.c",
        "void bhv_mips_loop(void) {",
        """void bhv_mips_loop(void) {
    if (gCurrLevelNum == LEVEL_BOB) {
        if (gMarioState->heldObj == o) {
            o->header.gfx.animInfo.animFrame++;
            o->header.gfx.node.flags = 0;
            o->oIntangibleTimer = -1;
            cur_obj_init_animation(4);
        } else {
            o->oIntangibleTimer = 0;
            o->header.gfx.node.flags = 0x21;
            cur_obj_init_animation(0);
        }
        o->oVelY -= 15.0f;
        if (o->oVelY < -75.0f) o->oVelY = -75.0f;
        cur_obj_move_using_vel();
        f32 floor = find_floor_height(o->oPosX, o->oPosY + 100.f, o->oPosZ);
        if (o->oPosY < floor) {
            o->oPosY = floor;
            o->oVelY *= -0.5f;
        }
        return;
    }""",
    )
    patch("src/engine/surface_collision.c", "= CELL_HEIGHT_LIMIT;", "= 32768.0f;")  # 108914/18
    patch("src/game/object_helpers.c", "12000.0f", "48000.0f")  # 80337810..24
    patch("src/game/camera.c", "CELL_HEIGHT_LIMIT", "32768.0f")
    # 802582c8 supplies the negative response without stopping the level.
    dance = "src/game/mario_actions_cutscene.c"
    patch(
        dance,
        "cancel = act_disappeared(m);",
        "m->marioObj->header.gfx.sharedChild = NULL; cancel = FALSE;",
    )

    patch(
        dance,
        """                    enable_time_stop();
                    create_dialog_box_with_response(gLastCompletedStarNum == 7 ? DIALOG_013 : DIALOG_014);""",
        """                    gDialogResponse = 2;""",
    )
    patch(dance, "if (dialogID) {", "if (dialogID && gCurrLevelNum != LEVEL_BOB) {")
    # 802a7120 removes the cap-switch cutscene and its response branch.
    cap = ROOT / "src/game/behaviors/capswitch.inc.c"
    text = cap.read_text()
    start = text.index("sp1C = cur_obj_update_dialog_with_cutscene")
    cap.write_text(text[:start] + "sp1C = 1;" + text[text.index(";", start) + 1 :])
    # 8040e900 tests Mario Y even for queries made by other objects.
    (cutoff,) = struct.unpack(">f", bytes.fromhex("4677dc00"))
    patch(
        "src/engine/surface_collision.c",
        "return waterLevel;",
        f"return gMarioState->pos[1] < {cutoff}f ? -16384.0f : waterLevel;",
    )
    # Segment 19 replaces two same-size US collision meshes.
    for file, symbol, offset in [
        ("actors/whomp/collision.inc.c", "whomp_seg6_collision_06020A0C", 0xB00),
        ("levels/rr/donut_block/collision.inc.c", "rr_seg7_collision_donut_platform", 0x2400),
    ]:
        start = 0x124CCE0 + offset
        mesh = struct.unpack_from(">66h", rom, start)
        path = ROOT / file
        text = path.read_text()
        a = text.index("{", text.index(symbol + "[]"))
        b = text.index("};", a)
        path.write_text(text[:a] + "{" + ",".join(map(str, mesh)) + text[b:])
    # 802a32cc..802a3308 removes both object-count particle caps.
    patch(
        "src/game/object_helpers.c",
        "if ((gPrevFrameObjectCount > (OBJECT_POOL_CAPACITY - 90)) && numParticles > 10)",
        "if (FALSE)",
    )
    patch(
        "src/game/object_helpers.c",
        "if (gPrevFrameObjectCount > (OBJECT_POOL_CAPACITY - 30))",
        "if (FALSE)",
    )
    # Native overrides at 80306d44/80306e58 force the pendulum to slow.
    behaviors = "src/game/behaviors/"
    # ABC 0x802F3C7C and 0x802F3C98 replace the sound and pickup reward.
    patch(
        behaviors + "mushroom_1up.inc.c",
        """play_sound(SOUND_GENERAL_COLLECT_1UP, gGlobalSoundSource);
        gMarioState->numLives++;""",
        """if (gCurrLevelNum == LEVEL_BOB) {
            play_sound(SOUND_MARIO_MAMA_MIA, gGlobalSoundSource);
            gMarioState->health = 0;
        } else {
            play_sound(SOUND_GENERAL_COLLECT_1UP, gGlobalSoundSource);
            gMarioState->numLives++;
        }""",
    )
    patch(behaviors + "ttc_pendulum.inc.c", "gTTCSpeedSetting == TTC_SPEED_RANDOM", "FALSE")
    patch(
        behaviors + "amp.inc.c",
        "o->oAmpRadiusOfRotation = 200.0f;",
        "o->oAmpRadiusOfRotation = 350.0f;",
    )
    patch(
        behaviors + "amp.inc.c",
        "o->oAmpRadiusOfRotation = 300.0f;",
        "o->oAmpRadiusOfRotation = 200.0f;",
    )
    patch(
        behaviors + "rolling_log.inc.c",
        """o->oPitouneUnkF8 = 3970.0f;
    o->oPitouneUnkFC = 3654.0f;
    o->oPitouneUnkF4 = 271037.0f;
    o->oMoveAngleYaw = 8810;""",
        """o->oPitouneUnkF8 = -5651.0f;
    o->oPitouneUnkFC = 4885.0f;
    o->oPitouneUnkF4 = 2250000.0f;
    o->oMoveAngleYaw = o->oFaceAngleYaw;""",
    )
    patch(
        "src/game/level_update.c",
        "    area_update_objects();",
        "    area_update_objects();\n    gTTCSpeedSetting = 2;",
    )
    patch(
        behaviors + "mips.inc.c",
        "if (save_file_get_total_star_count(gCurrSaveFileNum - 1, COURSE_MIN - 1, COURSE_MAX - 1) >= 15",
        "if (gCurrLevelNum == LEVEL_BOB) { o->oBehParams2ndByte = 0; o->oMipsForwardVelocity = 40.f; } else if (save_file_get_total_star_count(gCurrSaveFileNum - 1, COURSE_MIN - 1, COURSE_MAX - 1) >= 15",
    )
    patch(
        "data/behavior_data.c",
        """    DROP_TO_FLOOR(),
    ADD_FLOAT(oPosY, 1),
    SCALE(/*Unused*/ 0, /*Field*/ 140),""",
        """    OR_INT(oFlags, 0x49),
    OR_INT(oFlags, 0x49),
    SCALE(/*Unused*/ 0, /*Field*/ 140),""",
    )
    patch("src/game/behaviors/donut_platform.inc.c", "o->oDistanceToMario > 2500.0f))", "FALSE))")
    patch(
        "data/behavior_data.c",
        """const BehaviorScript bhvWaterBombSpawner[] = {
    BEGIN(OBJ_LIST_GENACTOR),
    OR_INT(oFlags, (OBJ_FLAG_COMPUTE_DIST_TO_MARIO | OBJ_FLAG_UPDATE_GFX_POS_AND_ANGLE)),
    DROP_TO_FLOOR(),
    BEGIN_LOOP(),
        CALL_NATIVE(bhv_water_bomb_spawner_update),""",
        """const BehaviorScript bhvWaterBombSpawner[] = {
    BEGIN(OBJ_LIST_SURFACE),
    OR_INT(oFlags, 1),
    ADD_INT(oMoveAngleYaw, 0x4000),
    BEGIN_LOOP(),
        CALL_NATIVE(bhv_water_bomb_spawner_update),""",
    )
    # The ROM reuses the next behavior's bytes for a reverse ferris wheel.
    # Keep both symbols intact and implement the longer loop in native code.
    patch(
        "src/game/behaviors/water_bomb.inc.c",
        "void bhv_water_bomb_spawner_update(void) {",
        """void bhv_water_bomb_spawner_update(void) {
    if (gCurrLevelNum == LEVEL_BOB) {
        if (!o->oTimer) bhv_ferris_wheel_axle_init();
        o->oFaceAngleRoll -= 400;
        load_object_collision_model();
        return;
    }""",
    )
    patch(
        "data/behavior_data.c",
        """SET_INTERACT_TYPE(INTERACT_STAR_OR_KEY),
    SET_INT(oInteractionSubtype, INT_SUBTYPE_GRAND_STAR),""",
        """SET_INT(oInteractType, 0x2000),
    SET_INT(oIntangibleTimer, 0),
    SET_INT(oIntangibleTimer, 0),""",
    )
    star = ROOT / "src/game/behaviors/grand_star.inc.c"
    star.write_text(
        star.read_text().split("void bhv_grand_star_loop")[0]
        + """
void bhv_grand_star_loop(void) {
    N64_FRAME(32);
    o->oFaceAngleYaw += 0x400;
    if (o->header.gfx.sharedChild != NULL) {
        cur_obj_scale(2.0f);
        if (obj_check_if_collided_with_object(o, gMarioObject)) {
            o->oAction = 1;
            spawn_mist_particles_variable(0, 10, 30.f);
            level_trigger_warp(gMarioState, WARP_OP_DEMO_END);
            gMarioState->action = ACT_UNINITIALIZED;
            o->activeFlags = 0;
        }
    }
}
"""
    )


def check_layout():
    """Reject code generation that moves US engine data, including behavior pointers."""

    def symbols(root):
        rows = (root / "build/us_web_headless/sm64.map").read_text().splitlines()
        return {
            name: (int(addr, 16), int(size, 16))
            for line in rows
            if len(fields := line.split()) == 4
            for addr, _, size, name in [fields]
            if addr != "-" and name.startswith(("g", "bhv", "s")) and ":" not in name
        }

    original = symbols(BINDS / "sm64-port")
    updated = symbols(ROOT)
    moved = [name for name, value in original.items() if updated.get(name) != value]
    if moved or updated.get("gMarioStates", (None,))[0] != 0xB0A010:
        raise ValueError(f"US linker layout mismatch: {moved[:10]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    args = parser.parse_args()
    rom = checked_rom(args.rom)
    data = extract(
        rom,
        (BINDS / "baserom.us.z64").read_bytes(),
        (BINDS / "rust/src/sm64/mupen/tables.rs").read_text(),
    )
    if ROOT.resolve() != ROOT or any(p.is_symlink() for p in ROOT.rglob("*")):
        raise ValueError("Refusing linked build directory")
    shutil.copytree(BINDS / "sm64-port", ROOT, dirs_exist_ok=True)
    generate(rom, data)
    subprocess.run(
        ["make", "-j6", "TARGET_WEB=1", "VERSION=us", "HEADLESS_VERSION=1"], cwd=ROOT, check=True
    )
    check_layout()
    shutil.copyfile(
        ROOT / "build/us_web_headless/sm64.us.wasm",
        args.rom.with_name("sm64_headless_abc_trials.wasm"),
    )


if __name__ == "__main__":
    main()

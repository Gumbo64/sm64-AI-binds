#!/usr/bin/env python3
"""Diagnostic tool for US SL:100c+S5 k=42 single-cutscene close (-14f vs v135).

Compares v135 WR, host 5m search best.m64, single_cutscene_101930, jump_101930,
sl7_102076, astra_k42_direct_L6A2_102514, and seed_k42_c98_rc7_101920 frame by
frame in live US WASM (zero RAM edits).
"""

import struct
import sys
from pathlib import Path

VENTURI = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
SHARED = VENTURI / "runs/ds_swarm/shared_notes"
ROM_US = Path("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")

sys.path.insert(0, str(VENTURI / "tools/jp_port"))
import jp_core as jc  # noqa: E402

OBJ_STRIDE = 0x260
OBJ_COUNT = 240
# Object field offsets in SM64 US WASM (32-bit pointers, standard Object struct):
# Let's verify behavior offset + pos + home + action + timer + interactType + behParams
OFF_ACTIVE = 0x74
OFF_POS_X = 0xA0
OFF_POS_Y = 0xA4
OFF_POS_Z = 0xA8
OFF_VEL_X = 0xAC
OFF_VEL_Y = 0xB0
OFF_VEL_Z = 0xB4
OFF_FV = 0xB8
OFF_INTERACT_TYPE = 0x130
OFF_ACTION = 0x14C
OFF_SUBACTION = 0x150
OFF_TIMER = 0x154
OFF_BEH_PARAMS_2ND = 0x144
OFF_HOME_X = 0x164
OFF_HOME_Y = 0x168
OFF_HOME_Z = 0x16C
OFF_INTANGIBLE = 0x9C
OFF_BEH_PARAMS = 0x188
OFF_BEHAVIOR = 0x20C


def read_u8(base, addr):
    return jc.read_i8(base, addr) & 0xFF


def read_s16(base, addr):
    return jc.read_i16(base, addr)


def read_u16(base, addr):
    return jc.read_u16(base, addr)


def read_s32(base, addr):
    return jc.read_i32(base, addr)


def read_u32(base, addr):
    return jc.read_u32(base, addr)


def read_f32(base, addr):
    return jc.read_f32(base, addr)


def get_objects(game, state):
    base = state.base
    pool = jc.US["gObjectPool"]
    objs = []
    for slot in range(OBJ_COUNT):
        addr = pool + slot * OBJ_STRIDE
        active = read_s16(base, addr + OFF_ACTIVE)
        if not active:
            continue
        beh = read_u32(base, addr + OFF_BEHAVIOR)
        itype = read_u32(base, addr + OFF_INTERACT_TYPE)
        pos = (
            read_f32(base, addr + OFF_POS_X),
            read_f32(base, addr + OFF_POS_Y),
            read_f32(base, addr + OFF_POS_Z),
        )
        home = (
            read_f32(base, addr + OFF_HOME_X),
            read_f32(base, addr + OFF_HOME_Y),
            read_f32(base, addr + OFF_HOME_Z),
        )
        vel = (
            read_f32(base, addr + OFF_VEL_X),
            read_f32(base, addr + OFF_VEL_Y),
            read_f32(base, addr + OFF_VEL_Z),
        )
        objs.append(
            {
                "slot": slot,
                "active": active,
                "beh": beh,
                "itype": itype,
                "act": read_s32(base, addr + OFF_ACTION),
                "sub": read_s32(base, addr + OFF_SUBACTION),
                "timer": read_s32(base, addr + OFF_TIMER),
                "bp": read_u32(base, addr + OFF_BEH_PARAMS),
                "bp2": read_s32(base, addr + OFF_BEH_PARAMS_2ND),
                "intang": read_s32(base, addr + OFF_INTANGIBLE),
                "pos": pos,
                "home": home,
                "vel": vel,
            }
        )
    return objs


def read_cam_cutscene(game, state):
    base = state.base
    cam_ptr = read_u32(base, jc.US["gCamera"])
    if cam_ptr == 0:
        return (0, 0)
    return (read_u8(base, cam_ptr + 0x30), read_u8(base, cam_ptr + 0x00))


def read_snapshot(game, state):
    base = state.base
    ms = jc.US["gMarioStates"]
    act = read_u32(base, ms + 0x0C)
    act_state = read_u16(base, ms + 0x18)
    act_timer = read_u16(base, ms + 0x1A)
    pos = (
        read_f32(base, ms + 0x3C),
        read_f32(base, ms + 0x40),
        read_f32(base, ms + 0x44),
    )
    vel = (
        read_f32(base, ms + 0x48),
        read_f32(base, ms + 0x4C),
        read_f32(base, ms + 0x50),
    )
    fv = read_f32(base, ms + 0x54)
    face_yaw = read_s16(base, ms + 0x2E)
    coins = read_s16(base, ms + 0xA8)
    stars = read_s16(base, ms + 0xAA)
    ts = read_u32(base, jc.US["gTimeStopState"])
    rc = read_u8(base, jc.US["gRedCoinsCollected"])
    lvl = read_s16(base, jc.US["gCurrLevelNum"])
    area = read_s16(base, jc.US["gCurrAreaIndex"])
    cf = read_u16(base, jc.US["sSelectionFlags"])
    rng = read_u16(base, jc.US["gRandomSeed16"])
    gt = read_u32(base, jc.US["gGlobalTimer"])
    sl_mask = read_u8(base, jc.US["gSaveBuffer"] + 0x0C + 9)
    cs, cam_mode = read_cam_cutscene(game, state)
    return {
        "act": act,
        "act_state": act_state,
        "act_timer": act_timer,
        "pos": pos,
        "vel": vel,
        "fv": fv,
        "yaw": face_yaw,
        "coins": coins,
        "rc": rc,
        "stars": stars,
        "sl_mask": sl_mask,
        "ts": ts,
        "cs": cs,
        "cam_mode": cam_mode,
        "lvl": lvl,
        "area": area,
        "cf": cf,
        "rng": rng,
        "gt": gt,
    }


def trace_movie(gen, name, path, f_start, f_end, extra_neutral=0, pad_ref=None):
    _, pads = jc.load_m64(str(path))
    if extra_neutral > 0:
        pads = list(pads) + [jc.GamePad(0, 0, 0)] * extra_neutral
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    limit = min(f_end, len(pads))
    print(f"\n==================== {name} (len={len(pads)}) ====================")
    prev_key = None
    star_behs = set()
    for f in range(1, limit + 1):
        game.step_game(pads[f - 1])
        if f < f_start:
            continue
        s = read_snapshot(game, state)
        objs = get_objects(game, state)
        # Find star objects (itype == 0x1000) or hidden red coin star spawner (check pos near (5058, 1024, -94) or high beh)
        stars_live = [
            o
            for o in objs
            if o["itype"] == 0x1000
            or (abs(o["pos"][0] - 5058) < 200 and abs(o["pos"][2] - (-94)) < 200)
        ]
        # Also detect any newly spawned objects or star spawners
        star_strs = []
        for o in stars_live:
            star_strs.append(
                f"s{o['slot']}(beh={o['beh']:#x},it={o['itype']:#x},a={o['act']},t={o['timer']},bp2={o['bp2']},p=({o['pos'][0]:.0f},{o['pos'][1]:.0f},{o['pos'][2]:.0f}),h=({o['home'][0]:.0f},{o['home'][1]:.0f},{o['home'][2]:.0f}),vy={o['vel'][1]:.1f})"
            )
        key = (
            s["act"],
            s["coins"],
            s["rc"],
            s["stars"],
            s["sl_mask"],
            s["ts"],
            s["cs"],
            s["lvl"],
            s["area"],
            len(stars_live),
            tuple((o["slot"], o["act"], o["itype"]) for o in stars_live),
        )
        # Print on state change, or around key windows
        show = (
            key != prev_key
            or f in (f_start, limit)
            or (f <= f_start + 30)
            or (s["ts"] == 0 and prev_key is not None and prev_key[5] != 0)
        )
        if show:
            p = pads[f - 1]
            print(
                f"f={f:6d} L{s['lvl']}A{s['area']} c={s['coins']:3d} rc={s['rc']} st={s['stars']:2d} sl={s['sl_mask']:#04x} "
                f"ts={s['ts']:#04x} cs={s['cs']:2d} act={s['act']:#010x}({s['act_state']},{s['act_timer']:3d}) "
                f"pos=({s['pos'][0]:7.1f},{s['pos'][1]:6.1f},{s['pos'][2]:7.1f}) "
                f"vel=({s['vel'][0]:5.1f},{s['vel'][1]:5.1f},{s['vel'][2]:5.1f}) fv={s['fv']:5.1f} "
                f"cf={s['cf']:#x} rng={s['rng']:#06x} pad=({p.button:#06x},{p.stick_x:4d},{p.stick_y:4d})"
            )
            for ss in star_strs:
                print(f"    OBJ: {ss}")
        prev_key = key


def main():
    gen = jc.SM64GameGenerator.new(ROM_US.read_bytes())

    v135 = SHARED / "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
    host_best = VENTURI / "runs/us_sl_k42_c100_rc8_101930_close_l6a2_5m_12t/best.m64"
    single = SHARED / "us_v125b_k42_c100_rc8_single_cutscene_101930_VERIFIED.m64"
    jump = SHARED / "us_v125b_k42_c100_rc8_jump_101930_VERIFIED.m64"
    sl7 = SHARED / "us_v125b_m22f_k42_sl7_rc8_102076_VERIFIED.m64"
    astra = SHARED / "astra_k42_direct_L6A2_102514_cf4.m64"

    # First check prefix identity between seed_98c, single, jump, sl7
    _, p_seed = jc.load_m64(str(SHARED / "seed_k42_c98_rc7_101920.m64"))
    _, p_single = jc.load_m64(str(single))
    _, p_jump = jc.load_m64(str(jump))
    _, p_sl7 = jc.load_m64(str(sl7))
    for nm, pp in [("single", p_single), ("jump", p_jump), ("sl7", p_sl7)]:
        diff = [
            i
            for i in range(min(len(p_seed), len(pp)))
            if (p_seed[i].button, p_seed[i].stick_x, p_seed[i].stick_y)
            != (pp[i].button, pp[i].stick_x, pp[i].stick_y)
        ]
        print(f"seed_98c vs {nm}: len={len(pp)}, diffs_in_first_101920={len(diff)} (first={diff[:5]})")

    trace_movie(gen, "v135 WR", v135, 101935, 102390)
    trace_movie(gen, "host 5m best (from single_101930)", host_best, 101920, 102500)
    trace_movie(gen, "single_101930 + 260 neutral", single, 101920, 102190, extra_neutral=260)
    trace_movie(gen, "jump_101930 + 260 neutral", jump, 101920, 102190, extra_neutral=260)
    trace_movie(gen, "sl7_102076 + 180 neutral", sl7, 101920, 102256, extra_neutral=180)
    trace_movie(gen, "astra_k42_direct_L6A2", astra, 101920, 102520)


if __name__ == "__main__":
    main()

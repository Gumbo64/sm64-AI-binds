#!/usr/bin/env python3
"""Standalone Frame-0 live JP WASM verifier + #211 10-seed RNG / RNG+GT auditor for V077 THI:100c+S3."""
import ctypes, json, pathlib, struct, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S

M64_PATH = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_opt.m64"
PREFIX_PATH = ROOT / "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"
US_V077_DUR = 2266


def check_header(hdr):
    magic = hdr[:4]
    ver = struct.unpack_from("<I", hdr, 4)[0]
    crc1 = struct.unpack_from("<I", hdr, 0xe4)[0]
    cc = struct.unpack_from("<H", hdr, 0xe8)[0]
    return magic, ver, crc1, cc


def main():
    hdr, inps = S.load_m64(M64_PATH)
    _, pref_inps = S.load_m64(PREFIX_PATH)
    magic, ver, crc1, cc = check_header(hdr)
    prefix_match = (len(inps) >= len(pref_inps) and inps[:len(pref_inps)] == pref_inps)
    print(f"File: {M64_PATH} (len={len(inps)})")
    print(f"Header: magic={magic!r} ver={ver} crc1={crc1:#010x} cc={cc:#06x} prefix_match={prefix_match} (pref_len={len(pref_inps)})")

    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    g = gen.create_game()
    b = ctypes.addressof(g.memory.data_ptr(g.store).contents)
    ms = jc.JP["gMarioStates"]

    entry_frame = None
    first_exit_frame = None
    star100_frame = None
    starS3_frame = None
    star_events = []
    prev_lv = -1
    prev_st = -1
    prev_mask = -1
    entry_snapshot = None
    mlen = g.memory.data_len(g.store)

    for f, (btn, sx, sy) in enumerate(inps):
        g.step_game(GamePad(btn, sx, sy))
        lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
        ar = jc.read_i16(b, jc.JP["gCurrAreaIndex"])
        st = jc.read_i16(b, ms + 0xaa)
        mask = jc.read_i8(b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
        c = jc.read_i16(b, ms + 0xa8)
        if f >= len(pref_inps) - 10:
            if entry_frame is None and lv == 13 and prev_lv == 6:
                entry_frame = f + 1
                entry_snapshot = ctypes.string_at(b, mlen)
                entry_rng = jc.read_u16(b, jc.JP["gRandomSeed16"])
                entry_gt = jc.read_u32(b, jc.JP["gGlobalTimer"])
            if entry_frame is not None and first_exit_frame is None and lv == 6 and prev_lv == 13:
                first_exit_frame = f + 1
                exit_pos = (jc.read_f32(b, ms+0x3c), jc.read_f32(b, ms+0x40), jc.read_f32(b, ms+0x44))
                exit_act = jc.read_u32(b, ms+0x0c)
                exit_rng = jc.read_u16(b, jc.JP["gRandomSeed16"])
                exit_gt = jc.read_u32(b, jc.JP["gGlobalTimer"])
            if st != prev_st or mask != prev_mask:
                if f > len(pref_inps):
                    star_events.append((f + 1, lv, ar, prev_st, st, prev_mask, mask, c))
                    if mask == 0x43 and star100_frame is None:
                        star100_frame = f + 1
                    if mask == 0x47 and starS3_frame is None:
                        starS3_frame = f + 1
        prev_lv, prev_st, prev_mask = lv, st, mask

    end_lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
    end_ar = jc.read_i16(b, jc.JP["gCurrAreaIndex"])
    end_st = jc.read_i16(b, ms + 0xaa)
    end_mask = jc.read_i8(b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
    end_act = jc.read_u32(b, ms + 0x0c)
    end_pos = (jc.read_f32(b, ms+0x3c), jc.read_f32(b, ms+0x40), jc.read_f32(b, ms+0x44))
    end_rng = jc.read_u16(b, jc.JP["gRandomSeed16"])
    course_dur = (first_exit_frame - entry_frame) if (entry_frame and first_exit_frame) else -1
    print(f"Frame-0: entry_f={entry_frame} (rng={entry_rng:#06x}, gt={entry_gt}) star100c_f={star100_frame} starS3_f={starS3_frame} first_exit_f={first_exit_frame} course_dur={course_dur}f (delta_vs_us={course_dur-US_V077_DUR:+d}f)")
    print(f"Star events: {star_events}")
    print(f"End: L{end_lv}A{end_ar} st={end_st} thi_mask={end_mask:#04x} act={end_act:#x} pos=({end_pos[0]:.1f},{end_pos[1]:.1f},{end_pos[2]:.1f}) rng={end_rng:#06x}")

    # #211 10-seed RNG & 10-seed RNG+GT invariance audit at L13 entry_frame!
    seeds = [0x0001, 0x1234, 0x2468, 0x39f5, 0x5555, 0x7777, 0x8a22, 0x9abc, 0xbeef, 0xdead]
    gt_offsets = [0, 3, 7, 13, 29, 53, 97, 149, 251, 509]
    tail = inps[entry_frame:]
    rng_pass = 0
    rng_gt_pass = 0
    for mode in ("RNG", "RNG+GT"):
        passes = []
        for idx, sd in enumerate(seeds):
            ctypes.memmove(b, entry_snapshot, mlen)
            ctypes.c_uint16.from_address(b + jc.JP["gRandomSeed16"]).value = sd
            if mode == "RNG+GT":
                ctypes.c_uint32.from_address(b + jc.JP["gGlobalTimer"]).value = entry_gt + gt_offsets[idx]
            ok_100 = False
            ok_s3 = False
            ok_exit = False
            for btn, sx, sy in tail:
                g.step_game(GamePad(btn, sx, sy))
                mask = jc.read_i8(b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
                if mask == 0x43: ok_100 = True
                if mask == 0x47 and ok_100: ok_s3 = True
                if ok_s3 and jc.read_i16(b, jc.JP["gCurrLevelNum"]) == 6:
                    ok_exit = True
                    break
            ok = ok_100 and ok_s3 and ok_exit and jc.read_i16(b, ms + 0xaa) == 81
            passes.append((hex(sd), ok, jc.read_i16(b, ms + 0xa8), jc.read_i16(b, ms + 0xaa), hex(jc.read_i8(b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff)))
            if ok:
                if mode == "RNG": rng_pass += 1
                else: rng_gt_pass += 1
        print(f"#211 {mode}: {rng_pass if mode=='RNG' else rng_gt_pass}/10 -> {passes}")


if __name__ == "__main__":
    main()

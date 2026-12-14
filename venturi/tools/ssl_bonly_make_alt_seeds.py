#!/usr/bin/env python3
"""Generate true alternate-RNG + alternate-GT US power-on SSL Area 1 prefixes.

No RAM edits: tweaks 1-3 frames in Castle Basement (L6A3) right before entering
the SSL wall, then uses neutral inputs + a single A press on the act select
until the exact first frame of L8A1 (SSL Area 1, SPAWN_NO_SPIN_AIRBORNE).

The WASM headless emulator does NOT process joystick navigation on the act
selector, so the loaded act is always sInitSelectedActNum (determined by the
save file's SSL star flags). To enter with Act 4, we use a later entry point
(save_frame=74285, ssl_mask=0x77) where sInitSelectedActNum=4 naturally.

Outputs (untracked, under venturi/runs/ssl_bonly/ or shared_notes/):
  - us_ssl_act1_alt_rng_gt.m64  (Act 1, stars=59, SSL mask=0x00, cf=4)
  - us_ssl_act2_alt_rng_gt.m64  (Act 2, stars=60, SSL mask=0x01, cf=4)
  - us_ssl_act4_alt_rng_gt.m64  (Act 4, stars=65, SSL mask=0x77, cf=4)
"""
from __future__ import annotations

import argparse
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
VENTURI_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402

REF_M64 = os.path.join(
    HOST_VENTURI,
    "runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64",
)
OUT_DIR = os.path.join(HOST_VENTURI, "runs/ssl_bonly")


def load_m64(path: str):
    with open(path, "rb") as f:
        data = f.read()
    hdr = bytearray(data[:0x400])
    n = (len(data) - 0x400) // 4
    inputs = []
    for i in range(n):
        b, sx, sy = struct.unpack_from(">Hbb", data, 0x400 + i * 4)
        inputs.append((b, sx, sy))
    return hdr, inputs


def save_m64(path: str, hdr: bytearray, inputs: list[tuple[int, int, int]]):
    out_hdr = bytearray(hdr)
    n = len(inputs)
    struct.pack_into("<I", out_hdr, 0x0C, 2 * n)  # VIs
    struct.pack_into("<I", out_hdr, 0x18, n)      # input samples
    buf = bytearray(out_hdr)
    for b, sx, sy in inputs:
        buf.extend(struct.pack(">Hbb", b, sx, sy))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(buf)


def read_state(game) -> dict:
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    save_file = U["gSaveBuffer"] + (jc.read_i16(base, U["gCurrSaveFileNum"]) - 1) * jc.SAVE_FILE_STRIDE
    ssl_mask = struct.unpack_from("B", memoryview((jc.ctypes.c_uint8 * 1).from_address(base + save_file + jc.SAVE_FILE_COURSE_STARS + 7)))[0]
    return {
        "level": jc.read_i16(base, U["gCurrLevelNum"]),
        "area": jc.read_i16(base, U["gCurrAreaIndex"]),
        "act": jc.read_i16(base, U["gCurrActNum"]),
        "action": jc.read_u32(base, m + jc.MARIO_action),
        "pos": (
            jc.read_f32(base, m + jc.MARIO_pos),
            jc.read_f32(base, m + jc.MARIO_pos + 4),
            jc.read_f32(base, m + jc.MARIO_pos + 8),
        ),
        "fv": jc.read_f32(base, m + jc.MARIO_forwardVel),
        "yaw": jc.read_i16(base, m + jc.MARIO_faceAngle + 2),
        "coins": jc.read_i16(base, m + jc.MARIO_numCoins),
        "stars": jc.read_i16(base, m + jc.MARIO_numStars),
        "ssl_mask": ssl_mask,
        "rng": jc.read_u16(base, U["gRandomSeed16"]),
        "gt": jc.read_u32(base, U["gGlobalTimer"]),
        "cf": jc.read_u16(base, U["sSelectionFlags"]),
        "act_timer": jc.read_i16(base, U["sActSelectorMenuTimer"]),
        "init_act": jc.read_i8(base, U["sInitSelectedActNum"]),
    }


def step_pad(game, pad_tuple: tuple[int, int, int]):
    b, sx, sy = pad_tuple
    game.step_game(GamePad(b, sx, sy))


def find_alt_entry(
    gen: SM64GameGenerator,
    game,
    base_inputs: list[tuple[int, int, int]],
    save_frame: int,
    orig_rng: int,
    orig_gt: int,
    expected_act: int,
    expected_stars: int,
    expected_ssl_mask: int,
    tweak_offsets: list[int],
    act_wait_frames: int = 19,
    pre_advanced: bool = False,
):
    """Advance once to save_frame (unless pre_advanced), then probe small pre-wall-entry tweaks.

    The act selector in the WASM headless emulator does NOT process joystick navigation,
    so the loaded act is always sInitSelectedActNum (determined by ssl_mask). To enter
    with a specific act, use a save_frame where the star flags naturally produce that act.
    """
    if not pre_advanced:
        for i in range(save_frame):
            step_pad(game, base_inputs[i])
    snap = jc.dump_mutable(gen, game)

    # First inspect frames save_frame .. save_frame+30 in reference
    print(f"=== Reference around frame {save_frame} (Act {expected_act}) ===")
    for k in range(30):
        st = read_state(game)
        inp = base_inputs[save_frame + k]
        if k < 25:
            print(
                f"  f={save_frame+k} L{st['level']}A{st['area']} act=0x{st['action']:08x} "
                f"pos=({st['pos'][0]:.1f},{st['pos'][1]:.1f},{st['pos'][2]:.1f}) "
                f"fv={st['fv']:.1f} rng=0x{st['rng']:04x} gt={st['gt']} in={inp}"
            )
        step_pad(game, inp)

    # Try small castle-basement tweaks (delaying dive/walk, braking to land & spawn dust, or stick tweak)
    candidates = []
    for off in tweak_offsets:
        for mode in ("neutral_1f", "neutral_2f", "neutral_3f", "brake_land_walk", "dive_walk", "jump_walk"):
            jc.restore_mutable(gen, game, snap)
            tail: list[tuple[int, int, int]] = []
            # Copy reference up to off
            for k in range(off):
                inp = base_inputs[save_frame + k]
                tail.append(inp)
                step_pad(game, inp)

            if mode == "neutral_1f":
                extra = [(0, 0, 0)]
                ref_idx = off
            elif mode == "neutral_2f":
                extra = [(0, 0, 0), (0, 0, 0)]
                ref_idx = off
            elif mode == "neutral_3f":
                extra = [(0, 0, 0), (0, 0, 0), (0, 0, 0)]
                ref_idx = off
            elif mode == "brake_land_walk":
                # Brake in midair so Mario lands on hallway floor (spawns dust -> new RNG!),
                # then walk straight toward SSL wall (+Z).
                extra = [(0, 0, -127)] * 22 + [(0, 0, 127)] * 70
                ref_idx = off + 1
            elif mode == "dive_walk":
                # Press B to dive/punch-dust on the hallway floor, then walk into SSL wall
                extra = [(jc.B_BTN, 0, 127)] + [(0, 0, 127)] * 50
                ref_idx = off + 1
            elif mode == "jump_walk":
                # Press A to jump + land dust on hallway floor, then walk into SSL wall
                extra = [(jc.A_BTN, 0, 127)] * 4 + [(0, 0, 127)] * 60
                ref_idx = off + 1
            else:
                continue

            entered_wall = False
            for inp in extra:
                st = read_state(game)
                if st["action"] == 0x00001300:
                    entered_wall = True
                    break
                tail.append(inp)
                step_pad(game, inp)

            # Follow reference inputs until DISAPPEARED (entered wall), up to 40 frames
            if not entered_wall:
                for k in range(40):
                    st = read_state(game)
                    if st["action"] == 0x00001300:
                        entered_wall = True
                        break
                    inp = base_inputs[save_frame + ref_idx + k]
                    tail.append(inp)
                    step_pad(game, inp)

            if not entered_wall:
                # Jump into the SSL wall (pushing north with A) for up to 40f
                for j in range(40):
                    st = read_state(game)
                    if st["action"] == 0x00001300:
                        entered_wall = True
                        break
                    inp = (jc.A_BTN if (j % 12 < 6) else 0, 0, 127)
                    tail.append(inp)
                    step_pad(game, inp)

            if not entered_wall:
                continue

            # Now wait neutrally until level==8 (act select screen loads)
            reached_l8 = False
            for _ in range(120):
                st = read_state(game)
                if st["level"] == 8:
                    reached_l8 = True
                    break
                tail.append((0, 0, 0))
                step_pad(game, (0, 0, 0))
            if not reached_l8:
                continue

            # Wait on act select, then press A once timer threshold is met.
            pressed_a = False
            for tick in range(300):
                st = read_state(game)
                if st["level"] == 8 and st["area"] == 1 and st["action"] == 0x00001924:
                    break
                if not pressed_a and st["act_timer"] >= act_wait_frames:
                    tail.append((jc.A_BTN, 0, 0))
                    step_pad(game, (jc.A_BTN, 0, 0))
                    pressed_a = True
                else:
                    tail.append((0, 0, 0))
                    step_pad(game, (0, 0, 0))

            st = read_state(game)
            if off == 0:
                print(
                    f"  [diag] off=+{off} {mode}: L{st['level']}A{st['area']} act={st['act']} "
                    f"mario_act=0x{st['action']:08x} rng=0x{st['rng']:04x} gt={st['gt']} "
                    f"cf={st['cf']} st={st['stars']} mask=0x{st['ssl_mask']:02x}"
                )
            if (
                st["level"] == 8
                and st["area"] == 1
                and st["action"] == 0x00001924
                and st["act"] == expected_act
                and st["stars"] == expected_stars
                and st["ssl_mask"] == expected_ssl_mask
                and st["cf"] == 4
                and st["coins"] == 0
                and st["rng"] != orig_rng
                and st["gt"] != orig_gt
            ):
                candidates.append((mode, off, st, base_inputs[:save_frame] + tail))
                print(
                    f"  [HIT] off=+{off} mode={mode}: F={save_frame+len(tail)} "
                    f"act={st['act']} rng=0x{st['rng']:04x} (orig 0x{orig_rng:04x}) "
                    f"gt={st['gt']} (orig {orig_gt}, dgt={st['gt']-orig_gt:+d}) cf={st['cf']}"
                )
    return candidates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    hdr, ref_inputs = load_m64(REF_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)

    # Act 1: ref enters L8A1 at 68,538 (gt=68539, rng=0x1877), Astra gt=68543 rng=0x1877
    game = gen.create_game()
    for i in range(68395):
        step_pad(game, ref_inputs[i])
    snap_68395 = jc.dump_mutable(gen, game)

    cands1 = find_alt_entry(
        gen,
        game,
        ref_inputs,
        save_frame=68395,
        orig_rng=0x1877,
        orig_gt=68539,
        expected_act=1,
        expected_stars=59,
        expected_ssl_mask=0x00,
        tweak_offsets=[0, 2, 4, 6, 8, 10, 12],
        act_wait_frames=20,
        pre_advanced=True,
    )
    if not cands1:
        raise RuntimeError("No Act 1 alt-RNG+GT candidate found!")

    # Pick cleanest shortest candidate with distinct rng and gt != 68543
    best1 = next((c for c in cands1 if c[2]["gt"] != 68543), cands1[0])
    mode1, off1, st1, inp1 = best1
    out1 = os.path.join(OUT_DIR, "us_ssl_act1_alt_rng_gt.m64")
    print(f"\nSELECTED Act 1: {mode1} @ +{off1} -> F={len(inp1)} rng=0x{st1['rng']:04x} gt={st1['gt']} cf={st1['cf']}")
    if not args.dry_run:
        save_m64(out1, hdr, inp1)
        print(f"Wrote {out1}")

    # Act 2: ref enters L8A1 at 69,334 (gt=69335, rng=0xc010), Astra gt=69341 rng=0xc010
    jc.restore_mutable(gen, game, snap_68395)
    for i in range(68395, 69195):
        step_pad(game, ref_inputs[i])
    cands2 = find_alt_entry(
        gen,
        game,
        ref_inputs,
        save_frame=69195,
        orig_rng=0xC010,
        orig_gt=69335,
        expected_act=2,
        expected_stars=60,
        expected_ssl_mask=0x01,
        tweak_offsets=[0, 2, 4, 6, 8, 10, 12],
        act_wait_frames=22,
        pre_advanced=True,
    )
    if not cands2:
        raise RuntimeError("No Act 2 alt-RNG+GT candidate found!")

    best2 = next((c for c in cands2 if c[2]["gt"] != 69341), cands2[0])
    mode2, off2, st2, inp2 = best2
    out2 = os.path.join(OUT_DIR, "us_ssl_act2_alt_rng_gt.m64")
    print(f"\nSELECTED Act 2: {mode2} @ +{off2} -> F={len(inp2)} rng=0x{st2['rng']:04x} gt={st2['gt']} cf={st2['cf']}")
    if not args.dry_run:
        save_m64(out2, hdr, inp2)
        print(f"Wrote {out2}")

    # Act 4: use entry 6's save point (save_frame=74285, stars=65, ssl_mask=0x77)
    # where sInitSelectedActNum=4, so the WASM emulator naturally loads Act 4.
    # Act 4/5/6 spawns Tweesters at (1017, -200, 3832) & (3066, -200, 400).
    print("\n=== Generating Act 4 alternate-RNG+GT seed ===")
    game = gen.create_game()
    for i in range(74285):
        step_pad(game, ref_inputs[i])
    cands4 = find_alt_entry(
        gen,
        game,
        ref_inputs,
        save_frame=74285,
        orig_rng=0xF2D0,
        orig_gt=74421,
        expected_act=4,
        expected_stars=65,
        expected_ssl_mask=0x77,
        tweak_offsets=[0, 2, 4, 6, 8, 10, 12],
        act_wait_frames=20,
        pre_advanced=True,
    )
    if not cands4:
        raise RuntimeError("No Act 4 alt-RNG+GT candidate found!")

    best4 = cands4[0]
    mode4, off4, st4, inp4 = best4
    out4_bonly = os.path.join(OUT_DIR, "us_ssl_act4_alt_rng_gt.m64")
    out4_shared = os.path.join(
        HOST_VENTURI, "runs/ds_swarm/shared_notes/us_ssl_act4_alt_rng_gt.m64"
    )
    print(
        f"\nSELECTED Act 4: {mode4} @ +{off4} -> F={len(inp4)} "
        f"rng=0x{st4['rng']:04x} gt={st4['gt']} cf={st4['cf']}"
    )
    if not args.dry_run:
        save_m64(out4_bonly, hdr, inp4)
        print(f"Wrote {out4_bonly}")
        save_m64(out4_shared, hdr, inp4)
        print(f"Wrote {out4_shared}")


if __name__ == "__main__":
    main()

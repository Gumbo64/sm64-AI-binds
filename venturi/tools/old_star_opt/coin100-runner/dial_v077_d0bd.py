#!/usr/bin/env python3
"""Dial exact L13A2 entry rng=0xd0bd directly off bit-exact v076_s1s2_prefix.m64 (ZERO RAM edits!)."""
import ctypes, math, pathlib, random, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
import solve_v077_fast as F

OUT_ENTRY = ROOT / "runs/old_star_opt/coin100-runner/v077_63aa_entry.m64"
TARGET_RNG = 0x63aa


def build_rng_map():
    m = {}; x = 0
    for i in range(65114):
        m[x] = i
        if x == 0x560a: x = 0
        s0 = ((x & 0xff) << 8) ^ x
        x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
        s0 = ((s0 & 0xff) << 1) ^ x
        s1 = (s0 >> 1) ^ 0xff80
        x = (0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        x &= 0xffff
    return m


def main():
    rm = build_rng_map()
    tgt_idx = rm[TARGET_RNG]
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(F.SEED_39F5)
    g = gen.create_game()
    b = ctypes.addressof(g.memory.data_ptr(g.store).contents)
    ms = jc.JP["gMarioStates"]
    mlen = g.memory.data_len(g.store)

    # First inspect Mario's position in L6A2 from f=132900..133074 in v077_39f5_r1252.m64
    for i in range(132940):
        g.step_game(GamePad(*inps_39f5[i]))
    for i in range(132940, 133075):
        g.step_game(GamePad(*inps_39f5[i]))
        if i in (132940, 132960, 132975, 132985, 132995, 133000, 133010, 133073, 133074):
            lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
            ar = jc.read_i16(b, jc.JP["gCurrAreaIndex"])
            x, y, z = [jc.read_f32(b, ms + jc.MARIO_pos + 4 * k) for k in range(3)]
            r = jc.read_u16(b, jc.JP["gRandomSeed16"])
            act = jc.read_u32(b, ms + jc.MARIO_action)
            print(f"ref f={i} L{lv}A{ar} pos=({x:.0f},{y:.0f},{z:.0f}) act={act:#x} rng={r:#06x} idx={rm[r]}", flush=True)

    # Re-boot to f=132970 (inside the THI painting room, right before jumping into the Huge THI painting!)
    g = gen.create_game()
    b = ctypes.addressof(g.memory.data_ptr(g.store).contents)
    inps = list(inps_39f5[:132970])
    for p in inps:
        g.step_game(GamePad(*p))
    x0, y0, z0 = [jc.read_f32(b, ms + jc.MARIO_pos + 4 * k) for k in range(3)]
    r0 = jc.read_u16(b, jc.JP["gRandomSeed16"])
    print(f"[ROOM START] f={len(inps)} pos=({x0:.0f},{y0:.0f},{z0:.0f}) rng={r0:#06x} idx={rm[r0]} rem={(tgt_idx-rm[r0])%65114}", flush=True)

    # Helper: measure how many ticks from current state until L13A2 entry if we jump straight into the painting!
    # Painting is at x~-5200..?, let's check painting direction from ref f=132970..133074
    # Actually let's check Mario's position at f=132970 vs f=133000 first!
    # Burn RNG cleanly in the room by jumping + ground-pounding (GP spawns ~10 dust particles = ~20 ticks per ~30f!)
    # or running/skidding back and forth safely near (x0, z0)!
    # Let's first measure how many ticks a GP in place takes, and keep Mario near (x0, z0)!
    def step_pad(btn, sx, sy):
        g.step_game(GamePad(btn, sx, sy))
        inps.append((btn, sx, sy))

    def rem_ticks():
        return (tgt_idx - rm[jc.read_u16(b, jc.JP["gRandomSeed16"])]) % 65114

    def get_pos():
        return (jc.read_f32(b, ms + jc.MARIO_pos), jc.read_f32(b, ms + jc.MARIO_pos + 4), jc.read_f32(b, ms + jc.MARIO_pos + 8))

    def stick_toward(dx, dz, mag=127):
        cam = jc.read_i16(b, jc.JP["gLakituState"] + 0x5c) * math.pi / 32768.0
        ang = math.atan2(dx, dz) - cam
        sx = int(round(max(-128, min(127, -math.sin(ang) * mag))))
        sy = int(round(max(-128, min(127, -math.cos(ang) * mag))))
        return sx, sy

    # Move slightly away from painting (toward center of room) if needed, then burn RNG down to rem <= 60!
    # Check where Mario was at f=132970 vs f=133000 by running a dry-run of ref 132970..133010
    snap_room = ctypes.string_at(b, mlen)
    for i in range(132970, 133005):
        g.step_game(GamePad(*inps_39f5[i]))
    px, py, pz = get_pos()
    print(f"[PAINTING DIR] f=132970 ({x0:.0f},{z0:.0f}) -> f=133005 ({px:.0f},{pz:.0f})", flush=True)
    ctypes.memmove(b, snap_room, mlen)

    # Safe center of room is slightly back from (x0, z0) away from (px, pz)
    cx = x0 - (px - x0) * 0.25
    cz = z0 - (pz - z0) * 0.25
    # Burn RNG fast with jump+GP in place until rem_ticks() <= 80! (0x63aa is 0 mod 4 -> exact hit!)
    step_count = 0
    while rem_ticks() > 80 and rem_ticks() < 15000 and step_count < 6000:
        act = jc.read_u32(b, ms + jc.MARIO_action)
        mx, my, mz = get_pos()
        d = math.hypot(cx - mx, cz - mz)
        if d > 180 and (act & 0x800) == 0:
            sx, sy = stick_toward(cx - mx, cz - mz, 100)
            step_pad(0, sx, sy)
        elif act in (0x0c400201, 0x04000440, 0x0c00023e, 0x04000445):
            step_pad(S.BTN_A, 0, 0)
            step_pad(S.BTN_A, 0, 0)
            step_pad(S.BTN_Z, 0, 0)
            step_count += 2
        elif act == 0x0080023c:
            step_pad(S.BTN_A, 0, 0)
        else:
            step_pad(0, 0, 0)
        step_count += 1
        if jc.read_i16(b, jc.JP["gCurrLevelNum"]) != 6:
            print("WARN: accidentally left L6!", flush=True)
            return

    # Settle idle near (x0, z0)
    for _ in range(30):
        act = jc.read_u32(b, ms + jc.MARIO_action)
        if act == 0x0c400201:
            break
        step_pad(0, 0, 0)
    mx, my, mz = get_pos()
    print(f"[BURNED] f={len(inps)} pos=({mx:.0f},{my:.0f},{mz:.0f}) rng={jc.read_u16(b,jc.JP['gRandomSeed16']):#06x} rem={rem_ticks()} (mod4={rem_ticks()%4})", flush=True)

    # Now search micro-nudges + walking/jumping straight into painting (px, pz) to hit EXACT TARGET_RNG on L13A2 entry!
    snap_near = ctypes.string_at(b, mlen)
    n_near = len(inps)

    def try_enter(pre_pads):
        ctypes.memmove(b, snap_near, mlen)
        seq = []
        for p in pre_pads:
            g.step_game(GamePad(*p))
            seq.append(p)
            if jc.read_i16(b, jc.JP["gCurrLevelNum"]) == 13:
                return jc.read_u16(b, jc.JP["gRandomSeed16"]), seq
        # Replay ref painting entry (inps_39f5[132970:133076]) which consumes ~24 ticks and jumps cleanly into THI!
        for p in inps_39f5[132970:133076]:
            g.step_game(GamePad(*p))
            seq.append(p)
            if jc.read_i16(b, jc.JP["gCurrLevelNum"]) == 13:
                return jc.read_u16(b, jc.JP["gRandomSeed16"]), seq
        return None, seq

    # Sweep small dust/step/jump/punch nudges to burn the last ~7 ticks (31 -> 24 -> 0xd0bd!)
    found = None
    rng_s = random.Random(77)
    for attempt in range(600):
        pre = []
        mode = attempt % 6
        if mode == 0:
            # Tiny stick tap (spawns 1-4 dust ticks!)
            n_w = rng_s.randint(1, 10)
            sx_ = rng_s.randint(-127, 127); sy_ = rng_s.randint(-127, 127)
            pre = [(0, sx_, sy_)] * n_w + [(0, 0, 0)] * rng_s.randint(0, 12)
        elif mode == 1:
            # Punch / kick / crouch
            btn_ = rng_s.choice([S.BTN_B, S.BTN_A, S.BTN_Z])
            pre = [(btn_, 0, 0)] * rng_s.randint(1, 3) + [(0, 0, 0)] * rng_s.randint(5, 35)
        elif mode == 2:
            # Tiny step forward + step back (keeps position near -5243, -3241!)
            n_w = rng_s.randint(2, 8)
            sx_ = rng_s.randint(-100, 100); sy_ = rng_s.randint(-100, 100)
            pre = [(0, sx_, sy_)] * n_w + [(0, -sx_, -sy_)] * n_w + [(0, 0, 0)] * rng_s.randint(2, 10)
        elif mode == 3:
            # Neutral wait + small stick tap
            pre = [(0, 0, 0)] * rng_s.randint(0, 6) + [(0, rng_s.randint(-80, 80), rng_s.randint(-80, 80))] * rng_s.randint(1, 5)
        elif mode == 4:
            # Jump + stick micro-nudge
            pre = [(S.BTN_A, rng_s.randint(-60, 60), rng_s.randint(-60, 60))] + [(0, 0, 0)] * rng_s.randint(18, 30)
        else:
            # Two tiny stick taps
            pre = [(0, rng_s.randint(-127, 127), rng_s.randint(-127, 127)) for _ in range(rng_s.randint(2, 9))] + [(0, 0, 0)] * rng_s.randint(0, 8)
        r_ent, seq = try_enter(pre)
        if r_ent is not None:
            rem_e = (tgt_idx - rm[r_ent]) % 65114
            if r_ent == TARGET_RNG:
                found = seq
                print(f"[EXACT HIT!!] attempt={attempt} rng={r_ent:#06x} entry_f={n_near + len(seq)} (hub_extra={n_near + len(seq) - 133074:+d}f)!", flush=True)
                break
            if attempt < 25 or rem_e <= 6 or rem_e >= 65108:
                print(f"  near hit att={attempt}: rng={r_ent:#06x} rem={rem_e}", flush=True)
    if found is not None:
        final_inps = inps[:n_near] + found
        S.save_m64(OUT_ENTRY, hdr, final_inps)
        print(f"SAVED {OUT_ENTRY} (len={len(final_inps)}, exact L13A2 rng={TARGET_RNG:#06x}!)!", flush=True)
    else:
        print("Did not hit exact 0xd0bd in 400 tries — tune burn target!", flush=True)


if __name__ == "__main__":
    main()

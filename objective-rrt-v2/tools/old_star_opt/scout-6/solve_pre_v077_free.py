#!/usr/bin/env python3
"""FREE-FRAME (+0f!) V074 Toad-wait RNG dial -> US_V075 (520f) -> V078 (910f) -> V077 (L13A2 0x8a22)!"""
import sys, json, math, struct
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

IDX = {}; VAL = [0] * 65114
_x = 0
for _i in range(65114):
    IDX[_x] = _i; VAL[_i] = _x; _x = rstep(_x)

PAD_N = jc.GamePad(0, 0, 0)
PAD_A = jc.GamePad(0x8000, 0, 0)
PAD_Z = jc.GamePad(0x2000, 0, 0)
PAD_B = jc.GamePad(0x4000, 0, 0)

def main():
    _, m2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, us = jc.load_m64(jc.US_M64)

    v74 = p74[len(p73):]             # 743f
    us_v75_c = us[91924+737 : 93181] # 520f
    v78 = p78[131831:-1]             # 910f
    slots_data = json.loads((OUT / "v077_l6a2_slots.json").read_text())
    slots = {int(sl["req_l6a2_rng"], 16): sl for sl in slots_data["slots"]}
    print(f"Loaded {len(slots)} V077 L6A2 slots")

    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in m2: g.step_game(p)
    sn_m2 = jc.dump_mutable(gen, g)

    # Inspect V074 around Toad dialog & star grab (f=240..420)!
    d_end = None; star_f = None
    for k, p in enumerate(v74):
        pa = s.action; psf = s.save_flags
        g.step_game(p)
        if pa == 0x20001306 and s.action != 0x20001306 and d_end is None:
            d_end = k + 1
            print(f"V074 Toad dialog ended @ f={d_end}: act={s.action:#x} pos={[round(x,1) for x in s.pos]} yaw={s.yaw} lky={s.lakitu_yaw} rng={s.rng:#06x}")
        if (s.save_flags & 0x02000000) and not (psf & 0x02000000):
            star_f = k + 1
            print(f"V074 Toad star grabbed @ f={star_f}: act={s.action:#x} pos={[round(x,1) for x in s.pos]} yaw={s.yaw} lky={s.lakitu_yaw} rng={s.rng:#06x}")
        if d_end and k in range(d_end, d_end+115, 15):
            print(f"  f={k:3d} act={s.action:#x} pos={[round(x,1) for x in s.pos]} rng={s.rng:#06x} pad=({p.button:#x},{p.stick_x},{p.stick_y})")

    # Look at f=d_end..star_f (~105 FREE frames!):
    # During f=d_end..star_f-30, Mario can hop/GP/crouch/punch IN PLACE (ZERO x,z displacement!)
    # and return to ACT_IDLE before v74[star_f-15:] jumps into the Toad star — SO v74[star_f:] (AND THE ENTIRE BLJ!)
    # REPLAYS BIT-FOR-BIT IDENTICALLY AT +0 EXTRA FRAMES!!
    # Let's check exact frame v74 starts moving toward the star!
    jc.restore_mutable(gen, g, sn_m2)
    for k in range(d_end): g.step_game(v74[k])
    sn_dend = jc.dump_mutable(gen, g)
    first_move = None
    for k in range(d_end, star_f):
        p = v74[k]
        if p.button != 0 or p.stick_x != 0 or p.stick_y != 0:
            if first_move is None:
                first_move = k
                print(f"First non-neutral pad after Toad dialog: f={k} (pad={p.button:#x},{p.stick_x},{p.stick_y})")
            break
    # Actually print all non-neutral pads between d_end and star_f!
    non_n = [(k, v74[k].button, v74[k].stick_x, v74[k].stick_y) for k in range(d_end, star_f) if v74[k].button or v74[k].stick_x or v74[k].stick_y]
    print(f"Non-neutral pads in [{d_end}..{star_f}): {len(non_n)} -> first 10: {non_n[:10]}")

    # Free idle window is [d_end, first_move)!
    # Even if first_move is early, Mario can do in-place hops/GPs/punches inside [d_end, star_f-25]
    # as long as Mario ends at the SAME pos/act before star grab!
    # Wait: let's test replacing a slice of neutral frames in [d_end, first_move) with hops, GPs, punches, kicks, double-hops!
    free_len = (first_move - d_end) if first_move else (star_f - d_end - 10)
    print(f"FREE IDLE WINDOW: [{d_end}..{d_end+free_len}) = {free_len}f (ZERO extra frames cost!)")

    cands = [("none", [])]
    # Single hops starting at offset o, hold A for ah frames!
    for o in range(0, min(40, max(1, free_len - 25)), 2):
        for ah in range(1, 14):
            seq = [PAD_N]*o + [PAD_A]*ah
            if len(seq) < free_len - 18:
                cands.append((f"o{o}_hop{ah}", seq))
    # Ground pounds inside free window!
    for o in (0, 2, 5, 10, 15):
        for ah in (1, 3, 6, 10):
            for gp_t in range(ah+1, ah+12):
                seq = [PAD_N]*o + [PAD_A]*ah + [PAD_N]*(gp_t-ah) + [PAD_Z]
                if len(seq) < free_len - 28:
                    cands.append((f"o{o}_gp{ah}_{gp_t}", seq))
    # Double hops inside free window!
    for ah1 in (1, 3, 6, 10):
        for gap in (20, 24, 28, 32):
            for ah2 in (1, 3, 6, 10):
                seq = [PAD_A]*ah1 + [PAD_N]*(gap-ah1) + [PAD_A]*ah2
                if len(seq) < free_len - 22:
                    cands.append((f"dhop_{ah1}_{gap}_{ah2}", seq))
    # Triple hops / GP + hop / punches!
    for o in (0, 3, 8, 15, 25):
        for n_b in (1, 2, 3):
            seq = [PAD_N]*o + ([PAD_B] + [PAD_N]*14)*n_b
            if len(seq) < free_len - 15:
                cands.append((f"o{o}_punch{n_b}", seq))
    # Also try 1-frame crouch/jump-kick (`A` then `B` in air -> landing dust!)
    for o in (0, 2, 5, 10):
        for ah in (1, 3, 6):
            for bt in range(ah+1, ah+12):
                seq = [PAD_N]*o + [PAD_A]*ah + [PAD_N]*(bt-ah) + [PAD_B]
                if len(seq) < free_len - 25:
                    cands.append((f"o{o}_jk{ah}_{bt}", seq))

    print(f"Testing {len(cands)} ZERO-EXTRA-FRAME (+0f!) Toad-wait dials...")
    ok_l13 = 0; seen_l13 = set()
    best_hit = None
    all_hits = []
    for name, seq in cands:
        # Pad seq with PAD_N up to free_len, then play exact v74[d_end+free_len:]!
        if len(seq) > free_len: continue
        full_mid = seq + [PAD_N]*(free_len - len(seq))
        jc.restore_mutable(gen, g, sn_dend)
        for p in full_mid: g.step_game(p)
        for p in v74[d_end+free_len:]: g.step_game(p)
        if s.level != 13 or s.area != 2 or not (s.save_flags & 0x02000000): continue
        ok_l13 += 1
        r_l13 = s.rng
        if r_l13 in seen_l13: continue
        seen_l13.add(r_l13)
        # Test US_V075(520f) -> V078(910f) -> V077 L6A2 slot!
        for p in us_v75_c: g.step_game(p)
        if s.level == 6 and s.area == 2 and s.course_stars[12] == 0x02:
            r75 = s.rng
            for p in v78: g.step_game(p)
            if s.level == 6 and s.area == 2 and s.course_stars[12] == 0x0a:
                r78 = s.rng; i78 = IDX[r78]
                sl = slots.get(r78)
                below = (11085 - i78) % 65114
                all_hits.append((sl["extra_frames"] if sl else 9999, below, name, r_l13, r75, r78, full_mid, sl))
                if sl:
                    print(f"  *** ZERO-COST V074 -> EXACT V077 0x8a22 HIT!! {name:16s} L13={r_l13:#06x} -> V75={r75:#06x} -> V78={r78:#06x} -> V77_hub={sl['hub_dur']}f({sl['extra_frames']:+d}f, {sl['tag']}) ***")
                    if best_hit is None or sl["extra_frames"] < best_hit[0]:
                        best_hit = (sl["extra_frames"], name, r_l13, r75, r78, full_mid, sl)
                elif below < 250:
                    print(f"  near-hit (+0f V074): {name:16s} L13={r_l13:#06x}(+{(IDX[r_l13]-4424)%65114}t) -> V78={r78:#06x}(IDX={i78}, below_0x3f98={below}t)")

    print(f"\nSummary: {ok_l13}/{len(cands)} entered L13A2 ({len(seen_l13)} distinct L13 RNGs), {len(all_hits)} US_V075+V078 passes, exact V077 hits: {sum(1 for x in all_hits if x[0] < 9999)}")
    if best_hit is not None:
        ef77, name, r_l13, r75, r78, full_mid, sl = best_hit
        v74_new = list(v74[:d_end]) + full_mid + list(v74[d_end+free_len:])
        hub77_pads = [jc.GamePad(*p) for p in sl["hub_pads"]]
        pre_pads = v74_new + list(us_v75_c) + list(v78) + hub77_pads
        jc.restore_mutable(gen, g, sn_m2)
        for p in pre_pads: g.step_game(p)
        print(f"\n*** LIVE ZERO-RAM-EDIT VERIFY m2 -> L13A2 0x8a22 ***")
        print(f"  len={len(pre_pads)}f (US V74+75+78+V77hub = 2,496f, delta={len(pre_pads)-2496:+d}f!!)")
        print(f"  end: lv={s.level}A{s.area} st={s.stars} toad={bool(s.save_flags&0x02000000)} thi={s.course_stars[12]:#04x} rng={s.rng:#06x}")
        assert s.level == 13 and s.area == 2 and s.rng == 0x8A22 and s.course_stars[12] == 0x0a and (s.save_flags & 0x02000000)
        (OUT / "pre_v077_from_m2.json").write_text(json.dumps({
            "anchor": "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64",
            "anchor_frames": len(m2),
            "total_frames": len(pre_pads),
            "us_equiv_frames": 2496,
            "delta_vs_us": len(pre_pads) - 2496,
            "v74_frames": len(v74_new),
            "v74_dial": name,
            "v75_frames": len(us_v75_c),
            "v78_frames": len(v78),
            "v77_hub_frames": len(hub77_pads),
            "v77_hub_tag": sl["tag"],
            "l13a2_rng": f"{s.rng:#06x}",
            "thi_mask": f"{s.course_stars[12]:#04x}",
            "stars": s.stars,
            "pads": [[p.button, p.stick_x, p.stick_y] for p in pre_pads],
        }))
        print(f"SAVED {OUT / 'pre_v077_from_m2.json'}!!")

if __name__ == "__main__":
    main()

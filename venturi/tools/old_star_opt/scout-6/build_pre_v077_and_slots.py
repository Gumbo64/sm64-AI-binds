#!/usr/bin/env python3
"""Build:
1) v077_l6a2_slots.json: wide table of L6A2 (THI exit) -> L13A2 (0x8a22, IDX=11197)
   slots by dialing RIGHT AT us_v77_hub[243] (standing dead still in front of Huge THI painting!).
2) pre_v077_from_m2.json: live zero-RAM-edit prefix from milestone2 (117,867f, 78*)
   -> V074 (2F Toad, micro-dialed right at f=663/Huge THI room) -> US_V075 (520f) -> V078 (910f)
   -> L13A2 rng=0x8a22 (EXACT V077 entry)!
"""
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
TARGET_L13A2 = 0x8A22
TARGET_IDX = IDX[TARGET_L13A2]  # 11197

def finish_into_huge_painting(g, s, max_f=110):
    """From anywhere in front of Huge THI painting (y=1306, z~-3241), run to (-5400,-3241) and hold A (full jump!) into painting!"""
    pads = []
    jumping = False
    for f in range(max_f):
        if s.level == 13 and s.area == 2:
            return pads, True
        if s.action == 0x1300:
            g.step_game(PAD_N); pads.append(PAD_N)
            continue
        dx = -5400.0 - s.pos[0]
        dz = -3500.0 - s.pos[2]
        tyaw = math.atan2(dx, dz)
        lky = s.lakitu_yaw * (2.0 * math.pi / 65536.0)
        rel = tyaw - lky
        sx = int(round(max(-128, min(127, 127.0 * math.sin(rel)))))
        sy = int(round(max(-128, min(127, -127.0 * math.cos(rel)))))
        # Trigger full jump when z < -3120 (hold A while airborne so Mario reaches full jump height!)
        if s.pos[2] < -3120:
            if s.pos[1] <= 1307.0:
                jumping = not jumping # release 1f on ground so next frame triggers fresh jump
                btn = 0x8000 if jumping else 0
            else:
                btn = 0x8000 # HOLD A in air for full height!
        else:
            jumping = False
            btn = 0
        p = jc.GamePad(btn, sx, sy)
        g.step_game(p); pads.append(p)
    return pads, (s.level == 13 and s.area == 2)

def main():
    _, m2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, us = jc.load_m64(jc.US_M64)

    v74 = p74[len(p73):]             # 743f
    us_v75_c = us[91924+737 : 93181] # 520f
    v78 = p78[131831:-1]             # 910f
    us_v77_hub = us[94300 : 94629]   # 329f

    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in m2: g.step_game(p)
    sn_m2 = jc.dump_mutable(gen, g)

    # --- PART 1: Build V077 L6A2 -> L13A2 (0x8a22) slots right at us_v77_hub[:244] (ACT_CROUCHING!) ---
    for p in p76[130152:]: g.step_game(p)
    i0 = IDX[s.rng]
    for p in us_v77_hub[:244]: g.step_game(p)
    sn_243 = jc.dump_mutable(gen, g)
    print(f"us_v77_hub @244: act={s.action:#x} pos={[round(x,1) for x in s.pos]} yaw={s.yaw} lky={s.lakitu_yaw} drng={(IDX[s.rng]-i0)%65114}t")

    slots = {}
    def record_hub(tag, tail_after_243):
        full = list(us_v77_hub[:244]) + tail_after_243
        ticks = (IDX[s.rng] - i0) % 65114
        req = VAL[(TARGET_IDX - ticks) % 65114]
        ef = len(full) - len(us_v77_hub)
        if req not in slots or ef < slots[req]["extra_frames"]:
            slots[req] = {
                "req_l6a2_rng": f"{req:#06x}",
                "ticks": ticks,
                "hub_dur": len(full),
                "extra_frames": ef,
                "tag": tag,
                "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in full],
            }

    # Record exact US base first!
    jc.restore_mutable(gen, g, sn_243)
    for p in us_v77_hub[244:]: g.step_game(p)
    if s.level == 13 and s.area == 2:
        record_hub("base_us_329f", list(us_v77_hub[244:]))

    # 1. Crouch-wait w=1..15 + exact US backflip us_v77_hub[244:]
    for w in range(1, 15):
        jc.restore_mutable(gen, g, sn_243)
        dp = [PAD_Z]*w
        for p in dp: g.step_game(p)
        for p in us_v77_hub[244:]: g.step_game(p)
        if s.level == 13 and s.area == 2:
            record_hub(f"crouch_w{w}", dp + list(us_v77_hub[244:]))

    # 2. Release crouch (4f neutral -> ACT_IDLE), then hops / GPs / short dust runs (+Z away from painting, then run back & jump into painting)!
    jc.restore_mutable(gen, g, sn_243)
    pre_idle = []
    while s.action != 0xc400201 and len(pre_idle) < 15:
        g.step_game(PAD_N); pre_idle.append(PAD_N)
    sn_243_idle = jc.dump_mutable(gen, g)
    print(f"After {len(pre_idle)}f neutral -> ACT_IDLE: pos={[round(x,1) for x in s.pos]} act={s.action:#x}")

    # Test finish_into_huge_painting from sn_243_idle!
    fin, ok = finish_into_huge_painting(g, s)
    print(f"Direct finish from sn_243_idle: ok={ok} len={len(pre_idle)+len(fin)} drng={(IDX[s.rng]-i0)%65114}t")
    if ok:
        record_hub("idle_jump", pre_idle + fin)

    # Generate rich dust walks (+Z / +X / -X for 2..32f, optionally skid-turn back, optionally hop/GP) + finish_into_huge_painting!
    for sx, sy in [(0,-127), (90,-90), (-90,-90), (127,0), (-127,0), (60,-110), (-60,-110), (110,-60), (-110,-60)]:
        for n_run in range(2, 34, 2):
            jc.restore_mutable(gen, g, sn_243_idle)
            dp = []
            for _ in range(n_run):
                p = jc.GamePad(0, sx, sy); g.step_game(p); dp.append(p)
            # Option A: immediately run back into painting
            sn_tmp = jc.dump_mutable(gen, g)
            fin, ok = finish_into_huge_painting(g, s, max_f=130)
            if ok:
                record_hub(f"run_{sx}_{sy}_n{n_run}", pre_idle + dp + fin)
            # Option B: 1..4f neutral or jump before running back
            for j in (1, 4):
                jc.restore_mutable(gen, g, sn_tmp)
                dp2 = [PAD_A]*j
                for p in dp2: g.step_game(p)
                fin, ok = finish_into_huge_painting(g, s, max_f=130)
                if ok:
                    record_hub(f"run_{sx}_{sy}_n{n_run}_j{j}", pre_idle + dp + dp2 + fin)

    # Also hops & GPs right at sn_243_idle + finish!
    for ah in range(1, 13):
        jc.restore_mutable(gen, g, sn_243_idle)
        dp = [PAD_A]*ah
        for p in dp: g.step_game(p)
        while s.action != 0xc400201 and len(dp) < 48:
            g.step_game(PAD_N); dp.append(PAD_N)
        fin, ok = finish_into_huge_painting(g, s, max_f=120)
        if ok:
            record_hub(f"hop_a{ah}", pre_idle + dp + fin)
    for ah in (1, 4, 8):
        for gp_t in range(ah+1, ah+11):
            jc.restore_mutable(gen, g, sn_243_idle)
            dp = [PAD_A]*ah + [PAD_N]*(gp_t-ah) + [PAD_Z]
            for p in dp: g.step_game(p)
            while s.action != 0xc400201 and len(dp) < 80:
                g.step_game(PAD_N); dp.append(PAD_N)
            fin, ok = finish_into_huge_painting(g, s, max_f=120)
            if ok:
                record_hub(f"gp_a{ah}_t{gp_t}", pre_idle + dp + fin)

    slot_list = sorted(slots.values(), key=lambda x: x["extra_frames"])
    print(f"\n*** BUILT {len(slot_list)} UNIQUE V077 L6A2->L13A2 (0x8a22) SLOTS! ***")
    for sl in slot_list[:25]:
        print(f"  req={sl['req_l6a2_rng']} (IDX={IDX[int(sl['req_l6a2_rng'],16)]:5d}) ticks={sl['ticks']:3d}t extra={sl['extra_frames']:+3d}f hub={sl['hub_dur']}f tag={sl['tag']}")
    print(f"  tick range: min={min(x['ticks'] for x in slot_list)}t .. max={max(x['ticks'] for x in slot_list)}t")
    print(f"  slots <= +30f: {sum(1 for x in slot_list if x['extra_frames'] <= 30)}, <= +50f: {sum(1 for x in slot_list if x['extra_frames'] <= 50)}")

    (OUT / "v077_l6a2_slots.json").write_text(json.dumps({
        "target_l13a2_rng": f"{TARGET_L13A2:#06x}",
        "base_hub_dur": len(us_v77_hub),
        "count": len(slot_list),
        "slots": slot_list,
    }, indent=2))

    # --- PART 2: Build pre_v077_from_m2 (m2 -> V074 micro-dialed right at f=664 inside Huge THI room -> US_V075(520f) -> V078(910f) -> V077 0x8a22!) ---
    print("\n=== PART 2: Solving m2 -> V074 + US_V075(520f) + V078(910f) -> L13A2 0x8a22 ===")
    jc.restore_mutable(gen, g, sn_m2)
    for p in v74[:664]: g.step_game(p)
    sn_664 = jc.dump_mutable(gen, g)
    print(f"V074 @664: act={s.action:#x} pos={[round(x,1) for x in s.pos]} fv={s.fvel:.1f} rng={s.rng:#06x}")
    # Also test stopping from f=664 (z=-1242, fv=-2200!) by pressing A/B/Z on f=664 so Mario stops BEFORE z=-3334 inside Huge THI room!
    # Wait: also test f=663 ([-5299.6, 1306.0, 929.8])!
    jc.restore_mutable(gen, g, sn_m2)
    for p in v74[:663]: g.step_game(p)
    sn_663 = jc.dump_mutable(gen, g)

    best_full = None
    seen_l13 = set()
    # From f=664 ([-5541, 1306, -1242], inside the Huge THI hallway!), test 1-frame A/Z/B/stick brake -> walk/hop -> finish_into_huge_painting!
    for f_cut, sn_cut in [(663, sn_663), (664, sn_664)]:
        for btn in (0, 0x8000, 0x2000, 0x4000):
            for sx in (-127, -64, 0, 64, 127):
                for sy in (-127, -64, 0, 64, 127):
                    jc.restore_mutable(gen, g, sn_cut)
                    p1 = jc.GamePad(btn, sx, sy)
                    g.step_game(p1)
                    if s.level == 13:
                        dp = [p1]
                    elif s.action == 0x1300:
                        dp = [p1]
                        while s.level == 6 and len(dp) < 90:
                            g.step_game(PAD_N); dp.append(PAD_N)
                        if s.level != 13 or s.area != 2: continue
                    elif s.level == 6 and s.pos[0] < -4500 and s.pos[2] < -200:
                        fin, ok = finish_into_huge_painting(g, s, max_f=140)
                        if not ok: continue
                        dp = [p1] + fin
                    else:
                        continue
                    r_l13 = s.rng
                    if r_l13 in seen_l13: continue
                    seen_l13.add(r_l13)
                    v74_pads = list(v74[:f_cut]) + dp
                    for p in us_v75_c: g.step_game(p)
                    if s.level == 6 and s.area == 2 and s.course_stars[12] == 0x02:
                        r75 = s.rng
                        for p in v78: g.step_game(p)
                        if s.level == 6 and s.area == 2 and s.course_stars[12] == 0x0a:
                            r78 = s.rng; i78 = IDX[r78]
                            hit_slot = slots.get(r78)
                            ef74 = len(v74_pads) - len(v74)
                            if hit_slot:
                                tot_extra = ef74 + hit_slot["extra_frames"]
                                print(f"  *** EXACT FULL PRE-V077 HIT!! cut={f_cut} ({btn:#x},{sx},{sy}) V74={len(v74_pads)}f({ef74:+d}f) -> V75(520f) -> V78(910f) -> ex={r78:#06x} -> V77_hub={hit_slot['hub_dur']}f({hit_slot['extra_frames']:+d}f, {hit_slot['tag']}) => L13A2=0x8a22 TOTAL_EXTRA={tot_extra:+d}f!! ***")
                                if best_full is None or tot_extra < best_full[0]:
                                    best_full = (tot_extra, v74_pads, hit_slot, r_l13, r75, r78)
                            else:
                                below = (11085 - i78) % 65114
                                if below < 300:
                                    print(f"  near hit: cut={f_cut} ({btn:#x},{sx},{sy}) ef74={ef74:+d}f L13={r_l13:#06x} V78_ex={r78:#06x} (below_0x3f98={below}t)")
    print(f"V074 f=663/664 tested {len(seen_l13)} distinct L13 RNGs!")

    if best_full is not None:
        tot_extra, v74_pads, hit_slot, r_l13, r75, r78 = best_full
        # Independently verify full live chain from milestone2 -> L13A2 0x8a22!
        jc.restore_mutable(gen, g, sn_m2)
        hub77_pads = [jc.GamePad(*p) for p in hit_slot["hub_pads"]]
        pre_pads = v74_pads + list(us_v75_c) + list(v78) + hub77_pads
        for p in pre_pads: g.step_game(p)
        print(f"\n*** LIVE ZERO-RAM-EDIT VERIFY m2 -> L13A2 0x8a22 ***")
        print(f"  len={len(pre_pads)}f (US V74+75+78+V77hub = 1257+910+329 = 2496f, delta={len(pre_pads)-2496:+d}f!!)")
        print(f"  end: lv={s.level}A{s.area} st={s.stars} toad={bool(s.save_flags&0x02000000)} thi={s.course_stars[12]:#04x} rng={s.rng:#06x} (target 0x8a22!)")
        assert s.level == 13 and s.area == 2 and s.rng == 0x8A22 and s.course_stars[12] == 0x0a and (s.save_flags & 0x02000000)
        (OUT / "pre_v077_from_m2.json").write_text(json.dumps({
            "anchor": "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64",
            "anchor_frames": len(m2),
            "total_frames": len(pre_pads),
            "us_equiv_frames": 2496,
            "delta_vs_us": len(pre_pads) - 2496,
            "v74_frames": len(v74_pads),
            "v75_frames": len(us_v75_c),
            "v78_frames": len(v78),
            "v77_hub_frames": len(hub77_pads),
            "v77_hub_tag": hit_slot["tag"],
            "l13a2_rng": f"{s.rng:#06x}",
            "thi_mask": f"{s.course_stars[12]:#04x}",
            "stars": s.stars,
            "pads": [[p.button, p.stick_x, p.stick_y] for p in pre_pads],
        }))
        print(f"Saved {OUT / 'pre_v077_from_m2.json'}!!")

if __name__ == "__main__":
    main()

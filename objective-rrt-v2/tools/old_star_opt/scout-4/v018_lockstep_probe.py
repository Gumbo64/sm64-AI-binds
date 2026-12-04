#!/usr/bin/env python3
"""Inspect V018 BoB:S1 Lockstep from chain/v017.m64 up to post-DIALOG_017 on JP ROM."""
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
V017_M64 = os.path.join(OBRRT, "tools/jp_port/chain/v017.m64")

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, v17_pads = C.load_m64(V017_M64)

    g_us = us_gen.create_game()
    for f in range(22111):
        g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game()
    for p in v17_pads:
        g_jp.step_game(p)

    su = C.FastState(g_us, C.US)
    sj = C.FastState(g_jp, C.JP)
    print(f"START v017: US f=22111 L{su.level}A{su.area} stars={su.stars} pos={[round(x,1) for x in su.pos]}")
    print(f"START v017: JP f={len(v17_pads)} L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} rng={hex(sj.rng)}")

    # Step LockstepSession from u=22111..22810 (just past DIALOG_017)
    jp_seg = []
    sess = C.LockstepSession(g_us, 22111, g_jp, us_pads, jp_pads_out=jp_seg, prev_jp_btn=v17_pads[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 22800:
        sess.step_once()
    print(f"Lockstep u=22111..{sess.u_idx}: jp_len={len(jp_seg)} (us_len={sess.u_idx-22111}, diff={len(jp_seg)-(sess.u_idx-22111):+d})")
    print(f"  US end: L{su.level}A{su.area} act={hex(su.action)} pos={[round(x,1) for x in su.pos]} fv={su.fvel:.1f} dlg={su.dialog}")
    print(f"  JP end: L{sj.level}A{sj.area} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]} fv={sj.fvel:.1f} dlg={sj.dialog}")
    print(f"  dialogs_synced={sess.dialogs_synced}")

    # Replay step-by-step around DIALOG_017 to find exact first controllable frame post-DIALOG_017 on JP
    g_jp2 = jp_gen.create_game()
    for p in v17_pads:
        g_jp2.step_game(p)
    sj2 = C.FastState(g_jp2, C.JP)
    txt = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]
    seen_dlg17 = False
    post_dlg_f = None
    for idx, p in enumerate(jp_seg):
        g_jp2.step_game(p)
        if sj2.dialog == 17:
            seen_dlg17 = True
        kbb = None
        for i in range(240):
            b = pool + i * 0x260
            if C.read_i16(sj2.base, b + 0x74) and C.read_u32(sj2.base, b + 0x20C) == kbb_bhv:
                kbb = (C.read_i32(sj2.base, b + 332), round(C.read_f32(sj2.base, b + 0xA0), 1), round(C.read_f32(sj2.base, b + 0xA8), 1), C.read_i16(sj2.base, b + 0xD4))
                break
        if seen_dlg17 and (sj2.action != 0x20001306) and (sj2.dialog < 0) and post_dlg_f is None:
            post_dlg_f = idx + 1
            print(f"\n>>> JP FIRST POST-DIALOG_017 FRAME: seg_idx={post_dlg_f} (total_jp={len(v17_pads)+post_dlg_f}, vs US 22792-22111=681 -> delta={post_dlg_f - 681:+d}f!)")
            print(f"    JP pos={[round(x,2) for x in sj2.pos]} fv={sj2.fvel:.1f} yaw={sj2.yaw} cam={sj2.lakitu_yaw} act={hex(sj2.action)} KBB={kbb}")
            out_p = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")
            C.save_m64(out_p, jp_hdr, list(v17_pads) + list(jp_seg[:post_dlg_f]))
            print(f"    Saved prefix: {out_p} ({len(v17_pads)+post_dlg_f}f)")
            break

    # Also check what happens if we just continue Lockstep to u=23406!
    while sess.u_idx < 23406 and len(jp_seg) < 2000:
        sess.step_once()
    print(f"\nFull Lockstep u=22111..{sess.u_idx}: jp_len={len(jp_seg)} (diff={len(jp_seg)-(sess.u_idx-22111):+d})")
    print(f"  JP end: L{sj.level}A{sj.area} stars={sj.stars} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]} dlg={sj.dialog}")
    print(f"  US end: L{su.level}A{su.area} stars={su.stars} act={hex(su.action)} pos={[round(x,1) for x in su.pos]} dlg={su.dialog}")

if __name__ == "__main__":
    main()

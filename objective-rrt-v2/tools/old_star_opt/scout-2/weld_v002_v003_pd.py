#!/usr/bin/env python3
"""Fix V003 roof-edge clearance (score k=414 post-step against REF k=414 (-1043.0, 3448.7, -675.6) with y<3465 & held=1!)
Tests v2fast_2590 (0f wait!) + fastL6_idle w=0..8 + origL6_idle w=0..8 -> FULL V002+V003 CLEAR!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def get_cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(jc.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def main():
    hdr, v2fast = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    addr_h = jc.JP["gMarioStates"] + 0x7C

    rg = gen.create_game(); sr = jc.FastState(rg, jc.JP)
    for p in w23[:6824]: rg.step_game(p)
    tp = list(w23[6824:])
    ref_pre_pos = []; ref_pre_vel = []; ref_pre_cy = []; ref_post_pos = []
    for p in tp:
        ref_pre_pos.append(sr.pos); ref_pre_vel.append(sr.vel); ref_pre_cy.append(get_cam_yaw(rg))
        rg.step_game(p)
        ref_post_pos.append(sr.pos)
    print(f"REF k=414 post: {ref_post_pos[414]}  k=420 post: {ref_post_pos[420]}")

    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    bases = [("v2fast_2590", list(v2fast))]
    for bname, pref in [("fastL6_idle", list(v2fast[:4424]) + list(w23[4433:6653])), ("origL6_idle", list(w23[:6653]))]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        for w in range(0, 8):
            jc.restore_mutable(gen, gb, snb)
            tail = []
            for _ in range(w): p = make_pad(0,0,0); tail.append(p); gb.step_game(p)
            for _ in range(12):
                p = make_pad(0,-118,47); tail.append(p); gb.step_game(p)
                if sb.stars == 4: break
            for t in range(140):
                p = make_pad(0x8000 if t%2==0 else 0, 0, 0); tail.append(p); gb.step_game(p)
                if sb.stars==4 and sb.level==6 and sb.area==1 and sb.action==0x1926 and sb.action_timer==1: break
            if sb.stars==4 and sb.level==6 and sb.area==1:
                bases.append((f"{bname}_w{w}", pref + tail))

    hits = []
    for bname, v2pads in bases:
        v2_dur = len(v2pads) - 4171
        g = gen.create_game(); s = jc.FastState(g, jc.JP)
        for p in v2pads: g.step_game(p)
        for p in tp[:396]: g.step_game(p)
        sn396 = jc.dump_mutable(gen, g)

        # Sweep pre-dive stick (k=397..402) + dive-air stick (k=403..412) so Mario grabs Baby Penguin AND lands on the slope at k=414 (y<3468, act=0x00840452)!
        cands415 = []
        for dsx in range(-45, 50, 15):
            for dsy in range(-45, 50, 15):
                for air_dsx, air_dsy in [(0, 0), (35, 0), (35, 25), (0, 35), (45, -15)]:
                    jc.restore_mutable(gen, g, sn396)
                    mod0 = []
                    for k in range(396, 415):
                        o = tp[k]
                        if 397 <= k <= 402:
                            p = make_pad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy)))
                        elif 403 <= k <= 412:
                            p = make_pad(o.button, max(-127,min(127,o.stick_x+air_dsx)), max(-127,min(127,o.stick_y+air_dsy)))
                        else:
                            p = o
                        mod0.append(p); g.step_game(p)
                    if struct.unpack("<I", g.read_memory(addr_h, 4))[0] == 0:
                        continue
                    if s.pos[1] >= 3470.0 or s.action != 0x00840452:
                        continue
                    dp = math.hypot(s.pos[0]-ref_post_pos[414][0], s.pos[2]-ref_post_pos[414][2]) + abs(s.pos[1]-ref_post_pos[414][1])
                    cands415.append((dp, dsx, dsy, air_dsx, air_dsy, mod0, jc.dump_mutable(gen, g)))
        if not cands415:
            print(f"  [{bname:16s}] V002={v2_dur}f: 0 slope-slide clears at k=414", flush=True)
            continue
        cands415.sort(key=lambda x: x[0])
        found = False
        for dp414, dsx, dsy, adx, ady, mod0, sn415 in cands415[:8]:
            for kp, kd, cap, pd_end in [(0.0, 0.0, 0.0, 415), (0.8, 0.15, 45.0, 560), (1.4, 0.25, 75.0, 580), (2.2, 0.3, 100.0, 580)]:
                jc.restore_mutable(gen, g, sn415)
                mod1 = []
                clr = False; used = 415
                for k in range(415, len(tp)):
                    o = tp[k]; p = o
                    if k < pd_end and cap > 0 and s.time_stop == 0 and (o.stick_x != 0 or o.stick_y != 0):
                        cy = get_cam_yaw(g)
                        d_cam = ((ref_pre_cy[k] - cy + 0x8000) & 0xFFFF) - 0x8000
                        jp_p = jc.turned_pad(o, d_cam) if abs(d_cam) >= 16 else o
                        ex = (ref_pre_pos[k][0] - s.pos[0]) + kd * (ref_pre_vel[k][0] - s.vel[0])
                        ez = (ref_pre_pos[k][2] - s.pos[2]) + kd * (ref_pre_vel[k][2] - s.vel[2])
                        em = math.hypot(ex, ez)
                        if 0.5 < em < 400.0:
                            a = math.atan2(ex, ez) - cy * (2.0 * math.pi / 65536.0)
                            c = min(cap, kp * em)
                            nsx = max(-127, min(127, int(round(jp_p.stick_x + c * math.sin(a)))))
                            nsy = max(-127, min(127, int(round(jp_p.stick_y - c * math.cos(a)))))
                            p = make_pad(jp_p.button, nsx, nsy)
                        else:
                            p = jp_p
                    mod1.append(p); g.step_game(p); used = k + 1
                    if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                        clr = True; break
                if clr:
                    v3_dur = used
                    comb = v2_dur + v3_dur
                    print(f"  *** JACKPOT!! [{bname:16s}] dp414={dp414:4.1f} d=({dsx:+d},{dsy:+d}) air=({adx},{ady}) pd=({kp},{cap}) -> V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) exit=0x{s.rng:04x} ***", flush=True)
                    hits.append((comb, v2_dur, v3_dur, s.rng, bname, v2pads + tp[:396] + mod0 + mod1))
                    found = True; break
            if found: break
        if not found:
            print(f"  [{bname:16s}] V002={v2_dur}f: {len(cands415)} slope clears (best dp414={cands415[0][0]:.1f}), no full clear", flush=True)

    print(f"\nTOTAL FULL CLEARS: {len(hits)}")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits[:10]:
            print(f"  TOP: comb={h[0]}f ({h[0]-3454:+d}f vs US, SAVED {3572-h[0]}f!) V002={h[1]} V003={h[2]} exit=0x{h[3]:04x} [{h[4]}]")
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, hits[0][5])
        print(f"SAVED FASTEST: {out_p} len={len(hits[0][5])} comb={hits[0][0]}f")
        gt_hits = [h for h in hits if h[4].startswith("origL6")]
        if gt_hits:
            out_gt = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64"
            jc.save_m64(out_gt, hdr, gt_hits[0][5])
            print(f"SAVED GT10: {out_gt} len={len(gt_hits[0][5])} comb={gt_hits[0][0]}f")

if __name__ == "__main__":
    main()

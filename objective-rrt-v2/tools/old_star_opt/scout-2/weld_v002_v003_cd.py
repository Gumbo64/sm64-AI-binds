#!/usr/bin/env python3
"""Coordinate-descent on k=397..422 (25 frames!) to grab Baby Penguin AND lock onto REF w23 k=422 (pos+vel+act=0x00840452+h=1)
-> replays tp[422:] VERBATIM to Star 5 on v2fast_2590 (0f wait! V002=2590f) AND origL6_idle (10/10 GT)!"""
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
    ref_pre_pos = []; ref_pre_vel = []; ref_pre_cy = []; ref_post_pos = []; ref_post_vel = []; ref_post_act = []
    for p in tp:
        ref_pre_pos.append(sr.pos); ref_pre_vel.append(sr.vel); ref_pre_cy.append(get_cam_yaw(rg))
        rg.step_game(p)
        ref_post_pos.append(sr.pos); ref_post_vel.append(sr.vel); ref_post_act.append(sr.action)
    K_LOCK = 424
    print(f"REF k={K_LOCK}: pos={ref_post_pos[K_LOCK]} vel={ref_post_vel[K_LOCK]} act=0x{ref_post_act[K_LOCK]:08x}")

    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    # Build base list: v2fast_2590 (+0f!) + origL6_idle w=0,4,7 (10/10 GT!) + fastL6_idle w=0,1,4
    bases = [("v2fast_2590", list(v2fast))]
    for bname, pref, ws in [
        ("origL6_idle", list(w23[:6653]), [0, 1, 2, 4, 7]),
        ("fastL6_idle", list(v2fast[:4424]) + list(w23[4433:6653]), [0, 1, 4, 6]),
    ]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        for w in ws:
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

    def eval_window(sn394, win_pads):
        jc.restore_mutable(gen, g, sn394)
        for p in win_pads: g.step_game(p)
        held = struct.unpack("<I", g.read_memory(addr_h, 4))[0] != 0
        if not held: return 1e9
        p = s.pos; v = s.vel
        rp = ref_post_pos[K_LOCK]; rv = ref_post_vel[K_LOCK]
        pen = 0.0
        if s.action != ref_post_act[K_LOCK]: pen += 500.0
        if p[1] > 3200.0: pen += 300.0
        return math.hypot(p[0]-rp[0], p[2]-rp[2]) + 1.5*abs(p[1]-rp[1]) + 4.0*math.hypot(v[0]-rv[0], v[2]-rv[2]) + pen

    def test_full(sn394, win_pads):
        # Try pure tp[K_LOCK+1:] AND 3 gentle PD configs on K_LOCK+1..580!
        for kp, kd, cap in [(0.0, 0.0, 0.0), (0.8, 0.15, 40.0), (1.5, 0.25, 80.0), (2.5, 0.35, 110.0)]:
            jc.restore_mutable(gen, g, sn394)
            for p in win_pads: g.step_game(p)
            tail_pads = []
            for k in range(K_LOCK + 1, len(tp)):
                o = tp[k]; p = o
                if k < 585 and cap > 0 and s.time_stop == 0 and (o.stick_x != 0 or o.stick_y != 0):
                    cy = get_cam_yaw(g)
                    d_cam = ((ref_pre_cy[k] - cy + 0x8000) & 0xFFFF) - 0x8000
                    jp_p = jc.turned_pad(o, d_cam) if abs(d_cam) >= 16 else o
                    ex = (ref_pre_pos[k][0] - s.pos[0]) + kd * (ref_pre_vel[k][0] - s.vel[0])
                    ez = (ref_pre_pos[k][2] - s.pos[2]) + kd * (ref_pre_vel[k][2] - s.vel[2])
                    em = math.hypot(ex, ez)
                    if 0.5 < em < 500.0:
                        a = math.atan2(ex, ez) - cy * (2.0 * math.pi / 65536.0)
                        c = min(cap, kp * em)
                        nsx = max(-127, min(127, int(round(jp_p.stick_x + c * math.sin(a)))))
                        nsy = max(-127, min(127, int(round(jp_p.stick_y - c * math.cos(a)))))
                        p = make_pad(jp_p.button, nsx, nsy)
                    else:
                        p = jp_p
                tail_pads.append(p); g.step_game(p)
                if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                    return True, K_LOCK + 1 + len(tail_pads), s.rng, tail_pads, (kp, cap)
        return False, 0, 0, None, None

    hits = []
    for bname, v2pads in bases:
        v2_dur = len(v2pads) - 4171
        g = gen.create_game(); s = jc.FastState(g, jc.JP)
        for p in v2pads: g.step_game(p)
        for p in tp[:394]: g.step_game(p)
        sn394 = jc.dump_mutable(gen, g)

        # Stage 1: Coarse seed over k=394..K_LOCK (grab Baby Penguin + best score at K_LOCK!)
        best_sc = 1e9; best_win = None
        for dsx in range(-60, 65, 20):
            for dsy in range(-60, 65, 20):
                for adx, ady in [(0,0),(40,0),(40,40),(0,40),(-40,40),(40,-40),(0,-40)]:
                    win = []
                    for k in range(394, K_LOCK + 1):
                        o = tp[k]
                        if 395 <= k <= 402:
                            win.append(make_pad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy))))
                        elif 403 <= k <= 415:
                            win.append(make_pad(o.button, max(-127,min(127,o.stick_x+adx)), max(-127,min(127,o.stick_y+ady))))
                        else:
                            win.append(o)
                    sc = eval_window(sn394, win)
                    if sc < best_sc:
                        best_sc = sc; best_win = win
        if best_win is None or best_sc > 1e8:
            print(f"  [{bname:16s}] no grab seed", flush=True)
            continue

        # Stage 2: Fast coordinate descent on k=395..K_LOCK (3 passes: step 32, 12, 4)!
        cur = list(best_win); cur_sc = best_sc
        for step in (32, 12, 4):
            for idx in range(len(cur)):
                o = cur[idx]
                best_p = o
                for ddx, ddy in [(step,0),(-step,0),(0,step),(0,-step),(step,step),(-step,-step),(step,-step),(-step,step)]:
                    cand = make_pad(o.button, max(-127,min(127,o.stick_x+ddx)), max(-127,min(127,o.stick_y+ddy)))
                    cur[idx] = cand
                    sc = eval_window(sn394, cur)
                    if sc < cur_sc:
                        cur_sc = sc; best_p = cand
                cur[idx] = best_p
            if cur_sc < 12.0:
                break

        ok, v3_dur, erng, tail_pads, pdcfg = test_full(sn394, cur)
        if ok:
            comb = v2_dur + v3_dur
            print(f"  *** JACKPOT!! [{bname:16s}] lock_sc={cur_sc:5.1f} pd={pdcfg} -> V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) exit=0x{erng:04x} ***", flush=True)
            hits.append((comb, v2_dur, v3_dur, erng, bname, v2pads + tp[:394] + cur + tail_pads))
            if bname == "v2fast_2590" or len(hits) >= 4:
                pass
        else:
            print(f"  [{bname:16s}] lock_sc={cur_sc:5.1f} (seed={best_sc:5.1f}) no full clear", flush=True)

    print(f"\nTOTAL FULL CLEARS: {len(hits)}")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits:
            print(f"  CLEAR: comb={h[0]}f ({h[0]-3454:+d}f vs US, SAVED {3572-h[0]}f!) V002={h[1]} V003={h[2]} exit=0x{h[3]:04x} [{h[4]}]")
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

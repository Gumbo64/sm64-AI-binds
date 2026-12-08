#!/usr/bin/env python3
"""Test Koopa bridge clearance (-45f!) by tweaking r=80..98 to get koopa_yaw ~ -5790
with speed storage preserved, then re-latching onto w19 itself (JP->JP LockstepSession!)
so Mario arrives at the summit at r=2040 with c=99 while Koopa arrives at r=2058 (-45f!).
"""
import math, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    t0 = time.time()
    hdr, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    J_ENT = 24372
    JP_P = jc.JP["gObjectPool"]
    FV_ADDR = jc.JP["gMarioStates"] + 0x54

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    rg = gen.create_game(); sr = jc.FastState(rg, jc.JP)

    def koopa_yaw(g): return struct.unpack("<i", g.read_memory(JP_P + 113 * 0x260 + 0xC8, 4))[0]
    def koopa_pos(g): return struct.unpack("<fff", g.read_memory(JP_P + 113 * 0x260 + 0xA0, 12))
    def mario_fv(g):  return struct.unpack("<f", g.read_memory(FV_ADDR, 4))[0]

    for p in w19[:J_ENT + 80]: jg.step_game(p)
    sn80 = jc.dump_mutable(gen, jg)

    # Run reference w19 to r=213 and record state
    for p in w19[:J_ENT + 214]: rg.step_game(p)
    sn_ref214 = jc.dump_mutable(gen, rg)
    ref_pos214 = sr.pos
    ref_fv214 = mario_fv(rg)
    print(f"w19 @ r=213 (after step 213): pos={tuple(round(v,1) for v in ref_pos214)} fv={ref_fv214:.1f} act=0x{sr.action:x} k_yaw={koopa_yaw(rg)}", flush=True)

    # First, find exact Koopa yaw window that clears the bridge!
    # Scan r=82..98 stick tweaks preserving w19 buttons (keeps camera & speed storage!)
    cands = []
    for kb in range(86, 97):
        for nb in (3, 4, 5, 6, 7):
            for dsx, dsy in ((-40,-30), (-30,-30), (-50,-30), (-40,-20), (-30,-20), (-50,-20), (-60,-30), (-25,-25), (-40,-40), (-35,-15)):
                jc.restore_mutable(gen, jg, sn80)
                seg = []
                ts_on = ts_off = None
                for r in range(80, 222):
                    wp = w19[J_ENT + r]
                    if kb <= r < kb + nb:
                        sx = max(-128, min(127, wp.stick_x + dsx))
                        sy = max(-128, min(127, wp.stick_y + dsy))
                        p = GamePad(wp.button, sx, sy)
                    else:
                        p = wp
                    jg.step_game(p); seg.append(p)
                    if ts_on is None and sj.time_stop != 0: ts_on = r
                    if ts_on is not None and ts_off is None and sj.time_stop == 0:
                        ts_off = r
                        break
                if ts_on is not None and ts_off == 213:
                    yw = koopa_yaw(jg)
                    fv = mario_fv(jg)
                    dp_w19 = math.hypot(sj.pos[0] - ref_pos214[0], sj.pos[2] - ref_pos214[2])
                    if -6150 <= yw <= -5450 and fv >= 44.0:
                        cands.append((dp_w19 + abs(yw - (-5790)) * 0.05, yw, fv, dp_w19, (kb, nb, dsx, dsy), list(seg), jc.dump_mutable(gen, jg)))

    cands.sort(key=lambda c: c[0])
    print(f"Found {len(cands)} speed-storage + bridge-clear candidates! Top 8:", flush=True)
    for c in cands[:8]:
        print(f"  score={c[0]:.1f} yw={c[1]} fv={c[2]:.1f} dp_w19={c[3]:.1f} cfg={c[4]}", flush=True)

    # Test JP->JP PD tracker onto w19 itself from r=214..2040!
    for idx, (score, yw, fv, dp_w19, cfg, seg1, sn214) in enumerate(cands[:12]):
        for pd in ((0.0, 0.0, 0.0), (0.8, 0.1, 20.0), (1.2, 0.15, 35.0), (2.0, 0.25, 55.0)):
            jc.restore_mutable(gen, jg, sn214)
            jc.restore_mutable(gen, rg, sn_ref214)
            out_pads = []
            kp, kd, cap = pd
            for k in range(2040 - 214):
                wp = w19[J_ENT + 214 + k]
                if cap > 0.0:
                    d_cam = ((sr.lakitu_yaw - sj.lakitu_yaw + 0x8000) & 0xFFFF) - 0x8000
                    jp_pad = jc.turned_pad(wp, d_cam) if abs(d_cam) >= 16 else wp
                    ex = (sr.pos[0] - sj.pos[0]) + kd * (sr.vel[0] - sj.vel[0])
                    ez = (sr.pos[2] - sj.pos[2]) + kd * (sr.vel[2] - sj.vel[2])
                    emag = math.hypot(ex, ez)
                    if 0.6 < emag < 350.0 and (wp.stick_x != 0 or wp.stick_y != 0):
                        a = math.atan2(ex, ez) - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                        corr = min(cap, kp * emag)
                        nsx = max(-127, min(127, int(round(jp_pad.stick_x + corr * math.sin(a)))))
                        nsy = max(-127, min(127, int(round(jp_pad.stick_y - corr * math.cos(a)))))
                        jp_pad = GamePad(jp_pad.button, nsx, nsy)
                else:
                    jp_pad = wp
                rg.step_game(wp)
                jg.step_game(jp_pad); out_pads.append(jp_pad)
                if k == 540:
                    pk = koopa_pos(jg)
                    if pk[2] > 1600: break
            if len(out_pads) < 2040 - 214:
                continue
            pk = koopa_pos(jg)
            dp_end = math.hypot(sj.pos[0] - 2767.6, sj.pos[2] - (-4357.6))
            print(f"  [#{idx} cfg={cfg} yw={yw} pd={pd}] @r=2040: c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dp_end={dp_end:.1f} KOOPA=({pk[0]:.1f},{pk[1]:.1f},{pk[2]:.1f})", flush=True)
            if sj.coins == 99 and sj.pos[1] > 4200 and pk[1] > 4000:
                full = list(w19[:J_ENT + 80]) + seg1 + out_pads
                jc.save_m64(f"{WORK}/seed_v019_fast_koopa_r2040.m64", hdr, full)
                print(f"  *** JACKPOT!! SAVED {WORK}/seed_v019_fast_koopa_r2040.m64 len={len(full)} in {time.time()-t0:.1f}s ***", flush=True)
                # Step 40 more frames to verify exact Koopa arrival & earliest talk frame!
                for dk in range(40):
                    jg.step_game(GamePad(0, 0, 0))
                    pk2 = koopa_pos(jg)
                    k_act = struct.unpack("<i", jg.read_memory(JP_P + 113 * 0x260 + 0x14C, 4))[0]
                    if dk in (0, 10, 15, 18, 20, 22, 25, 30, 35):
                        print(f"    r={2040+dk+1}: koopa=({pk2[0]:.1f},{pk2[1]:.1f},{pk2[2]:.1f}) oAction={k_act}", flush=True)
                return

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()

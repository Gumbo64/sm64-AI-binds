#!/usr/bin/env python3
"""Test grafting v023_opt_v2's own 2F east-wall climb onto r=1643 (Hit #3 -> 32f Boo death flight -> 2F before ts=74!)."""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def pad_yaw(cy, ty, btn=0, mag=127):
    rel = (ty - cy) * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel); m = max(abs(sx), abs(sy), 1e-9)
    return GamePad(btn, max(-127,min(127,int(round(sx/m*mag)))), max(-127,min(127,int(round(sy/m*mag)))))

def pad_toward(sj, tx, tz, btn=0, mag=127):
    ty = math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi
    return pad_yaw(sj.lakitu_yaw, ty, btn, mag)

def main():
    hdr_v2, p_v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64")
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    V23_0 = 42373

    # Replay v023_opt_v2 to r=1596 (right after Hit #2 @ r=1594!)
    for pad in p_v2[:V23_0 + 1596]: jg.step_game(pad)
    sn_1596 = jc.dump_mutable(gen_j, jg)
    # Also record v023_opt_v2's camera yaw during r=1784..1865 so we can rotate its climb pads cleanly!
    jg2 = gen_j.create_game(); sj2 = jc.FastState(jg2, jc.JP)
    for pad in p_v2[:V23_0 + 1780]: jg2.step_game(pad)
    climb_ref = []
    for r in range(1780, 1875):
        climb_ref.append((sj2.lakitu_yaw, p_v2[V23_0 + r], sj2.pos, sj2.action))
        jg2.step_game(p_v2[V23_0 + r])

    # From r=1596 (M=(945, 0, 1118), Boo bouncing south to (936, 45, 1916), oa=1 @ r=1643):
    # We have 47 frames (r=1596..1643) to position Mario at (1068..1220, 0, 1650..1800) facing NE toward (1998, 939)!
    # At r=1643..1645: dive / slide-kick NE -> hits Boo80 (d < 317u) -> Boo80 bounces AWAY from south wall?
    # Wait: if Mario is NORTH-EAST of Boo (936, 1916), e.g. at (1150, 1720), Boo bounces SOUTH-WEST into wall!
    # To make Boo bounce NORTH-WEST (32f flight!), Mario MUST hit Boo while facing NORTH/WEST or from SOUTH-EAST!
    # WAIT: earlier we saw at r=1644, Boo is at (936, 45, 1916) and south wall is at z=1998 (only 82u south!).
    # So if Mario stands at (1180, 0, 1960) (SOUTH-EAST of Boo (936, 1916)!) and dives/jumps NORTH-EAST at r=1643:
    # Let us check BOTH: how many frames until ts=74 when Mario hits Boo from (1180, 1960) vs (1068, 1702)!
    for sx_t, sz_t, btn_h3 in [
        (1150, 1970, 0x4000),
        (1100, 1970, 0x4000),
        (1200, 1950, 0x4000),
        (1068, 1702, 0x4000),
        (1068, 1702, 0x8000),
        (1220, 1880, 0x4000),
    ]:
        jc.restore_mutable(gen_j, jg, sn_1596)
        c_out = list(p_v2[:V23_0 + 1596])
        h0_r = None; ts74_r = None; st27_r = None
        for t in range(360):
            r = 1596 + t
            if r < 1642:
                if sj.action in (0x800457, 0x880456):
                    p = pad_toward(sj, sx_t, sz_t, 0x8000 if t%2==0 else 0, 127)
                else:
                    d = math.hypot(sj.pos[0]-sx_t, sj.pos[2]-sz_t)
                    p = pad_toward(sj, sx_t, sz_t, 0, 127) if d > 40 else pad_toward(sj, 1998, 939, 0, 50)
            elif r == 1642:
                p = pad_toward(sj, 1998, 939, 0, 127)
            elif r == 1643:
                p = pad_toward(sj, 1998, 939, btn_h3, 127)
            elif sj.time_stop == 74:
                if ts74_r is None: ts74_r = r; ts74_pos = tuple(round(v) for v in sj.pos)
                p = GamePad(0, 0, 0)
            else:
                # Sprint + double-jump + wall-kick off east wall (1998, 939) -> dive to star (1070, 904, 269)!
                if sj.action in (0x800457, 0x880456):
                    p = pad_toward(sj, 1998, 939, 0x8000 if t%2==0 else 0, 127)
                elif sj.pos[1] < 450 and sj.pos[0] < 1920:
                    # Run/jump toward (1998, 939)!
                    btn = 0x8000 if (sj.pos[1] < 10 and sj.pos[0] > 1100 and sj.action == 0x4000440) else 0
                    p = pad_toward(sj, 1998, 939, btn, 127)
                elif sj.action == 0x8a7:
                    p = pad_toward(sj, 1070, 269, 0x8000, 127) # wall-kick!
                elif sj.pos[1] >= 450:
                    btn = 0x8000 if (sj.action == 0x8a7) else 0
                    p = pad_toward(sj, 1070, 269, btn, 127)
                else:
                    p = pad_toward(sj, 1998, 939, 0x8000 if t%4==0 else 0, 127)
            jg.step_game(p); c_out.append(p)
            h = struct.unpack("<I", jg.read_memory(jc.JP["gObjectPool"]+80*608+388,4))[0]
            if h == 0 and h0_r is None: h0_r = r
            if sj.stars >= 27 and st27_r is None:
                st27_r = r
                for _ in range(135):
                    jg.step_game(GamePad(0, 0, 0)); c_out.append(GamePad(0, 0, 0))
                    if sj.level == 26 and sj.area == 1 and sj.action == 0x192b: break
                print(f"*** COMPLETE!! pos=({sx_t},{sz_t}) btn={hex(btn_h3)}: h0@{h0_r} ts74@{ts74_r} (flight={ts74_r-h0_r}f) ts74_pos={ts74_pos} st27@{st27_r} END={len(c_out)-V23_0}f (vs v023_opt_v2 {len(c_out)-V23_0-1979:+d}f!!) ***", flush=True)
                break
        else:
            print(f"pos=({sx_t},{sz_t}) btn={hex(btn_h3)}: h0@{h0_r} ts74@{ts74_r} flight={(ts74_r-h0_r) if (ts74_r and h0_r) else None} ts74_pos={ts74_pos if ts74_r else None} end=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) st={sj.stars}", flush=True)

if __name__ == "__main__":
    main()

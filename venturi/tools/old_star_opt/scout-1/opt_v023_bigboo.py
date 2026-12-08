#!/usr/bin/env python3
"""Optimize V023 BBH:S1 Big Boo fight (+1549..end) with fast Hit #2 (NW) + Hit #3 (ENE) + US 32f pre-cutscene wall-kick climb."""
import sys, math
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
us_gen = SM64GameGenerator.from_file(jc.US_ROM)
jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

_, us_pads = jc.load_m64(jc.US_M64)
hdr_jp, jp_v23 = jc.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')

# Record US lakitu_yaw from 30870..31156
gu = us_gen.create_game()
su = jc.FastState(gu, jc.US)
for i in range(30870):
    gu.step_game(us_pads[i])
us_lak = {}
for k in range(30870, 31157):
    us_lak[k] = su.lakitu_yaw
    gu.step_game(us_pads[k])

g = jp_gen.create_game()
s = jc.FastState(g, jc.JP)
for i in range(42375 + 1549):
    g.step_game(jp_v23[i])
snap1549 = jc.dump_mutable(jp_gen, g)

def s80():
    off = jc.JP['gObjectPool'] + 80 * jc.OBJECT_SIZE
    return (
        jc.read_i32(s.base, off + jc.OBJ_oAction),
        jc.read_i32(s.base, off + jc.OBJ_oAction + 8),
        jc.read_f32(s.base, off + jc.OBJ_oPosX),
        jc.read_f32(s.base, off + jc.OBJ_oPosY),
        jc.read_f32(s.base, off + jc.OBJ_oPosZ),
    )

def world_yaw_to(x0, z0, x1, z1):
    return int(round(math.atan2(x1 - x0, z1 - z0) * 32768.0 / math.pi))

def pad_world_dir(lak_yaw, world_yaw_u16, btn=0, mag=127):
    rel = jc.angle_diff_u16(world_yaw_u16, lak_yaw)
    a = rel * math.pi / 32768.0
    sx = int(round(mag * math.sin(a)))
    sy = int(round(-mag * math.cos(a)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))

def steer_to(target_x, target_z, n_frames, final_yaw=None, final_frames=4, allow_dive=True):
    out = []
    for t in range(n_frames):
        dx = target_x - s.pos[0]
        dz = target_z - s.pos[2]
        dist = math.hypot(dx, dz)
        if final_yaw is not None and t >= n_frames - final_frames:
            wy = final_yaw
            btn = 0x8000 if s.action == 0x880456 else 0
            mag = 127
        else:
            wy = world_yaw_to(s.pos[0], s.pos[2], target_x, target_z)
            btn = 0
            if s.action == 0x880456: # dive slide -> A rollout!
                btn = 0x8000
            elif s.fvel < -2.0 and s.action in (0x4000440, 0x4000471, 0x4000470):
                # Press A+B or B punch to instantly kill negative speed and jump/move forward!
                btn = 0x4000 if s.action == 0x4000440 else 0x8000
                if s.action != 0x4000440:
                    wy = (wy + 32768) & 0xFFFF
            elif allow_dive and dist > 260 and s.action == 0x4000440 and s.fvel > 20:
                btn = 0x4000
            elif allow_dive and dist > 350 and s.action in (0x3000880, 0x3000881) and s.fvel >= 0:
                btn = 0x4000
            mag = 127 if dist > 25 else max(30, int(dist * 4))
        p = pad_world_dir(s.lakitu_yaw, wy, btn=btn, mag=mag)
        g.step_game(p)
        out.append(p)
    return out

# Stage 2: From +1549 (m=(976, 0, 722), Big Boo lands at (949, 50, 1516), a=1 at +1586 = +37 frames!),
# sprint/dive to WEST/SOUTHWEST of Big Boo (~(640, 1580) or (680, 1650)), face NW (~ -26322, AWAY from Big Boo!),
# and slide-kick/jump-kick/dive-hit Big Boo #2 at +1587..+1590 so Big Boo #2 flies straight to ~(709, 50, 1116)!
best_h2 = None
for tx2, tz2 in [(650, 1560), (680, 1640), (720, 1680), (620, 1480), (780, 1700), (850, 1740), (1120, 1660)]:
    for wy2 in (-29000, -27000, -25000, -23000):
        for atk_mode in ('slidekick', 'punch', 'jumpkick'):
            jc.restore_mutable(jp_gen, g, snap1549); s.refresh_base()
            p2 = steer_to(tx2, tz2, 36, final_yaw=wy2, final_frames=4, allow_dive=True)
            saw_a1 = (s80()[0] == 1)
            for k in range(10):
                a, ot, bx, by, bz = s80()
                if a == 1: saw_a1 = True
                if atk_mode == 'slidekick':
                    btn = 0x2000 if k == 1 else (0x4000 if k == 2 else (0x8000 if s.action == 0x880456 else 0))
                elif atk_mode == 'jumpkick':
                    btn = 0x8000 if k == 1 else (0x4000 if k == 2 else 0)
                else:
                    btn = 0x4000 if k in (1, 3, 5) else 0
                p = pad_world_dir(s.lakitu_yaw, wy2, btn=btn, mag=127)
                g.step_game(p); p2.append(p)
                if saw_a1 and s80()[0] == 3:
                    hit2 = 1549 + len(p2)
                    sh2 = jc.dump_mutable(jp_gen, g)
                    for _ in range(49): g.step_game(GamePad(0,0,0))
                    o2 = s80()
                    d_ideal = math.hypot(o2[2] - 709, o2[4] - 1116)
                    cand = (hit2, d_ideal, list(p2), sh2, (o2[2], o2[4]), (tx2, tz2, wy2, atk_mode))
                    if best_h2 is None or (cand[1] < 220 and (best_h2[1] >= 220 or (cand[0], cand[1]) < (best_h2[0], best_h2[1]))) or (best_h2[1] >= 220 and cand[1] < best_h2[1]):
                        best_h2 = cand
                    break

if best_h2 is None:
    print('Stage 2 NONE! Debug positions at t=36:')
    for tx2, tz2 in [(650, 1560), (680, 1640), (850, 1740)]:
        jc.restore_mutable(jp_gen, g, snap1549); s.refresh_base()
        steer_to(tx2, tz2, 36, allow_dive=True)
        print(f'  target=({tx2},{tz2}) -> m=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) fv={s.fvel:.1f} act={hex(s.action)} s80={s80()}')
    sys.exit(0)

h2_rel, d_ideal, pads_h2, snap_h2, (bx2, bz2), cfg2 = best_h2
print(f'Stage 2 (+{h2_rel}): s80_land2=({bx2:.1f}, {bz2:.1f}) d_ideal={d_ideal:.1f} cfg2={cfg2}')

# Stage 3: During 49f invuln after Hit #2, park Mario at US's exact Hit #3 launch pad (867, 0, 884) (or offset from bx2,bz2)
# facing +21014 (east-northeast toward wall x=1588, z=516), then replay US 30879..31156 (32f pre-cutscene wall-kick climb + star grab!)
best_h3 = None
for tx3 in (840, 875, 910, 945, int(bx2 + 180)):
    for tz3 in (820, 865, 910, int(bz2 - 220)):
        for n_steer in (46, 47, 48):
            wy3 = 21014
            jc.restore_mutable(jp_gen, g, snap_h2); s.refresh_base()
            # Approach from slightly behind (tx3 - 240, tz3 + 115) so Mario is running at full speed facing 21014!
            p3_pre = steer_to(tx3 - 240, tz3 + 115, 34, allow_dive=True)
            p3_pre += steer_to(tx3, tz3, n_steer - 34, final_yaw=wy3, final_frames=4, allow_dive=False)
            snap_pre3 = jc.dump_mutable(jp_gen, g)
            for k_us0 in (30878, 30879, 30880):
                jc.restore_mutable(jp_gen, g, snap_pre3); s.refresh_base()
                p3 = list(p3_pre)
                saw_a1 = (s80()[0] == 1)
                hit3 = None
                freeze_info = None
                star_rel = None
                for k in range(k_us0, 31156):
                    if s80()[0] == 1: saw_a1 = True
                    d = jc.angle_diff_u16(us_lak[k], s.lakitu_yaw)
                    p = jc.turned_pad(us_pads[k], d) if abs(d) >= 16 else us_pads[k]
                    g.step_game(p); p3.append(p)
                    if saw_a1 and hit3 is None and s80()[0] == 3:
                        hit3 = h2_rel + len(p3)
                    if freeze_info is None and (s.time_stop & 0x48):
                        freeze_info = (round(s.pos[0],0), round(s.pos[1],0), round(s.pos[2],0), h2_rel + len(p3))
                    if s.stars >= 27 and star_rel is None:
                        star_rel = h2_rel + len(p3)
                    if s.level == 26 and s.stars >= 27 and s.action == 0x1926:
                        break
                for _ in range(35):
                    if s.level == 26 and s.stars >= 27 and s.action == 0x1926:
                        break
                    p = GamePad(0,0,0); g.step_game(p); p3.append(p)
                ok = (s.level == 26 and s.stars >= 27 and s.action == 0x1926)
                if ok:
                    dur = h2_rel + len(p3)
                    if best_h3 is None or dur < best_h3[0]:
                        best_h3 = (dur, star_rel, hit3, freeze_info, (tx3, tz3, n_steer, k_us0), list(p3))
                        print(f'  WIN! dur={dur} star={star_rel} hit3={hit3} freeze={freeze_info} cfg={(tx3,tz3,n_steer,k_us0)}')
                elif freeze_info and freeze_info[1] > 500:
                    print(f'  HIGH FREEZE! hit3={hit3} freeze={freeze_info} end=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) st={s.stars} cfg={(tx3,tz3,n_steer,k_us0)}')

if best_h3:
    dur, star_rel, hit3, freeze_info, cfg, pads_h3 = best_h3
    out_pads = list(jp_v23[:42375+1549]) + pads_h2 + pads_h3
    out_path = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    jc.save_m64(out_path, hdr_jp, out_pads)
    print(f'SAVED {out_path}: len={len(out_pads)} dur={len(out_pads)-42375} (-{1997-(len(out_pads)-42375)}f vs v023_opt!) star={star_rel}')
else:
    print('No direct win yet')

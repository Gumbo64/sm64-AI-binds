#!/usr/bin/env python3
"""1) List closest remaining coins/enemies in HMC at 77867f; 2) Test real Basement 6.3 RNG tweaks for 98..100c at rel=2340!"""
import ctypes, json, math, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, seed_pads = C.load_m64(os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64"))
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))
    _, us_pads = C.load_m64(C.US_M64)

    # 1. Inspect coin objects remaining in HMC at 77867f using sm64_binds / core?
    # Let's check what coin clusters exist in HMC from levels.json and compare with where Mario went!
    lvls = json.load(open(os.path.join(OBRRT_ROOT, "oss2/tools/analysis/levels.json")))
    hmc = next(l for l in lvls["levels"] if l["id"] == 7)
    mpos = (6123.0, 0.0, 4979.0)
    coin_objs = []
    for o in hmc["areas"][0]["objects"]:
        bhv = str(o.get("bhv", ""))
        if any(k in bhv for k in ["Coin", "Scuttlebug", "Swoop", "Snufit", "MrI", "Goomba", "Box", "Bat"]):
            p = o["pos"]
            d = math.sqrt((p[0]-mpos[0])**2 + (p[1]-mpos[1])**2 + (p[2]-mpos[2])**2)
            if d < 5000:
                coin_objs.append((d, bhv, p))
    coin_objs.sort()
    print(f"=== Static HMC coin/enemy objects within 5000u of (6123,0,4979) ({len(coin_objs)} total) ===", flush=True)
    for d, bhv, p in coin_objs[:25]:
        print(f"  d={d:6.0f} {bhv:28s} pos={p}", flush=True)

    # 2. Check REAL continuous Basement 6.3 RNG variations (waiting 0..10f or moving/jumping before HMC pool)
    # Wait: in Basement 6.3, f=75203..75395 has ZERO RNG advance when idle, EXCEPT walking/turning/jumping spawns dust!
    # Let's test 20 tiny Basement 6.3 movement tweaks at f=75365..75395 -> enter HMC -> run nudge1294 Lockstep to rel=2340!
    # First check how fast we can scan 50 random RNG values for coins at rel=2340 (to see max achievable coins!)
    import random
    def save_snap(game):
        ro = game.read_only
        total = game.memory.data_len(game.store)
        base = int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)
        sl = ro.start if ro.stop > ro.start else 0
        hs = ro.stop if ro.stop > ro.start else 0
        return (ctypes.string_at(base, sl) if sl else b"", ctypes.string_at(base + hs, total - hs), hs)
    def load_snap(game, snap):
        s, h, hs = snap
        base = int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)
        if s: ctypes.memmove(base, s, len(s))
        if h: ctypes.memmove(base + hs, h, len(h))
    def wu16(b, a, v): ctypes.c_uint16.from_address(b + a).value = v & 0xFFFF

    u_sync, j_sync = 55083, 75513
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:u_sync]: gu.step_game(p)
    us_ss = save_snap(gu)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads42[:j_sync]: gj.step_game(p)
    jp_ss = save_snap(gj)

    rng = random.Random(7)
    dist_c = {}
    best_seeds = []
    for k in range(60):
        seed = rng.randrange(0, 65536)
        load_snap(gu, us_ss); load_snap(gj, jp_ss)
        wu16(sj.base, C.JP["gRandomSeed16"], seed)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < u_sync + 2345:
            if sess.u_idx - u_sync == 1294:
                u_pad = us_pads[sess.u_idx]
                gu.step_game(u_pad); sess.u_idx += 1
                gj.step_game(GamePad(u_pad.button, u_pad.stick_x - 4, u_pad.stick_y - 4))
            else:
                sess.step_once()
        c = sj.coins
        rc = sj.red_coins
        dist_c[c] = dist_c.get(c, 0) + 1
        if c >= 98 and rc == 8:
            best_seeds.append((hex(seed), c, rc, sj.stars))
    print(f"\n=== 60 random RNGs @ rel=2345 (jp_gt unchanged!): coin_hist={sorted(dist_c.items())} ===", flush=True)
    print(f"  >=98c + 8rc seeds ({len(best_seeds)}/60): {best_seeds[:15]}", flush=True)


if __name__ == "__main__":
    main()

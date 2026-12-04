#!/usr/bin/env python3
"""Exact mathematical audit of BITS_PATH vs all 8 BitS Red Coins + RedCoin::Next Held-Karp TSP order."""
import math

BITS_PATH = [
    (-7039.0, -4812.0, 4.0),
    (-5106.0, -4679.0, 164.0),
    (-3150.0, -4343.0, 316.0),
    (-1128.0, -4041.0, 418.0),
    (913.0, -4017.0, 233.0),
    (1966.0, -3760.0, 138.0),
    (2975.0, -2198.0, 48.0),
    (1667.0, -2090.0, -538.0),
    (484.0, -1397.0, -599.0),
    (-472.0, -1393.0, -615.0),
    (-1372.0, -915.0, -629.0),
    (-56.0, -7.0, -616.0),
    (904.0, -103.0, -597.0),
    (1781.0, 629.0, -592.0),
    (2557.0, 1277.0, -592.0),
    (3475.0, 1337.0, -616.0),
    (4460.0, 1411.0, -777.0),
    (5259.0, 1909.0, -908.0),
    (5439.0, 2571.0, -1019.0),
    (4728.0, 2530.0, -1079.0),
    (3711.0, 2428.0, -1117.0),
    (2747.0, 2744.0, -1158.0),
    (1715.0, 2530.0, -1189.0),
    (725.0, 2758.0, -1204.0),
    (-158.0, 3008.0, -1006.0),
    (-1728.0, 3110.0, -801.0),
    (-3326.0, 3227.0, -905.0),
    (-3326.0, 3900.0, -905.0),
    (-2611.0, 3800.0, -904.0),
    (-1612.0, 3800.0, -1040.0),
    (-383.0, 3902.0, -1296.0),
    (418.0, 3902.0, -1296.0),
    (435.0, 4107.0, -2047.0),
    (1220.0, 4482.0, -1740.0),
    (2158.0, 4517.0, -1115.0),
    (2866.0, 4718.0, -1439.0),
    (3114.0, 4701.0, -1320.0),
    (2275.0, 5628.0, -1315.0),
    (998.0, 5833.0, -905.0),
    (656.0, 6038.0, -2663.0),
    (417.0, 6140.0, -4557.0),
    (351.0, 6652.0, -6030.0),
]

REDS = [
    ("Red1_Box",     (-2960.0, -3360.0,     0.0)),
    ("Red2_LowSide", ( -298.0, -2600.0, -1600.0)),
    ("Red3_Winding", ( 1590.0, -1120.0, -2055.0)),
    ("Red4_WestOct", (-4830.0,  2103.0, -1030.0)),
    ("Red5_MidPlat", ( -136.0,  3109.0,  -909.0)),
    ("Red6_PoleTop", (-3330.0,  4050.0,  -900.0)),
    ("Red7_EastTop", ( 7618.0,  4850.0, -1909.0)),
    ("Red8_Final",   (  348.0,  5921.0, -4585.0)),
]

def d3(a, b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b)))

def seg_dist(p, a, b):
    ab = [b[i]-a[i] for i in range(3)]
    ap = [p[i]-a[i] for i in range(3)]
    l2 = sum(x*x for x in ab)
    t = max(0.0, min(1.0, sum(ap[i]*ab[i] for i in range(3)) / max(l2, 1e-9)))
    proj = [a[i] + t*ab[i] for i in range(3)]
    return d3(p, proj), t

def path_progress(p):
    best_off = 1e9
    best_seg = 0
    best_s = 0.0
    cum = [0.0]
    for i in range(len(BITS_PATH)-1):
        cum.append(cum[-1] + d3(BITS_PATH[i], BITS_PATH[i+1]))
    total = cum[-1]
    for i in range(len(BITS_PATH)-1):
        off, t = seg_dist(p, BITS_PATH[i], BITS_PATH[i+1])
        if off < best_off:
            best_off = off
            best_seg = i
            best_s = cum[i] + t * (cum[i+1] - cum[i])
    return best_seg, best_off, total - best_s, best_s / total

print("=== 8 RED COINS vs BITS_PATH ===")
for name, pos in REDS:
    seg, off, rem, frac = path_progress(pos)
    flag = " *** >2400u SNAP/2800u LOST! ***" if off > 2400 else (" (off>1400u)" if off > 1400 else "")
    print(f"  {name:14s} pos=({pos[0]:7.0f},{pos[1]:6.0f},{pos[2]:6.0f}) -> seg={seg:2d} ({frac*100:4.1f}%) off={off:6.0f}u{flag}")

def phys(a, b):
    h = math.hypot(b[0]-a[0], b[2]-a[2])
    dy = b[1]-a[1]
    return h + 3.2*max(dy, 0.0) + 0.6*max(-dy, 0.0)

def tsp_rank(start, rem_reds, star=(350.0, 6800.0, -6800.0)):
    n = len(rem_reds)
    full = (1 << n) - 1
    dp = [[1e18]*n for _ in range(1<<n)]
    for i in range(n):
        dp[full][i] = phys(rem_reds[i][1], star)
    for mask in range(full-1, 0, -1):
        for i in range(n):
            if not (mask & (1<<i)): continue
            best = 1e18
            for j in range(n):
                if mask & (1<<j): continue
                c = phys(rem_reds[i][1], rem_reds[j][1]) + dp[mask|(1<<j)][j]
                if c < best: best = c
            dp[mask][i] = best
    res = [(rem_reds[i][0], phys(start, rem_reds[i][1]) + dp[1<<i][i], phys(start, rem_reds[i][1])) for i in range(n)]
    res.sort(key=lambda x: x[1])
    return res

print("\n=== RedCoin::Next TSP RANKINGS AT KEY STALL POINTS ===")
tests = [
    ("Start (-7039,-4812,4), all 8", (-7039,-4812,4), REDS),
    ("After Red1 at (2955,-2208,-120), rem 7", (2955,-2208,-120), REDS[1:]),
    ("Prefix (-2337,-945,-1126), rem 5 (after R1-R3)", (-2337,-945,-1126), REDS[3:]),
    ("East Ramp Top (5439,2571,-1019), rem 5", (5439,2571,-1019), REDS[3:]),
    ("After Red7 at (7618,4850,-1909), rem 4", (7618,4850,-1909), [REDS[3],REDS[4],REDS[5],REDS[7]]),
]
for label, pos, rem in tests:
    r = tsp_rank(pos, rem)
    print(f"  {label}:")
    for nm, tot, leg in r[:4]:
        print(f"    -> {nm:14s} total={tot:8.0f} leg1={leg:7.0f}")

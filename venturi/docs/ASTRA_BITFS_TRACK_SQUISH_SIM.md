# JP BitFS Track lip and Bully momentum

**Four controller-only landings met the requested position, phase and positive-Z tilt conditions. None entered ACT_SQUISHED.** The extra condition missing in all four was a low Pyramid ceiling. A separate three-hit route reached y −1149 on Pole 67. The height threshold was crossed while climbing. Four successive Bully hits on the slope route produced no speed above 80.

F counts completed inputs from power-on. All cases use JP L19A1, with A clear from zero-based input 2960 and camera selection bit 4 clear throughout the measured tails. These are physics demonstrations. No speedrun time or VI comparison is implied.

## Track approach

Use v8 through f3394, insert k additional neutral inputs, then play v8 [3394,3471). The original 80 neutral inputs are already in v8. For **track_lip** use k = 10. Hold (80,0) for 11 ticks, neutral for 23, (80,0) for four, then keep that stick through Z for one, Z+B for one and no buttons for ten. The camera yaw is −16384. At f3515 Mario is stationary on 84 at (−1896.003, −3017.181, −440.127) with nz 0.407467. At f3520 he is still on 84, nz 0.457467. The slide kick passes above the burning floor at f3521–22. Walking instead reaches lava level at f3521 and boosts at f3523.

| Case | k | First supported lip frame | Mario X,Y,Z | Raw nx,ny,nz | fv |
|---|---:|---:|---|---|---:|
| angled | 6 | 3520 | −1865.458, −3040, −295.733 | .073891, .859203, .437467 | 32.29066 |
| early | 8 | 3521 | −1896.487, −3034, −299.682 | .058215, .849493, .447467 | 32.44767 |
| track_lip | 10 | 3523 | −1896.487, −3022, −299.682 | .058215, .849493, .447467 | 32.44767 |
| cross | 2 | 3523 | −1977.914, −3022, −300.016 | .182737, .889265, .444283 | 32.88916 |

Each contact has platform and floor owner 85, type 0, full HP 0x880 and ACT_SLIDE_KICK_SLIDE. **angled** briefly reaches burning floor height −3071 at f3517 before kicking without damage. **cross** loads diagonally and crosses to the opposite side of the pivot. All holds are in `CASES` in [the simulation](../tools/gpu_matrix/bitfs_track_squish.py).

### What the collision query sees

For track_lip the third kick tick starts at z −315.90219. With constant stick, yaw and drag regime, extrapolating the last two horizontal velocities gives quarter z coordinates −307.792, −299.682, −291.571, −283.461 before collision. Quarter two first enters the grate. The projected y there is −3039.429. Applying trunc(y) ≥ top−78 and y ≤ top to the eight Track phases gives k = 8 through 12 under unchanged approach. This is a height condition only. JP confirmed k = 8 and 10.

At f3523 the Track center is (−1903.6484375, −3227.736328125, 0). The top covers integer x −2209..−1596 and z −306..307 at y −3022. The front Pyramid edge joins (−2241, −3075, −300) to (−1629, −3117, −300). Truncating Mario's z gives −299, outside that edge. The stored ceiling is static at 0.09130782634019852, the floor normal is (0,1,0), wall is null and input flags are 1. No squish bit is set.

| Tick | Position | Stored velocity | fv |
|---|---|---|---:|
| 3523 | −1896.4869384765625, −3022, −299.6816101074219 | 0.7231622934341431, 6, 32.44120788574219 | 32.447669982910156 |
| 3524 | −1887.8560791015625, −3016, −269.1861267089844 | 0.6306577324867249, 0, 30.49545669555664 | 30.501977920532227 |

These velocities describe the landing and slide. There is no measured post-squish velocity. The next tick includes Track translation (+8,+6,0). At f3531 Mario remains on the grate.

## Why the old synthetic positives are difficult to reach

On the RTX 4080, PyTorch one-step normal predictions using the preceding JP platform pointer and Mario object position agreed within 1.2e−7 per component across all six Pyramid cases. At every f3518..3525, testing all 441 × 13 integer XZ points at Track height with each observed normal gave **zero** gentle entry candidates in the previous study's `track_gap` subset. Even the diagonal idle control, raw (.315364,.838820,.443764), has only 1.921 units of height above lava at f3518.

Recomputing the [prior inverse grid](ASTRA_BITFS_INVERSE_MANIFOLD.md) gave 13,858 stationary releases. Every pre-update normal has S = |nx| + |nz| ≥ .82. Every query has sign(nx)·(x+1945) ≤ −106. Thus a rider must travel to the side opposite the X load while retaining both components. Only 581 rows have S below .839.

### Conditional support bound

The following real-arithmetic estimate applies to ordinary top riding with the selected Pyramid floor at or above −3071, local coordinates, and a plane error allowance of six units in the unnormalized dot product. It assumes each horizontal component remains below .75 in magnitude, consistent with the local vertex radius below 533 and the 500 normalization constant. It excludes stale platform pointers, other supporting faces and exceptional displacements. The allowance is a modeling assumption, not an exhaustive float error proof.

Let p and q be the old and new horizontal raw normals. At a first upward crossing of S = .839, each new magnitude exceeds .089. Neither sign can flip on that tick. Since both axes approach by at most .01, a full .01 decrease on one axis prevents net growth. Thus the horizontal goal components have the same signs as q and at least its magnitudes. Write r = ‖q‖ ≥ .839/√2 and D = (dx,dz). The goal is D/√(500²+‖D‖²). Since ‖p−q‖ ≤ .01415, componentwise projection gives

    p·D ≥ 500 r (r−.01415) / √(1−r²).

The top plane at local height H ≥ 154 with old vertical component c has p·D = 307√(‖p‖²+c²) − Hc before rounding. For .68 ≤ c ≤ 1 and ‖p‖ ≤ .839 the right side at H = 154 increases with c. Therefore

    p·D ≤ 307√(1+(r+.01415)²) − 154 + 6.

At the minimum r the lower bound is 213.393 and the upper bound 211.197. The lower bound grows faster thereafter. This blocks the crossing within the stated model starting from a level platform. One full off-rider relaxation **before** the synthetic pre-update state would require S ≥ .84 earlier, excluding even the 581 low rows under these assumptions. This does not exclude a direct rider transfer or other normals. See JP `src/game/behaviors/tilting_inverted_pyramid.inc.c` and `platform_displacement.c`.

### Smaller combined tilts

A second grid tests 38,409 **post-update** normals at .01 spacing with |nx| ≤ .39, ny .70..1, nz .40.. .60 and S ≤ .79. This approximates a smaller tilt after two off-rider ticks. For the same lip rectangle, require gentle gap 10.1..150 and gap >160 after relaxing the normal and moving (+8,+6,0) with the Track. Counts for f3518..3525 are **9230, 3664, 966, 96, 0, 0, 0, 0**. These are local geometry candidates only. This calculation assumes stationary carriage and omits actual kick motion, action eligibility and wall resolution. The earlier angled and early landings also failed the ceiling test. A promising remaining question is how to retain opposite-sign X loading at f3518–21, especially during a direct transfer with little relaxation.

## Bully 27, slope, Seesaw 73 and Pole 67

Keep v6 through f3769. Hold (80,50) for 30 ticks, neutral for 27, then (−65,80) for 19. The first approach reaches the platform interior. Waiting there lets slot 27 charge again. Hold neutral through f4012 for **slope**. All four entries have Mario's interaction pointer on 27, Bully action 1→2 and Mario entering soft forward ground knockback.

| Hit | Incoming Mario fv | Incoming Bully fv | Resulting Mario fv | Mario Y |
|---:|---:|---:|---:|---:|
| 3794 | 32.250 | 18.200 | 28.800 | −2764 |
| 3873 | 0 | 18.200 | 28.800 | −2764 |
| 3918 | 0 | 18.200 | 28.800 | −2764 |
| 3960 | 0 | 17.127 | 30.909 | −2666.965 |

The 219/53 and 53/73 radial factors multiply to three in `interaction.c` and `mario_step.c`. The contacts are separated by knockback, slowing and renewed charges. Even full radial conversion of 18.2 gives only 75.204 before action handling. On flat ground the observed first tick matches 32 × .9. The fourth hit occurs on type 21 with normal (0,.767021,.641622). It carries Mario to y −2600.044 at f3966, then air knockback sets fv 16 at f3967. The boost starting f3983 peaks at −1926.201. A separate edge case turns east for 16 ticks after the first wait and receives its second hit at f3869. Neither case registered a wall pointer during the measured tail. A sustained wall pin remains untested.

For **bully_pole**, shorten the last neutral hold to 100 ticks, then use 50 × (0,80), 28 × (80,0), 43 × (−80,0), 37 × (0,−80), 120 × (0,80), four neutral and 24 × (0,80). After the third hit Mario walks off the slope, boosts from lava at f4032, bounces on 73 at f4067 and walks on it by f4083. ACT_GRAB_POLE_FAST occurs at f4104. At f4146, ACT_CLIMBING_POLE first passes −1887 at y −1882. ACT_TOP_OF_POLE starts at f4245 at (3890,−1149,266), fv 0, HP 0x280. This is supported pole height. No ballistic crossing or deck landing was demonstrated. Across all three Bully tails from f3769, peak frame-end |fv| was 32.980011, before the first hit. Sub-frame collision intermediates were not measured.

## Verification and reproduction

The six movies are outside Git under `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/bitfs_0xa/`. Each passed CLI Frame-0 JP verification with zero stars and zero RAM edits. I also checked header length, exact controller body against the fixed recipe and every serialized A bit from index 2960. The CLI star check alone cannot establish contact or zero A.

| Movie | A-clear samples | SHA-256 |
|---|---:|---|
| v9_track_lip_f3531_jp.m64 | 571 | `a1d52a1840cb1e7e134a607bb4de2cf0c4da4a82034f1979e4a3d948691d663f` |
| v9_early_f3529_jp.m64 | 569 | `2051cc222fa819705424445e2ef627a0a4d63f91f9716a878a4305a8e5bd89bf` |
| v9_angled_f3528_jp.m64 | 568 | `50abb5e3bd9192c247fa254bad2bad953a36af7763b9930a1b1f5d1370a2bc69` |
| v9_cross_f3530_jp.m64 | 570 | `d28a3294831fd6d45f8cf85ebd8a53be65bf0374a42abb7749cc3cf4244f7eda` |
| v9_slope_f4012_jp.m64 | 1052 | `acc31f2e21add5c8aa867cf039852e8c3b7f47766a685ac285a2503cb182dae2` |
| v9_bully_pole_f4251_jp.m64 | 1291 | `d2cc4bc26760d8bff64ae93b5a70011155f83a1d3ba2ec93b1880aa4d035f6c5` |

Run from `venturi/`. Capture replays nine fixed cases from power-on. Optional `--export track_lip early angled cross slope bully_pole` refuses existing files. The five tests include power-on checkpoints. No search engine, GPU service or Rust build is needed.

```bash
W=/workspaces/sm64-combined
P=$W/sm64-binds/python/.venv/bin/python
G=$W/sm64-AI-binds/backbone/.venv/bin/python
R=$W/sm64-AI-binds/venturi/runs/bitfs_0xa
S=tools/gpu_matrix/bitfs_track_squish.py
D=$(mktemp -d)
"$P" "$S" capture "$D/trace.json"
"$G" "$S" analyse "$D/trace.json"
"$P" -m unittest tools.gpu_matrix.test_bitfs_track_squish
for f in "$R"/v9_{track_lip,early,angled,cross,slope,bully_pole}_f*_jp.m64; do
    python3 tools/venturi_cli.py verify "$f" --rom jp --expect-stars 0
done
```

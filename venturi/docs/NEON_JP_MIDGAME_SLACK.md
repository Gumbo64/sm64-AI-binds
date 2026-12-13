# JP Midgame Slack Dissection & Exact `-64f` (`0 mod 64`) Bundle Analysis

**No new full 120★ Grand Star record (`< 129,176`).** Official Frame-0 CLI verification passed on both references (`jp_v136` Grand Star `129,176` `trailing=0f`; `us_v135` Grand Star `128,777` `trailing=1f`) and on **five newly built zero-RAM-edit faster JP prefixes**, including the first **100% continuous post-boot `cf & 4 == 4`** (`cf0_runs=[(1, 169)]` only — both DDD `(39644..42410)` and HMC/LLL `(59266..63545)` `cf=0` stretches removed) **`-29f` 93★ prefix (`103,580` vs `103,609`)**. No VI improvement is claimed from partial prefixes.

---

## 1. Frame-by-Frame Dissection (`jp_v136` vs `us_v135`)

Separated every raw visit delta into **non-playable JP ROM dialog/dance floors** versus **real playable slack** (`tools/jp_midgame_dissect.py`):

| Visit | Raw Δ (H/S/G/E) | JP ROM Floor | Playable Slack | Exact Frame Attribution |
|---|---:|---:|---:|---|
| **V011 WF:S1** | **+23f** (`0/0/+23/0`) | **+23f** | **0f** | **100% JP ROM dialog floor:** Lakitu intro dlg 30 saves `-5f` (`39f` vs `44f`); Whomp King pre-fight dlg 114 costs `+16f` (`54f` 4-page vs `39f` 3-page + `1f` JP `!BUGFIX_DIALOG_TIME_STOP` entry); defeat dlg 115 costs `+12f` (`32f` 2-page vs `21f` 1-page + `1f` entry). Every page is mashed on the exact first legal frame; climb (`200f`), fight (`315f`), and star spawn/grab (`132f`) all tie at `0f`. **Do not search V011.** |
| **V019 BoB:100c+S2** | **+22f** (`0/0/+22/0`) | **+13f** | **+9f** | Floor = `+11f` JP 100c `STAR_DANCE_NO_EXIT` (dlg 13 `32f` vs `21f`) + `+2f` JP dialog entry lag (dlg 5 & dlg 7). Playable `+9f` = **`+7f` Koopa `act=4` deceleration cycle** (JP Koopa crosses the finish line `2f` *earlier* than US at `rel=2033` vs `2035`, just after an anim-9 wrap, forcing a full extra 10f `koopa_the_quick_act_decelerate` loop `20f` vs `10f` before `cur_obj_check_if_near_animation_end()`) + **`+2f` post-dance S2 grab** (`6f` vs `4f`, Mario grabbed 100c `21u` too far east at `x=3129.6`). |
| **V037 HMC:100c+S2** | **+22f** (`+1/+9/+12/0`) | **+11f** | **+11f** | Floor = `+11f` JP 100c dance (dlg 13 `32f` vs `21f`). Pre-100c gameplay ties `0f` (`2323f` vs `2323f`, identical `load_rng=0x6c64`, all coin/red milestones `+0f`). Playable `+11f` = **`+9f` selector (`53f -> 44f`)** (`-7f` in `m16f`, `-8f` standalone verified!) + `+1f` hub (`268f` vs `267f`) + `+1f` post-dance double-jump (`59f` vs `58f`, `7.2u` east at dance end). |
| **V048 LLL:100c+S5** | **+29f** (`0/0/+29/0`) | **+11f** | **+18f** | Floor = `+11f` JP 100c dance (dlg 13 `32f` vs `21f`). Area 2 pre-100c (`287f`) and post-dance (`66f`) both tie `0f`. **All `+18f` playable slack is in Area 1 (`rel 265..1378`):** `20c` ties `0f`, `+3f` by `70c`, `+2f` to `76c`, `+11f` on the `76c->77c` jump (`-3f` recovered by `80c`), `+1f` to `90c`, `+4f` on `92c->Area2`. Verified donor `lll_100c_v62b` already recovers **`-8f`** (`-2f` `70->76c`, `-7f` `76->77c`, `+2f` `77->80c`, `-1f` `90c->Area2`), leaving `+10f` in Area 1. |

---

## 2. Direct US→JP Porting & Verified Faster JP Prefixes

### Rejected Direct US Copies (Measured)
- **US V048 Area 1 `[66235, 67595)` onto JP `[66523, 67901)` (`-18f`):** diverges at `rel=282` (`60u` X-shift on Koopa Shell / `load_rng 0x3c6b` vs `0xaa6d`), ends at `57★`.
- **US V019 Race `[23902, 25762)` (`-7f`) & Post-99c `[25516, 25762)` (`-6f`) onto JP:** miss 100c/S2 due to camera/position drift; US V019 post-dance `[26055, 26059)` (`-2f`) misses S2 (`21u` offset) and grabs late at `26,424`.
- **US V037 Post-Dance `[57533, 57591)` (`-1f`) onto JP:** misses star 46 (`7.2u` east offset at dance end); US V037 hub (`-1f`) onto `m16f` shifts load RNG to `0xeafa` (breaks `0x6c64` needle).
- **`m16f` + `sel_v029(-1f)` (`45->44`):** passes `DDD:100c` (`34★@42,986`, `35★@43,203`, bit-identical `0x474a`/`0xac4f`) and reaches `44★@54,913` (`-10f`), then shifts CotMC exit RNG (`0x73a4` vs `0xcf61`), missing V037's `0x6c64` needle.

### True `cf & 4 == 4` Breakthrough & Verified Faster JP Prefixes

Splicing `jp_v115_hmc_lll_pair_rm_cf4_m8f` `[57874, 64137)` (`-5f` net, removes the HMC/LLL `cf=0` pause) onto `jp_v115_m16f` at `57861` with a clean `+5f` neutral selector dwell at V038 HMC:S1 (`44f -> 49f`, `Start` at index `32`) **eliminates BOTH midgame `cf=0` stretches (`39644..42410` and `59266..63545`) at `0f` net cost**, leaving only boot frames `1..169` clear! Stacking `sl13`, `lll_100c_v62b`, and `jrb5` on top yields **five Frame-0 CLI-verified JP prefixes** saved to `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/` (all zero RAM edits, `trailing=0f`):

| Saved Prefix (`.m64` in `shared_notes/`) | Stars | `first_hit` | `v136` Ref | Δ vs `v136` | Post-boot `cf=0` | End RNG | SHA-256 (prefix) |
|---|---:|---:|---:|---:|---|---|---|
| `neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64` | 93 | **103,580** | 103,609 | **−29f** | **0f** (`[(1,169)]`) | `0xcb50` | `380995efd80793e4` |
| `neon_jp_v136_truecf4_m16f_93star_103593_PREFIX.m64` | 93 | **103,593** | 103,609 | **−16f** | **0f** (`[(1,169)]`) | `0x76b4` | `4b811d0d8eb33ca3` |
| `neon_jp_v136_truecf4_m24f_v048_lll62b_62star_71201_PREFIX.m64` | 62 | **71,201** | 71,225 | **−24f** | **0f** (`[(1,169)]`) | `0x43e6` | `92a4a8edacb75460` |
| `neon_jp_v136_truecf4_m21f_jrb5_76star_87460_PREFIX.m64` | 76 | **87,460** | 87,481 | **−21f** | **0f** (`[(1,169)]`) | `0xe87f` | `6597770eb6c610b2` |
| `neon_jp_v136_v037_sel_m8f_62star_71217_PREFIX.m64` | 62 | **71,217** | 71,225 | **−8f** | inherits `v136` | `0x29fb` | `fa0c10f4051fc3a9` |

- `truecf4_m24f` (`-24f` at `59★@68,356` and `62★@71,201`) passes SSL's timer gate (`gt%32=10` in `[1..20]`) and stops at `V052 SSL:100c` solely due to entry RNG drift (`0x6b66` vs `0x38ae`, `Δ=+1221`; `seed_census` at `gt-24` measured `0/256` random seeds passing, `69.5%` diverging at `f71828`). Diagnostic RAM poke `rng := 0x38ae` at `f71561` confirmed `-24f` clears `63★..76★` (`73★@83,525`, `-24f`).
- `v037_sel_m8f` (`-8f`, `53->45`) passes `V037 HMC:100c` (`45★@57,672`, `46★@57,869`), `V043..V048 LLL`, and `V049..V051 SSL` with **bit-identical RNG through 62★**, stopping at `V052 SSL:100c` because `saved=8` falls outside SSL's passing window (`gt%32=26`).

---

## 3. Exact Measured JP Phase Gates & `-64f` (`0 mod 64`) Bundle Analysis

### Exact 64-Residue Diagnostic Timer Sweep on `jp_v136` (Fixed Reference RNG, RAM Diagnostic Only)

| Visit | `gt0 % 64` | Pass / 64 | Exact Period | Passing `saved_frames` Residues |
|---|---:|---:|---:|---|
| **V037 HMC:100c** | 9 | 51 / 64 | 64 | Fails ONLY on `{9,10,11, 25,26,27,28, 42,43,44, 58,59,60}` |
| **V043 LLL:S3** | 51 | 8 / 64 | **8** | `saved ≡ 0 (mod 8)` |
| **V048 LLL:100c** | 48 | 8 / 64 | **8** | `saved ≡ 0 (mod 8)` *(tighter than prior `mod 2` assumption!)* |
| **V052 SSL:100c** | 34 | 40 / 64 | **32** | `saved % 32 ∈ {0, 1, 14..31}` (`gt%32 ∈ [1..20]`) |
| **V056 JRB:100c** | 14 | 64 / 64 | **1** | All 64 pass at fixed RNG |
| **V064 TTM:100c** | 6 | 32 / 64 | **2** | `saved ≡ 0 (mod 2)` |
| **V071 THI:100c** | 44 | 64 / 64 | **1** | All 64 pass at fixed RNG |
| **V078 SL:100c** | 41 | 1 / 64 | **64** | `saved ≡ 0 (mod 64)` |

### Diagnostic `-64f` Full-Suffix Proof (RAM Diagnostic Only — Not a Movie Result)
Shifting `gGlobalTimer` by `-64` (at fixed reference RNG) from **any** of `V011 (f15833)`, `V019 (f23717)`, `V037 (f55304)`, `V048 (f66479)`, or `V078 (f103976)` propagates cleanly through `SL:100c` and all 120 stars to Grand Star (`129,176` inputs, bit-identical end RNG `0xfcfb`).

### Exact `-64f` Bundle Enumeration (`tools/jp_mod64_bundler.py`)
- **Disk-only + selector trims (`--disk-only`):** **0 valid `-64f` bundles** (on-disk items top out at `56f` including CCM or `42f` without CCM: `m16f -16 + v048_v62b -8 + v060_jrb5 -5 + v074_sl13 -13 = 42f`). Therefore **no `-64f` controller bundle currently closes to Grand Star (`< 129,176`) without at least one new search target + RNG dials** at pinned 100c visits.
- **37 gate-valid `-64f` bundles** pass every exact measured gate above; the top **1-search-target** routes are:
  1. **Single-visit (zero upstream RNG needles):** `v071_thi_100c_m64 (-64f)` — `V037..V071 = 0`, `V078 = -64f` (requires only THI:100c `-64f` + `0x3f3e`/`0x8ffb` SL dial).
  2. **Highest on-disk leverage (`56f` disk + 1 search):** `m16_ddd_hmc(-16) + v048_lll_v62b(-8) + v002_ccm_m31(-31) + v023_bbh_m1(-1) + sel_v064_m1(-1) + v068_thi_hub_m7(-7)` (`V037=-48, V043=-48, V052=-56, V071=-64, V078=-64`).
  3. **Midgame BoB Koopa route (`55f` disk + 1 search):** `m16_ddd_hmc(-16) + v048_lll_v62b(-8) + v002_ccm_m31(-31) + v019_bob_m9(-9)` (`V037=-56, V043=-56, V052=-64, V071=-64, V078=-64`).
  4. **No-CCM high-leverage route (`24f` disk + 1 search + 1 selector):** `m16_ddd_hmc(-16) + v048_lll_v62b(-8) + sel_v006_m8(-8) + v023_bbh_s1_m32(-32)`.

---

## 4. Reproduction & Unit Tests

```bash
cd /tmp/squad_wt/wt-neon-jp-slack/venturi
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
"$P" -m unittest -v tools/test_jp_midgame_slack.py
"$P" tools/jp_midgame_dissect.py "$S" --visits 11,19,37,48
"$P" tools/jp_mod64_bundler.py
"$P" tools/jp_midgame_splices.py "$S" --out-dir /tmp/neon_verify
python3 tools/venturi_cli.py verify "$S/neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64" --rom jp --expect-stars 93
```

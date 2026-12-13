# JP v136 versus US v135 — 120-star frame audit

**No new verified record.** Frame-0 CLI verification on both sources reached all 120 stars and Grand Star. JP reached Grand Star at **129,176** with zero trailing inputs. US reached it at **128,777** with one trailing input. The WMotR substitution tied JP in a separate power-on verification. No faster trial qualified for save-skip certification, a boot twin or deterministic VI scoring. No VI improvement is claimed.

**The full gap is 399 frames.** V001–V099 contribute +464 (hub +33, selector +36, gameplay +360, exit +35). V000, including startup and VCutM, contributes −65. The requested floors sum to approximately 221, leaving **about 178 net**. This includes JP advantages elsewhere. Within V001–V099 the positive residuals sum to 504 and negative residuals to −261 after pooling CCM and comparing SL approaches by order. Neither 504 nor 178 is a demonstrated saving.

**Only six frames remain above the specified floors after SL.** Five are at TTC 100c and one at the final Bowser dialogue approach. No post-SL selector exceeds 44. For V079–099 every matched hub ties except V086 (+14 in the Toad visit, already covered by its floor). The last RR star is V091. V092 is TTC S3.

**Camera qualification matters.** A frame-by-frame read of v136 found bit 4 clear at states 1–169, 39644–42410 and 59266–63545 inclusive. The latter two include DDD and HMC/LLL. V040–044 begin with it clear. The published label describes the finish but cannot certify every input. All late trials kept bit 4 from the cut onward. No movie here is certified as continuously set from boot.

## Ranked top 20

Ranks use the remaining difference after only the specified floors. The last column locates it within hub, selector, gameplay and exit, in that order. A positive number identifies where to investigate. It does not establish that the frames are controllable. CCM has one approximate group estimate. Assigning parts to individual stars would invent precision. For SL only, compare hub duration by visit order and the other phases by star, since different stars take the opening walk. This reallocates 90 US frames from V078 to V074 without changing either run's total. The raw ledger below keeps all original durations.

Gate labels summarize downstream phase constraints from AGENTS.md and the JP entries of tools/gate_map.py. LLL8, JRB2, THI4, SL64 and TTC4 denote timer moduli, with THI potentially absorbable. LLL 100c itself uses mod 2. Early rows also pass JRB and THI en route to SL. TTC RNG refers to the random platform draws after V093. These are planning constraints for changed durations. No live RAM sweep or blanket RNG independence is implied.

| JP visit | JP | US | Δ | Floor | Residual | Gate | Δ H/S/G/E |
|---|---:|---:|---:|---:|---:|---|---|
| V071 THI 100c THI S3 | 2716 | 2595 | +121 | 0 | 121 | SL64 | 0/0/121/0 |
| V023 BBH S1 | 1907 | 1842 | +65 | 0 | 65 | LLL8 → SL64 | 1/0/64/0 |
| V002–006 CCM | 6924 | 6818 | +106 | 46 | 60 | LLL8 → SL64 | 1/21/77/7 |
| V048 LLL 100c LLL S5 | 2262 | 2233 | +29 | 0 | 29 | JRB2 → SL64 | 0/0/29/0 |
| V011 WF S1 | 1383 | 1360 | +23 | 0 | 23 | LLL8 → SL64 | 0/0/23/0 |
| V019 BOB 100c BOB S2 | 2791 | 2769 | +22 | 0 | 22 | LLL8 → SL64 | 0/0/22/0 |
| V037 HMC 100c HMC S2 | 2957 | 2935 | +22 | 0 | 22 | LLL8 → SL64 | 1/9/12/0 |
| V078 SL 100c SL S5 | 1684 | 1665 | +19 | 0 | 19 | TTC4 | 0/0/19/0 |
| V027 BBH 100c BBH S2 | 2892 | 2874 | +18 | 0 | 18 | LLL8 → SL64 | 4/0/14/0 |
| V017 BOB S6 | 885 | 870 | +15 | 0 | 15 | LLL8 → SL64 | 11/0/4/0 |
| V064 TTM 100c TTM S3 | 2809 | 2794 | +15 | 0 | 15 | THI4 → SL64 | 1/1/13/0 |
| V029 DDD 100c DDD S3 | 4413 | 4399 | +14 | 0 | 14 | LLL8 → SL64 | 2/1/11/0 |
| V074 SL S1 | 740 | 727 | +13 | 0 | 13 | SL64 | 9/3/1/0 |
| V014 WF 100c WF S4 | 1846 | 1835 | +11 | 0 | 11 | LLL8 → SL64 | 0/0/11/0 |
| V035 BITFS S1 | 2901 | 2890 | +11 | 0 | 11 | LLL8 → SL64 | 0/0/0/11 |
| V052 SSL 100c SSL S6 | 2547 | 2536 | +11 | 0 | 11 | JRB2 → SL64 | 0/0/11/0 |
| V056 JRB 100c JRB S4 | 2544 | 2533 | +11 | 0 | 11 | THI4 → SL64 | 0/0/11/0 |
| V068 CASTLE S2 THI S2 | 1264 | 1257 | +7 | 0 | 7 | THI4 → SL64 | 7/0/0/0 |
| V060 JRB S6 | 670 | 665 | +5 | 0 | 5 | THI4 → SL64 | 5/0/0/0 |
| V093 TTC 100c TTC S6 | 1759 | 1738 | +21 | 16 | 5 | TTC RNG | 0/0/21/0 |

### What to try first

* **V071** loses 110 before the 100-coin pickup (2097 versus 1987) and 11 between pickups. Compare the coin route before changing the rematch. V072 already leads by 39. Preserve the THI exit schedule and test the V078 snow gate separately.
* **V023** loses 64 from spawn to the star and one approaching the course. Check whether the first pair of Boos die together and where Big Boo drops the star. The older v87 BBH S1 report recorded a 48-frame second dialogue. That attribution has not been reconfirmed for v136.
* **V002–006** lose 21 in selectors, 1 in hub, 77 in gameplay and 7 on exit. V002 splits its +34 gameplay into +15 then +19. V003 loses 10 in play and 7 on exit. V005 loses 33 in play. V004 and V006 match US outside their selectors.
* **V048** loses 18 to the 100-coin grab and 11 thereafter. V011 loses 23 in the single-star course segment. V019 loses 9 then 13 across pickups. Leave the known 41-frame race wait alone. V037 ties to 100 coins, then loses 12. Its selector is a separate nine-frame issue.
* **V027** splits gameplay +3/+11. V017 loses 11 approaching BoB and 4 playing. V064 ties to 100 coins then loses 13. V029, V014, V052 and V056 each tie to 100 coins then lose 11. These repeated intervals include the non-exiting dance. No additional floor has been deducted. V035 loses all 11 after the red star, including Bowser 2.
* **V068 and V060** lose seven and five in the hub alone. V074 loses nine on the opening approach, three in selection and one in play. V078 ties to 100 coins and loses 19 thereafter. SL S5 propagation and WDW downtown were left to the assigned worker.

## Selector and hub experiments

For each selector independently delete the excess inputs starting at load + 26, keeping the original confirmation and the rest of the movie. Some deleted samples contain stick input. These are timing tests. The early replay stops at the first shifted reference star deadline missed. Star counts alone do not certify the mask or a complete run.

| Visit | Load | Selector | Removed | First missed star number |
|---|---:|---:|---:|---:|
| V002 | 4424 | 53 | 9 | 5 |
| V004 | 7938 | 48 | 4 | 16 |
| V006 | 10766 | 52 | 8 | 16 |
| V029 | 40561 | 45 | 1 | 34 |
| V037 | 55304 | 53 | 9 | 45 |
| V053 | 74132 | 45 | 1 | 68 |
| V064 | 87685 | 45 | 1 | 77 |
| V074 | 101243 | 47 | 3 | 94 |

These eight selectors contain only 36 excess inputs combined, so no nonempty subset alone is neutral modulo 64. The separate SL S1 donor also missed star 94. A paired edit or in-course correction could change the result.

The only all-zero inputs during L6 ACT_IDLE after SL 100c were 112916, 112921, 112927, 112986 and 112994. Removing each individually led to star 104 at 113097 instead of 113002, then no further stars. The archived v34 Castle S3 cut reached 104 at 113001 but missed RR. This test covers neutral idle, not every possible walking line.

## Archive and port checks

The recursive scan counted 12,696 movie paths, 3,716 with country J and at least 100,000 samples by payload, and 2,725 distinct such input streams. It compared unique 24-input anchors in bounded windows. The counts describe this checkout at scan time. Mislabelled headers, different star orders, changed anchors, short chunks and unverified experiments prevent an exhaustive proof over every file. A shorter anchor interval alone is not a win. The JP segment database based on 129270 contains no shorter same-span cf4 alternative after V078 versus v136. Its V098–099 pair takes 4495, exactly 1475 + 3020. The two V090–099 alternatives enter with bit 4 clear.

The viewer candidate list in sm64-viewer/tools/generate_star_delta.py puts SL S1 before SL 100c, SL S5 in that same visit, and the v37 TTC pair after it. Additional archived trials below use controller slices against v136. The script records zero-based half-open ranges. They are diagnostics, with no exported emulator state.

| Cut | Observed outcome |
|---|---|
| RR S4 v62b | The old donor uses cf0 and reaches 109 at 117854, exactly 69 after v136, the same offset as the movement anchor. Its castle return at 117974 also ties after alignment. Copying the movement to cf4 stopped at 108. |
| TTC timer −2 | Star 112 only. |
| US TTC from spawn and US hold-jump with JP menu | Both reached 113 at 121895 versus 121904, then missed the paired red star. The v87 slot-91 report describes the clone failing on JP. |
| TTC g72a −5 | 113 only at 121899. |
| TTC v17, v27 and v37 −1 | Reached 114 at 122032. S4 load RNG index 22288, six calls ahead. |
| TTC −2, g74a −3, v61b −4 | Reached 114 at 122031, 122030, 122029. S4 load indices 22300, 22285, 22323 against 22282. All missed 115. |
| TTC v41 and v44 | Earlier star counters at 122740 and 123935. Castle returns at 122860 and 124057 were one and seven late respectively. The v41 pickup also follows a different route. |
| WMotR v20 and v86 | The v20 movement cut stopped at 118. The v86 WMotR visit substitution passed full CLI verification at 129176. |
| Archived US B3 and BitS cuts | The four-frame cut got 120 without Grand Star. The eight-frame cut missed star 120. |
| US v135 B3 final approach | Replacing JP [128717,128874) with US [128327,128483) ended in dialogue at 129175. The CLI failed Grand Star. |

The V093 split is +9 to star 113 and +12 to 114. The tested hub changes of four RNG calls at a time cannot cancel +6, +18, +3 or +41. For g74a, midlevel_0f absorb tested 3558 perturbations. The best matched the castle position at 122856 with 114 stars against 115. A position-only check would have accepted it.

V099 splits into 1293/1287 from load to star 120, 183/181 to L34, 201/197 for intro dialogue and 299/291 for final dialogue. The remaining frame is before final dialogue. From the post-throw idle at 128717/128327 to dialogue at 128874/128483 takes 157/156. No separate hub saving appeared.

Direct US spawn-to-grab copies at V011, V023, V048 and V071 all missed their first shifted star deadline. These tests left the JP approach intact. The failed copies do not rule out stick realignment.

## Reproduction

Run from venturi in the worktree. The scripts read the shared archives. Trial files stay in a fresh temporary directory.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
R=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs
S=$R/ds_swarm/shared_notes
J=$S/jp_v136_astra_cf4_120star_129176_268096vi.m64
U=$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
D=$(mktemp -d)
python3 tools/venturi_cli.py verify "$J" --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$U" --rom us --expect-stars 120 --expect-grand-star
"$P" tools/test_jp_slack.py
"$P" tools/jp_slack_ledger.py "$S"
"$P" tools/jp_slack_hubs.py "$S"
"$P" tools/jp_slack_inventory.py "$R"
"$P" tools/jp_slack_trials.py "$S" "$D/trials"
python3 tools/venturi_cli.py verify "$D/trials/cand_jp_wmotr21_129249.m64" --rom jp --expect-stars 120 --expect-grand-star
"$P" tools/midlevel_0f.py absorb "$D/trials/cand_g74a_m3f_ttc_rngoff3.m64" \
  --ref "$J" --rom jp --at 122579 --offset 3 --window 90 --check-to 122856 \
  --workers 4 --modes stick1,wiggle2,cam,btn,walkdust --out "$D/diagnostic.m64"
```

## Future bounded micro-stages

These are proposed commands for a separate search-authorized session. They were not launched or dry-run here. Complete repository preflight, inspect the target and audit the JP atlas first. Use one stage at a time. Leave the dry-run flag in place until checks pass, then remove it for that stage. Diagnose after each launch. The JP prefix ends at spawn except V060, which starts at the hub return. Both guide bounds use US coordinates. Verify the next castle return, camera flags and masks before attempting downstream stitching. For V093 the guide is a movement comparison only, since its red-star clone failed on JP.

```bash
stage() {
  local visit=$1 start=$2 first=$3 last=$4 stars=$5 goal=$6
  local prefix="$D/$visit.m64"
  python3 tools/venturi_cli.py slice "$J" --rom jp --frames "$start" --out "$prefix" || return
  python3 tools/venturi_cli.py run engine/atlases/star120_jp.json 5 \
    --rom jp --threads 16 --no-gpu --seed "$prefix" --out "$D/run-$visit" \
    --trial-from "$start" --trial-goal "$goal" --expect-stars "$stars" --dry-run \
    -- --guide-m64 "$U" --guide-from "$first" --guide-to "$last" --max-save-mb 256
}
stage V071 95767 94673 96780 87 stars:87+THI:7+THI:3
stage V023 29987 29904 31041 27 stars:27+BBH:1
stage V002 4477 4532 6685 4 stars:4+CCM:7+CCM:3
stage V005 9313 9313 10363 7 stars:7+CCM:5
stage V048 66523 66235 68063 59 stars:59+LLL:7+LLL:5
stage V011 15877 15839 16699 13 stars:13+WF:1
stage V019 23761 23701 26059 23 stars:23+BOB:7+BOB:2
stage V037 55357 55083 57591 46 stars:46+HMC:7+HMC:2
stage V093 120698 120341 121655 114 stars:114+TTC:7+TTC:6
stage V060 82992 82833 83385 73 stars:73+JRB:6
```

## All 99 visits and the V000 reconciliation

Each ID uses its own ROM's chronological segment_db index. Rows align by ordered star masks, including Castle stars. H/S/G/E are frames from the previous hub return to load, load to spawn, spawn to last pickup, and pickup to hub return. H includes hub stars and transitions. G includes intermediate dances. E includes key fights where applicable. V000 H includes boot. V099 G runs to Grand Star. The endpoints use first_hit from the two SHA-256 pinned references. V036 enters through HMC. The full 80-frame floor is charged even though its net gap is 73.

| JP ID | US ID | Stars | JP | US | Δ | Floor | JP H/S/G/E | US H/S/G/E |
|---|---|---|---:|---:|---:|---:|---|---|
| V000 | V000 | VCUTM S1 | 2619 | 2684 | -65 | 0 | 1785/0/719/115 | 1852/0/717/115 |
| V001 | V001 | CCM S1 | 1552 | 1552 | +0 | 0 | 709/44/682/117 | 709/44/682/117 |
| V002 | V002 | CCM 100c CCM S3 | 2606 | 2562 | +44 | pool | 253/53/2187/113 | 252/44/2153/113 |
| V003 | V003 | CCM S2 | 909 | 892 | +17 | pool | 252/44/490/123 | 252/44/480/116 |
| V004 | V004 | CCM S4 | 1331 | 1327 | +4 | pool | 252/48/915/116 | 252/44/915/116 |
| V005 | V005 | CCM S5 | 1497 | 1464 | +33 | pool | 252/44/1083/118 | 252/44/1050/118 |
| V006 | V006 | CCM S6 | 581 | 573 | +8 | pool | 252/52/161/116 | 252/44/161/116 |
| V007 | V007 | PSS S1 | 1234 | 1234 | +0 | 0 | 396/0/722/116 | 396/0/722/116 |
| V008 | V008 | BITDW S1 | 1412 | 1410 | +2 | 0 | 299/0/951/162 | 299/0/951/160 |
| V009 | V009 | TOTWC S1 | 739 | 744 | -5 | 0 | 61/0/561/117 | 61/0/566/117 |
| V010 | V010 | PSS S2 | 1013 | 1013 | +0 | 0 | 301/0/596/116 | 301/0/596/116 |
| V011 | V011 | WF S1 | 1383 | 1360 | +23 | 0 | 340/44/883/116 | 340/44/860/116 |
| V012 | V012 | WF S2 | 714 | 714 | +0 | 0 | 252/44/305/113 | 252/44/305/113 |
| V013 | V013 | WF S3 | 631 | 631 | +0 | 0 | 252/44/221/114 | 252/44/221/114 |
| V014 | V014 | WF 100c WF S4 | 1846 | 1835 | +11 | 0 | 252/44/1435/115 | 252/44/1424/115 |
| V015 | V016 | WF S6 | 571 | 571 | +0 | 0 | 252/44/162/113 | 252/44/162/113 |
| V016 | V015 | WF S5 | 674 | 674 | +0 | 0 | 252/44/263/115 | 252/44/263/115 |
| V017 | V017 | BOB S6 | 885 | 870 | +15 | 0 | 443/44/392/6 | 432/44/388/6 |
| V018 | V018 | BOB S1 | 1268 | 1295 | -27 | 0 | 204/44/897/123 | 204/44/932/115 |
| V019 | V019 | BOB 100c BOB S2 | 2791 | 2769 | +22 | 0 | 252/44/2380/115 | 252/44/2358/115 |
| V020 | V021 | BOB S4 | 1259 | 1259 | +0 | 0 | 252/44/848/115 | 252/44/848/115 |
| V021 | V020 | BOB S3 | 834 | 834 | +0 | 0 | 252/44/422/116 | 252/44/422/116 |
| V022 | V022 | BOB S5 | 1048 | 1048 | +0 | 0 | 252/44/638/114 | 252/44/638/114 |
| V023 | V023 | BBH S1 | 1907 | 1842 | +65 | 0 | 590/0/1201/116 | 589/0/1137/116 |
| V024 | V024 | BBH S4 | 1389 | 1388 | +1 | 0 | 375/0/898/116 | 375/0/897/116 |
| V025 | V028 | BBH S5 | 1193 | 1193 | +0 | 0 | 375/0/701/117 | 375/0/701/117 |
| V026 | V025 | BBH S3 | 850 | 850 | +0 | 0 | 375/0/358/117 | 375/0/358/117 |
| V027 | V027 | BBH 100c BBH S2 | 2892 | 2874 | +18 | 0 | 443/0/2332/117 | 439/0/2318/117 |
| V028 | V026 | BBH S6 | 1289 | 1289 | +0 | 0 | 375/0/799/115 | 375/0/799/115 |
| V029 | V029 | DDD 100c DDD S3 | 4413 | 4399 | +14 | 0 | 1644/45/2607/117 | 1642/44/2596/117 |
| V030 | V031 | DDD S4 | 1392 | 1392 | +0 | 0 | 258/44/977/113 | 258/44/977/113 |
| V031 | V030 | DDD S2 | 1204 | 1204 | +0 | 0 | 258/44/789/113 | 258/44/789/113 |
| V032 | V032 | DDD S6 | 1505 | 1505 | +0 | 0 | 258/44/1090/113 | 258/44/1090/113 |
| V033 | V033 | DDD S1 | 1295 | 1295 | +0 | 0 | 258/44/876/117 | 258/44/876/117 |
| V034 | V034 | DDD S5 | 871 | 871 | +0 | 0 | 300/44/414/113 | 300/44/414/113 |
| V035 | V035 | BITFS S1 | 2901 | 2890 | +11 | 0 | 223/0/1340/1338 | 223/0/1340/1327 |
| V036 | V036 | CASTLE S4 CASTLE S1 COTMC S1 | 2538 | 2465 | +73 | 80 | 1258/44/1123/113 | 1283/44/1025/113 |
| V037 | V037 | HMC 100c HMC S2 | 2957 | 2935 | +22 | 0 | 268/53/2520/116 | 267/44/2508/116 |
| V038 | V038 | HMC S1 | 713 | 713 | +0 | 0 | 267/44/286/116 | 267/44/286/116 |
| V039 | V039 | HMC S3 | 784 | 784 | +0 | 0 | 267/44/470/3 | 267/44/470/3 |
| V040 | V040 | HMC S4 | 732 | 732 | +0 | 0 | 223/44/462/3 | 223/44/462/3 |
| V041 | V041 | HMC S5 | 732 | 732 | +0 | 0 | 223/44/462/3 | 223/44/462/3 |
| V042 | V042 | HMC S6 | 732 | 732 | +0 | 0 | 223/44/462/3 | 223/44/462/3 |
| V043 | V043 | CASTLE S5 LLL S3 | 1301 | 1299 | +2 | 0 | 741/44/402/114 | 739/44/402/114 |
| V044 | V044 | LLL S6 | 887 | 887 | +0 | 0 | 245/44/483/115 | 245/44/483/115 |
| V045 | V045 | LLL S4 | 615 | 615 | +0 | 0 | 245/44/212/114 | 245/44/212/114 |
| V046 | V046 | LLL S1 | 814 | 814 | +0 | 0 | 245/44/411/114 | 245/44/411/114 |
| V047 | V047 | LLL S2 | 931 | 931 | +0 | 0 | 245/44/527/115 | 245/44/527/115 |
| V048 | V048 | LLL 100c LLL S5 | 2262 | 2233 | +29 | 0 | 245/44/1857/116 | 245/44/1828/116 |
| V049 | V049 | SSL S1 | 864 | 864 | +0 | 0 | 315/44/390/115 | 315/44/390/115 |
| V050 | V050 | SSL S5 | 1255 | 1255 | +0 | 0 | 247/44/849/115 | 247/44/849/115 |
| V051 | V051 | SSL S3 | 723 | 723 | +0 | 0 | 247/44/319/113 | 247/44/319/113 |
| V052 | V052 | SSL 100c SSL S6 | 2547 | 2536 | +11 | 0 | 247/44/2142/114 | 247/44/2131/114 |
| V053 | V053 | SSL S2 | 573 | 572 | +1 | 0 | 247/45/168/113 | 247/44/168/113 |
| V054 | V054 | SSL S4 | 1679 | 1756 | -77 | 0 | 247/44/1272/116 | 247/44/1349/116 |
| V055 | V055 | JRB S1 | 1586 | 1586 | +0 | 0 | 547/44/881/114 | 547/44/881/114 |
| V056 | V056 | JRB 100c JRB S4 | 2544 | 2533 | +11 | 0 | 252/44/2132/116 | 252/44/2121/116 |
| V057 | V057 | JRB S2 | 1130 | 1130 | +0 | 0 | 252/44/721/113 | 252/44/721/113 |
| V058 | V058 | JRB S3 | 982 | 982 | +0 | 0 | 298/44/524/116 | 298/44/524/116 |
| V059 | V059 | JRB S5 | 613 | 717 | -104 | 0 | 252/44/195/122 | 252/44/306/115 |
| V060 | V060 | JRB S6 | 670 | 665 | +5 | 0 | 257/44/256/113 | 252/44/256/113 |
| V061 | V061 | SA S1 | 1548 | 1548 | +0 | 0 | 247/0/1188/113 | 247/0/1188/113 |
| V062 | V062 | TTM S1 | 1095 | 1095 | +0 | 0 | 629/44/305/117 | 629/44/305/117 |
| V063 | V063 | TTM S2 | 1179 | 1181 | -2 | 0 | 248/44/884/3 | 248/44/886/3 |
| V064 | V064 | TTM 100c TTM S3 | 2809 | 2794 | +15 | 0 | 201/45/2450/113 | 200/44/2437/113 |
| V065 | V065 | TTM S4 | 565 | 565 | +0 | 0 | 248/44/157/116 | 248/44/157/116 |
| V066 | V066 | TTM S5 | 682 | 682 | +0 | 0 | 248/44/277/113 | 248/44/277/113 |
| V067 | V067 | TTM S6 | 561 | 561 | +0 | 0 | 248/44/154/115 | 248/44/154/115 |
| V068 | V068 | CASTLE S2 THI S2 | 1264 | 1257 | +7 | 0 | 743/44/361/116 | 736/44/361/116 |
| V069 | V071 | THI S4 | 910 | 910 | +0 | 0 | 264/44/489/113 | 264/44/489/113 |
| V070 | V069 | THI S1 | 1119 | 1119 | +0 | 0 | 264/44/697/114 | 264/44/697/114 |
| V071 | V070 | THI 100c THI S3 | 2716 | 2595 | +121 | 0 | 329/44/2228/115 | 329/44/2107/115 |
| V072 | V073 | THI S6 | 1591 | 1630 | -39 | 0 | 264/44/1169/114 | 264/44/1208/114 |
| V073 | V072 | THI S5 | 1191 | 1191 | +0 | 0 | 329/44/703/115 | 329/44/703/115 |
| V074 | V076 | SL S1 | 740 | 637 | +103 | 0 | 351/47/229/113 | 252/44/228/113 |
| V075 | V078 | SL S3 | 567 | 567 | +0 | 0 | 252/44/156/115 | 252/44/156/115 |
| V076 | V079 | SL S4 | 769 | 769 | +0 | 0 | 252/44/356/117 | 252/44/356/117 |
| V077 | V077 | SL S2 | 756 | 756 | +0 | 0 | 252/44/345/115 | 252/44/345/115 |
| V078 | V074 | SL 100c SL S5 | 1684 | 1755 | -71 | 0 | 252/44/1274/114 | 342/44/1255/114 |
| V079 | V075 | SL S6 | 718 | 718 | +0 | 0 | 252/44/301/121 | 252/44/301/121 |
| V080 | V080 | WDW S3 | 1349 | 1349 | +0 | 0 | 430/44/759/116 | 430/44/759/116 |
| V081 | V081 | WDW S1 | 754 | 754 | +0 | 0 | 251/44/342/117 | 251/44/342/117 |
| V082 | V082 | WDW S4 | 623 | 623 | +0 | 0 | 252/44/214/113 | 252/44/214/113 |
| V083 | V083 | WDW S6 | 796 | 796 | +0 | 0 | 252/44/387/113 | 252/44/387/113 |
| V084 | V084 | WDW 100c WDW S5 | 2100 | 2089 | +11 | 11 | 252/44/1688/116 | 252/44/1677/116 |
| V085 | V085 | WDW S2 | 770 | 770 | +0 | 0 | 251/44/359/116 | 251/44/359/116 |
| V086 | V086 | CASTLE S3 RR 100c RR S6 | 2883 | 2858 | +25 | 25 | 758/44/1965/116 | 744/44/1954/116 |
| V087 | V087 | RR S2 | 1058 | 1058 | +0 | 0 | 273/44/626/115 | 273/44/626/115 |
| V088 | V091 | RR S5 | 678 | 678 | +0 | 0 | 273/44/243/118 | 273/44/243/118 |
| V089 | V088 | RR S4 | 768 | 745 | +23 | 23 | 273/44/331/120 | 273/44/308/120 |
| V090 | V089 | RR S1 | 857 | 857 | +0 | 0 | 273/44/425/115 | 273/44/425/115 |
| V091 | V090 | RR S3 | 992 | 992 | +0 | 0 | 273/44/558/117 | 273/44/558/117 |
| V092 | V092 | TTC S3 | 633 | 633 | +0 | 0 | 321/44/152/116 | 321/44/152/116 |
| V093 | V093 | TTC 100c TTC S6 | 1759 | 1738 | +21 | 16 | 267/44/1335/113 | 267/44/1314/113 |
| V094 | V094 | TTC S4 | 713 | 713 | +0 | 0 | 267/44/287/115 | 267/44/287/115 |
| V095 | V095 | TTC S1 | 589 | 589 | +0 | 0 | 267/44/161/117 | 267/44/161/117 |
| V096 | V096 | TTC S2 | 602 | 602 | +0 | 0 | 267/44/178/113 | 267/44/178/113 |
| V097 | V097 | TTC S5 | 631 | 631 | +0 | 0 | 267/44/204/116 | 267/44/204/116 |
| V098 | V098 | WMOTR S1 | 1475 | 1475 | +0 | 0 | 270/0/1089/116 | 270/0/1089/116 |
| V099 | V099 | BITS S1 | 3020 | 2999 | +21 | 20 | 424/0/2596/0 | 424/0/2575/0 |

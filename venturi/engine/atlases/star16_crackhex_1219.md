# Crackhex 16-Star SBLJless TAS (`12:19.92`) — Full Timestamped Route & Tricks Breakdown

- **Source Video:** [`16starCrackhex.webm`](file:///workspaces/sm64-combined/16starCrackhex.webm) (4K 60fps AV1, `12:44.7` total video length; **`12:19.92`** RTA timing)
- **Authors:** Crackhex (lead), Tjk113, AlexPalix1, Mickey/VIS, IsaacA, Plush, Manama, Snark, Nahoc, Xander, Krithalith, Frame, FeijoadaMolhada, Dabs, TylerKehne, et al. (published Mar 7, 2022)
- **ROM / Ruleset:** **JP** ROM (`16 Stars SBLJless` — Backwards Long Jumps **allowed**, **Side-BLJs banned**; category requires **MIPS clip** into DDD, so MIPS star is left uncollected and DDD cannot be skipped)
- **Companion Atlas:** [`star16_crackhex.json`](file:///workspaces/sm64-combined/sm64-AI-binds/venturi/engine/atlases/star16_crackhex.json)

---

## Executive Summary: How This Route Differs from `star16.json` (`6943M`)

Compared to the classic 2011 `6943M` 16-star route encoded in `atlases/star16.json`, this route is **~1 minute 8 seconds faster** (`12:19.92` vs `13:28.40`) due to five structural breakthroughs:

1. **Complete Key 1 Skip (No BitDW, No Bowser 1!):** After 4 early stars (1× JRB + 3× WF), Mario selects **Save & Quit** (`02:50`) to warp back to Castle Grounds, performs **Moat Warp BLJ** (`03:00–03:05`, `BLJ into VC`) into *Vanish Cap Under the Moat* (`LEVEL_VCUTM`), falls into the pit (`03:18`) to respawn underwater at the Castle Grounds moat grate (`03:20`), and **swims straight through the underwater Moat Door into the flooded Castle Basement with 0 Keys** (`03:25`).
2. **Skips BoB, CCM, and PSS Completely:** Opens with **Lobby Red Stairs BLJ into JRB** (`01:05–01:10`) past the 3-star door at `0★` to grab JRB's *Blast to the Stone Pillar* (`7"63`) via Pillar Cannonless, then grabs 3 WF stars (`Blast Away the Wall`, `Caged Island`, `Wild Blue`) while skipping Whomp King entirely.
3. **Heavy Basement Star Farming (`11★` in Basement + Toad):** Uses fast basement stars (3× SSL, 4× LLL, 3× HMC) plus **Basement Toad** (at `12★`) to hit `15★` without ever leaving the basement.
4. **Key-1-less Basement Escape via BitFS `Exit Course`:** Because Key 1 was never collected, the Basement → Lobby key door is locked. After beating Bowser 2 and collecting Key 2 (`10:46`), Mario jumps back into the BitFS warp (`10:50`) and immediately pauses → **`Exit Course`** (`10:53`), teleporting straight onto the Castle Lobby sun carpet (`10:56`)!
5. **BitS Double Ferris-Wheel BLJ Skip (`22"87`, `-149f`):** Dabs + TylerKehne's ~5-second skip BLJs off the first BitS Ferris wheel straight to the second Ferris wheel, and off the second Ferris wheel straight into the BitS pipe (`11:32–11:42`).

---

## Chronological Timestamped Route Table

All timestamps (`MM:SS`) correspond directly to `16starCrackhex.webm`. Official single-star times (excluding text & pauses) are from Crackhex's description.

| # | Video Time | Stage / Leg | Star / Goal | Official Time | State After | Key Trick(s) & Ukikipedia / `venturi` Mapping |
| :-: | :--- | :--- | :--- | :-: | :-: | :--- |
| — | `00:00 – 00:52` | Boot / Intro | File Select → Pipe Spawn | — | `0★ 0k` | JP boot/text intro (~52s video time to controllable Mario). |
| — | `00:52 – 01:02` | Castle Grounds | Enter Castle | `-1f` | `0★ 0k` | **Lakitu Skip** (right hill → long jump across bridge into door). Directive: `Tech::LakituSkip`. |
| — | `01:04 – 01:12` | Castle Lobby | **BLJ into JRB** | `-1f` | `0★ 0k` | **Lobby East Stairs BLJ** through the **3-star JRB door** (`[1075, 205, -229]`) at 0★. |
| **1** | `01:12 – 01:26` | **JRB** (Act 1) | **Blast to the Stone Pillar** | `7"63` | `1★ 0k` | **JRB Pillar Cannonless** (dive across water onto rock → steep pillar jump/kick to box platform without cannon). Directives: `Jrb::PillarCannonless`, `Jrb::PillarHyper`. |
| — | `01:28 – 01:40` | Castle Lobby | JRB → WF 1★ Door | `-8f` | `1★ 0k` | Optimized lobby movement across to WF 1-star door (`[256, 0, -1074]`). |
| **2** | `01:40 – 01:56` | **WF** (Act 1) | **Blast Away the Wall** | `5"50` (`-1f`) | `2★ 0k` | **WF Cannonless** (tree/ledge → wall-kick clip into the breakable wall star). Directive: `Wf::Cless`. |
| **3** | `02:02 – 02:20` | **WF** (Act 1) | **Fall onto the Caged Island** | `8"90` (`-1f`) | `3★ 0k` | **Owlless** (ramp → tower/wall kick straight into floating cage, skipping Hoot). Directive: `Owlless::Cage`. |
| **4** | `02:28 – 02:46` | **WF** (Act 1) | **Shoot into the Wild Blue** | `9"16` (`-1f`) | `4★ 0k` | **Cannonless Wild Blue** (no SBLJ; tree → ramp → platform wall-kick onto pole ledge). |
| — | `02:50 – 02:58` | Star Menu → Grounds | **Save & Quit** | — | `4★ 0k` | Picks 2nd option (`Save & Quit`) on star screen → instant reload into Castle Grounds. |
| — | `02:58 – 03:05` | Castle Grounds | **BLJ into VC (Moat Warp)** | `-5f` | `4★ 0k` | **Moat Warp BLJ**: BLJ up the 71.6° moat bank (`[3442, -166, 787]`) → wall stall (`[932, 717, -71]`) → walking frame across moat into undrained VCutM warp (`[-3379, -815, -2025]`). Directive: `Tech::MoatWarpBlj` (`OBRRT_MOATWARP=1`). |
| — | `03:06 – 03:20` | **VCutM** (`L18`) | Pit Exit to Moat Grate | — | `4★ 0k` | Drops down VC slide onto checkerboard platforms → drops into void (`03:18`) → exits at Castle Grounds underwater moat grate (`03:20`). |
| — | `03:20 – 03:46` | Moat → Basement | **Key 1 Skip (Moat Door)** → SSL | `-21f` | `4★ 0k` | Swims underwater from moat grate straight through **Moat Door** (`03:25`) into flooded Basement moat room (`03:28`) with **0 Keys**, swims through moat room → wood door (`03:38`) → SSL wall (`03:46`). |
| **5** | `03:46 – 04:04` | **SSL** (Act 1) | **Inside the Ancient Pyramid** | `11"63` (`-1f`) | `5★ 0k` | **SSL Pyramid Bomb Clip**: grabs Bob-omb near spawn (`03:51`), carries it up pyramid slope (`03:56`), clips into upper pyramid warp (`03:57`), spawns right beside cage star (`03:59`). Directive: `bombclip`. |
| **6** | `04:12 – 04:26` | **SSL** (Act 1) | **Shining Atop the Pyramid** | `5"87` | `6★ 0k` | Direct quicksand-skip long-jump chain straight up the pyramid side to the top star. |
| **7** | `04:32 – 04:54` | **SSL** (Act 1) | **In the Talons of the Big Bird** | `13"07` (`-5f`) | `7★ 0k` | **Pillar Klepto Hit**: climbs/kicks off brick pillar (`04:40`) to hit Klepto midair (`04:42`), dives to catch dropped star (`04:50`). Directive: `Klepto::*`. |
| — | `04:58 – 05:04` | Basement | SSL → LLL Painting | `-1f` / `-3f` | `7★ 0k` | Fast transition + timer manip entering LLL. |
| **8** | `05:04 – 05:24` | **LLL** (Act 1) | **Boil the Big Bully** | `14"10` (`-4f`) | `8★ 0k` | Fast lava-boost / dive routing directly to Big Bully platform and quick knock-off. Directive: `BigBully::*`. |
| **9** | `05:34 – 05:50` | **LLL** (Act 1) | **Red-Hot Log Rolling** | `7"37` (`-1f`) | `9★ 0k` | Direct jump/lava-boost to rolling log bridge and star. |
| **10** | `05:56 – 06:16` | **LLL** (Act 1) | **8-Coin Puzzle with 15 Pieces** | `13"27` | `10★ 0k` | Tight 8 red-coin sweep on the Bowser sliding puzzle. Directive: `RedCoin::Next`. |
| **11** | `06:24 – 06:48` | **LLL** (Act 1) | **Hot-Foot-It Into the Volcano** | `15"93` (`-3f, +4f pause`) | `11★ 0k` | Fast volcano entry (`06:34`) → interior wall-kick climb straight up to the star (`06:40–06:44`), skipping outer spiral. |
| — | `06:52 – 07:02` | Basement | LLL → HMC Pool | `-2f` | `11★ 0k` | Fast swim/jump into HMC metal pool. |
| **12** | `07:02 – 07:18` | **HMC** (Act 1) | **A-Maze-ing Emergency Exit** | `10"67` | `12★ 0k` | Direct corridor dive/long-jump through toxic-maze entry to emergency exit star. |
| **13** | `07:24 – 07:34` | Basement (HMC Room) | **Basement Toad Star** | — | `13★ 0k` | Talks to HMC-room Toad immediately upon reaching 12★ (`bhvToadMessage`, save flag bit `16777216`). Directive: `Npc::Talk`. |
| **14** | `07:38 – 08:00` | **HMC** (Act 1) | **Watch for Rolling Rocks** | `12"80` (`-18f`) | `14★ 0k` | **Frame's Ledgegrab Skip** (`07:54`): dives/wall-kicks straight into the rolling-rocks alcove without grabbing the ledge (-10f skip). |
| **15** | `08:06 – 08:30` | **HMC** (Act 1) | **Swimming Beast in the Cavern** | `14"67` (`-1f`) | `15★ 0k` | **Dorrie-less Cavern Drop** (`08:20–08:26`): drops straight from upper red-grating doorway down onto the underground lake's central island, skipping Dorrie entirely. |
| — | `08:36 – 09:04` | Basement (`15★ 0k`) | **MIPS Grab + Double MIPS Clip** | `-1f`, `-5f` | `15★ 0k` | Grabs MIPS (`08:44`), drops after dialog (leaving MIPS star uncollected), re-grabs MIPS, clips through **wood door** (`08:54`, `Tech::MipsDoor1Clip`) and **30-star door** (`08:59`, `Tech::MipsClip`) straight into DDD painting (`09:02`). |
| **16** | `09:04 – 09:40` | **DDD** (Act 1) | **Board Bowser's Sub** | `29"70` (`-62.5f`) | `16★ 0k` | Fast Area 1 tunnel swim (`09:08–09:18`) → Area 2 **Switchless Sub Water Jump** (`09:33–09:35`): leaps directly from water onto the submarine deck, skipping the purple `!` switch. |
| — | `09:44 – 09:48` | Basement (`Post-Sub`) | DDD → BitFS Warp | `-3f` | `16★ 0k` | DDD painting moves back → drops into BitFS trap hole. |
| — | `09:48 – 10:06` | **BitFS** (`L19`) | **Bowser in the Fire Sea** | `17"50` (`+6f pause`) | `16★ 0k` | **BitFS Pole-Cage Clip** (`09:57–10:04`): skips elevator by jumping off metal slope onto cage pole, climbing yellow grate, and clipping straight to the BitFS pipe (`10:05`). |
| — | `10:08 – 10:48` | **Bowser 2** (`L33`) | Defeat Bowser 2 → **Key 2** | — | `16★ 1k (Key 2)` | Fast single bomb throw (`10:24`) → Key 2 collected in Basement (`10:46`). **Note:** `st.keys == 1` in `venturi` (popcount of Key 1 + Key 2), with `SAVE_FLAG_HAVE_KEY_2 (32)` set! |
| — | `10:48 – 10:56` | Basement → BitFS → Lobby | **BitFS Exit-Course Teleport** | — | `16★ 1k (Key 2)` | Jumps back into BitFS (`10:50`) → immediately pauses & picks **`Exit Course`** (`10:53`) → warps straight to Castle Lobby (`10:56`), bypassing the still-locked Key 1 Basement door! |
| — | `10:56 – 11:18` | Lobby → Upstairs (`2F/3F`) | Key 2 Door + **Upstairs BLJs** | `-7f` | `16★ 1k (Key 2)` | Unlocks Upstairs Key Door (`10:58–11:02`) → 2F stair/carpet jump (`11:04–11:07`) → **50-Star Door BLJ** (`11:10–11:13`, `Tech::Door50Blj`) → **Endless Stairs BLJ** (`11:14–11:16`, `Tech::EndlessStairsBlj`) → BitS warp (`11:18`). |
| — | `11:18 – 11:44` | **BitS** (`L21`) | **Bowser in the Sky** | `22"87` (`-149f`) | `16★ 1k (Key 2)` | **Dabs + TylerKehne Double Ferris-Wheel BLJ Skip** (`11:32–11:42`): BLJs off `BitSFerrisBLJ1` (`[-1233, -1085, -629]`) straight up to `BitSFerrisBLJ2` (`[2595, 5441, -921]`), then BLJs straight into `BitSPipe` (`[351, 6652, -6030]`), skipping ~5s of middle/late BitS. |
| — | `11:44 – 12:24` | **Bowser 3** (`L34`) | Defeat Bowser 3 → Grand Star | — | `16★ 1k (WIN)` | 3 fast bomb throws (`11:54`, `12:00`, `12:08`) → Grand Star collected at `12:22` (`12:19.92` RTA). |

---

## Codebase / `venturi` Engine Notes for Running This Route

When running `star16_crackhex.json` in `venturi`, keep these four engine details in mind:

1. **`st.keys` is a popcount (`0`, `1`, `2`), NOT a bitmask!** (See `core/src/read.rs:101`.) Because Key 1 is skipped, Mario enters Basement/DDD/BitFS/Bowser 2 with **`st.keys == 0`**, and after beating Bowser 2 has **`st.keys == 1`** (Key 2 only). `star16_crackhex.json` sets `key_save_mask: 16608` (adding `SAVE_FLAG_HAVE_KEY_2 = 32` to `star16.json`'s `16576`) so Key 2 buckets never collide with Key 1 buckets, and gates post-Bowser-2 stages on `min_keys: 1`.
   - *Codebase gotcha to watch:* `scattershot/src/objectives/bosses.rs:706` currently checks `LEVEL_BOWSER_2 => st.keys >= 2` (assuming Key 1 was already collected). For full 1-Key/Key-2-only support in boss-completion checks, that should check `SAVE_FLAG_HAVE_KEY_2` instead of `st.keys >= 2`.
2. **Moat Warp requires `OBRRT_MOATWARP=1`:** `Tech::MoatWarpBlj` (`objectives/src/extra/tech/moatwarp.rs`) checks both `enabled("moatwarp")` AND `OBRRT_MOATWARP=1` env var.
3. **Already-implemented directives that directly power this route:** `Tech::LakituSkip`, `Jrb::PillarCannonless`, `Jrb::PillarHyper`, `Wf::Cless`, `Owlless::Cage`, `Tech::MoatWarpBlj`, `bombclip`, `Klepto::*`, `BigBully::*`, `RedCoin::Next`, `Npc::Talk`, `Tech::MipsDoor1Clip`, `Tech::MipsClip`, `Tech::Door50Blj`, `Tech::EndlessStairsBlj`.
4. **Gaps / future directives if exploring from scratch (not yet dedicated tech directives):** Lobby Red Stairs BLJ into JRB 3-star door, Save & Quit menu transition from WF star screen, VCutM pit-exit → underwater Moat Door swim, Frame's HMC Rolling Rocks ledgegrab skip, BitFS pole-cage clip, BitFS `Exit Course` menu warp, and BitS Double Ferris-Wheel BLJ (all have dedicated `Lens`/`Side` lenses in `star16_crackhex.json` so speedup/P2P seeding preserves them cleanly).

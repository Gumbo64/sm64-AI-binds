# SM64 RAM map used by jp_core / venturi_cli (WASM linear-memory offsets)

Generated from `tools/jp_port/jp_core.py` (`JP` / `US` dicts, sourced from `core/src/layout/{us,jp}.rs` + `sm64.map`).
Read with `jc.read_*(base, ADDR)` where `base = jc._base_ptr(game)`. These are WASM offsets, not N64 addresses.

## Globals

| Symbol | JP | US |
|---|---|---|
| `gCamera` | `0xa9e614` | `0xb098d4` |
| `gCameraMovementFlags` | `0xa9e60e` | `0xb098ce` |
| `gCourseDoneMenuTimer` | `0xa9ed40` | `0xb0a000` |
| `gCurrActNum` | `0xa9e49e` | `0xb0975e` |
| `gCurrAreaIndex` | `0xa9e496` | `0xb09756` |
| `gCurrCourseNum` | `0xa9e49c` | `0xb0975c` |
| `gCurrLevelNum` | `0x7b7ee2` | `0x7ba0a2` |
| `gCurrSaveFileNum` | `0x7b7ee0` | `0x7ba0a0` |
| `gDialogBoxState` | `0xa9ed15` | `0xb09fd5` |
| `gDialogID` | `0x7baf48` | `0x7bd208` |
| `gDialogLineNum` | `0x7baf4a` | `0x7bd20a` |
| `gGlobalTimer` | `0xa9ebd4` | `0xb09e94` |
| `gLakituState` | `0xa9e508` | `0xb097c8` |
| `gLastDialogPageStrPos` | `0xa9ed1a` | `0xb09fda` |
| `gLastDialogResponse` | `0xa9ed1e` | `0xb09fde` |
| `gMarioStates` | `0xa9ed50` | `0xb0a010` |
| `gMenuMode` | `0x7baf50` | `0x7bd210` |
| `gObjectPool` | `0xb1f7d0` | `0xb8ca90` |
| `gRandomSeed16` | `0xa9ac60` | `0xb05f20` |
| `gRedCoinsCollected` | `0xa9ed38` | `0xb09ff8` |
| `gSaveBuffer` | `0xb8a6a0` | `0xbf7b70` |
| `sActSelectorMenuTimer` | `0xb58798` | `0xbc5c58` |
| `sCSideButtonYaw` | `0xa9e698` | `0xb09958` |
| `sCurrPlayMode` | `0xa9ee2c` | `0xb0a0ec` |
| `sInitSelectedActNum` | `0xb58792` | `0xbc5c52` |
| `sLoadedActNum` | `0xb58795` | `0xbc5c55` |
| `sSelectableStarIndex` | `0xb58793` | `0xbc5c53` |
| `sSelectionFlags` | `0xa9e69a` | `0xb0995a` |
| `sTransitionTimer` | `0xa9ee44` | `0xb0a104` |
| `sWarpDest` | `0xa9ee34` | `0xb0a0f4` |
| `gPaintingMarioYEntry` | `0xb1f064` | `0xb8a324` |
| `gTimeStopState` | `0xb1f0b8` | `0xb8c37c` |
| `gTTCSpeedSetting` | `0xb43644` | `0xbb0904` |
| `gLastCompletedCourseNum` | `0xb501f0` | `0xbbd4b0` |
| `sSwimStrength` | `0x7bc3b8` | `0x7be738` |

## MarioState field offsets (add to `gMarioStates`)

| Field | Offset |
|---|---|
| `action` | `0xc` (12) |
| `actionState` | `0x18` (24) |
| `actionTimer` | `0x1a` (26) |
| `faceAngle` | `0x2c` (44) |
| `flags` | `0x4` (4) |
| `forwardVel` | `0x54` (84) |
| `health` | `0xae` (174) |
| `heldObj` | `0x7c` (124) |
| `numCoins` | `0xa8` (168) |
| `numLives` | `0xad` (173) |
| `numStars` | `0xaa` (170) |
| `pos` | `0x3c` (60) |
| `prevNumStarsForDialog` | `0xb8` (184) |
| `slideVelX` | `0x58` (88) |
| `slideYaw` | `0x38` (56) |
| `vel` | `0x48` (72) |

## Object fields (object `i` lives at `gObjectPool + i*0x260`, 240 slots)

| Field | Offset |
|---|---|
| `activeFlags` | `0x74` |
| `behavior` | `0x20c` |
| `oAction` | `0x14c` |
| `oBehParams` | `0x188` |
| `oInteractType` | `0x130` |
| `oPosX` | `0xa0` |
| `oPosY` | `0xa4` |
| `oPosZ` | `0xa8` |
| `hitboxRadius` / `hitboxHeight` | `0x1f8` / `0x1fc` |
| `hurtboxRadius` / `hurtboxHeight` | `0x200` / `0x204` |
| `hitboxDownOffset` | `0x208` |

## Save file (`gSaveBuffer + (file-1)*0x70`)

| Field | Offset | Notes |
|---|---|---|
| `flags` | `+0x08` (u32) | caps/keys/doors; bits 24..30 = castle secret stars (Toad 1-3, MIPS 1-2) |
| `courseStars[0..24]` | `+0x0c + (course-1)` (u8) | bit i = star i+1; bit 7 = cannon open |

## Interaction types (`oInteractType`, 0x130)

`0x2` GRABBABLE, `0x8` DAMAGE, `0x10` COIN, `0x40` POLE, `0x80` KOOPA, `0x200` BREAKABLE (also `!` boxes: behParams 2nd byte = contents, 9 = 1-up, 10+ = star), `0x1000` STAR_OR_KEY, `0x2000` WARP, `0x8000` BOUNCE_TOP (Goombas incl. Huge), `0x800000` TEXT (signs)

## Behaviours seen often on JP (`bhv` at 0x20c, low 24 bits)

| JP bhv | Meaning (verified live) |
|---|---|
| `0x7f8a10` | bhvStar | 
| `0x7f5230` / `0x7f5250` | spawned star (exit / no exit) |
| `0x7f61d0` | Bowser key |
| `0x7f6200` | Grand Star |
| `0x7f9420` | Goomba (Huge Goomba in THI, 5c blue coin) |
| `0x7f93d0` | Fly Guy (2 coins) |
| `0x7f6e20` | `!` box (exclamation box) |
| `0x7f9250` | Koopa (green Koopas and Koopa the Quick share it; tell them apart by behParams) |
| `0x7f8a90` | yellow coin |
| `0x7f7170` | blue coin (5 coins; THI L13A3) |
| `0x7f5380` | coin-formation child coin |
| `0x7f51d0` | warp pipe |

#!/usr/bin/env python3
"""US -> JP .m64 Transpiler & Per-Visit Phase-Syncer for tasvideos-7310M-120star.m64.

Stages:
  Stage 1: Optimal 1579f JP boot + Lockstep US/JP dual-engine replay with live
           dialog A/B mashing, paired DIALOG_ACTS / gTimeStopState sync,
           generic NPC/Sign A->B button swap (handles Toad 3 DIALOG_083), and
           busy/transition/save-menu/act-select sync.
  Stage 2: Automated entry-frame phase & micro-RNG recovery search for diverged
           visits (parallelized across CPU cores with zero-instantiation copy_to):
             - Pure entry-frame wait w = 1..63f (0..180f for TTC) on Save Menu /
               Hub idle / Warp entry (shifts gGlobalTimer + object phase).
             - Harmless micro-RNG jitter (1..16 PRNG steps + optional wait, or
               fade/entry button jitter 1..16f) to recover RNG-sensitive visits.
  Outputs under tools/jp_port/:
    - 7310M-120star-jp-stage12.m64 : 100% pure continuous power-on JP .m64
    - sync_report.json             : Complete continuous + 109-visit Stage 1+2 report
    - repairs/<idx>_<lvl>_s<star>.{bin,json} : JP entry savestate + US reference
      trajectory for every visit that STILL fails after Stage 1+2.
"""
import argparse
import concurrent.futures
import ctypes
import glob
import json
import math
import os
import struct
import time
from sm64_binds import SM64GameGenerator, GamePad

# ---------------------------------------------------------------------------
# Paths & ROMs
# ---------------------------------------------------------------------------
BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
ROUTE_JSON = os.path.join(BASE_DIR, "docs/star120_7310m_route.json")
OUT_DIR = os.path.join(BASE_DIR, "tools/jp_port")
REPAIRS_DIR = os.path.join(OUT_DIR, "repairs")

# ---------------------------------------------------------------------------
# Exact RAM addresses (core/src/layout/{us,jp}.rs + build/*/sm64.map)
# ---------------------------------------------------------------------------
US = dict(
    gCamera=0xb098d4,
    gCameraMovementFlags=0xb098ce,
    gCourseDoneMenuTimer=0xb0a000,
    gCurrActNum=0xb0975e,
    gCurrAreaIndex=0xb09756,
    gCurrCourseNum=0xb0975c,
    gCurrLevelNum=0x7ba0a2,
    gCurrSaveFileNum=0x7ba0a0,
    gDialogBoxState=0xb09fd5,
    gDialogID=0x7bd208,
    gDialogLineNum=0x7bd20a,
    gGlobalTimer=0xb09e94,
    gLakituState=0xb097c8,
    gLastDialogPageStrPos=0xb09fda,
    gLastDialogResponse=0xb09fde,
    gMarioStates=0xb0a010,
    gMenuMode=0x7bd210,
    gRandomSeed16=0xb05f20,
    gRedCoinsCollected=0xb09ff8,
    gSaveBuffer=0xbf7b70,
    sActSelectorMenuTimer=0xbc5c58,
    sCSideButtonYaw=0xb09958,
    sCurrPlayMode=0xb0a0ec,
    sInitSelectedActNum=0xbc5c52,
    sLoadedActNum=0xbc5c55,
    sSelectableStarIndex=0xbc5c53,
    sSelectionFlags=0xb0995a,
    sTransitionTimer=0xb0a104,
    sWarpDest=0xb0a0f4,
    gPaintingMarioYEntry=0xb8a324,
    gTimeStopState=0xb8c37c,
    gTTCSpeedSetting=0xbb0904,
    gLastCompletedCourseNum=0xbbd4b0,
    sSwimStrength=0x7be738,
)

JP = dict(
    gCamera=0xa9e614,
    gCameraMovementFlags=0xa9e60e,
    gCourseDoneMenuTimer=0xa9ed40,
    gCurrActNum=0xa9e49e,
    gCurrAreaIndex=0xa9e496,
    gCurrCourseNum=0xa9e49c,
    gCurrLevelNum=0x7b7ee2,
    gCurrSaveFileNum=0x7b7ee0,
    gDialogBoxState=0xa9ed15,
    gDialogID=0x7baf48,
    gDialogLineNum=0x7baf4a,
    gGlobalTimer=0xa9ebd4,
    gLakituState=0xa9e508,
    gLastDialogPageStrPos=0xa9ed1a,
    gLastDialogResponse=0xa9ed1e,
    gMarioStates=0xa9ed50,
    gMenuMode=0x7baf50,
    gRandomSeed16=0xa9ac60,
    gRedCoinsCollected=0xa9ed38,
    gSaveBuffer=0xb8a6a0,
    sActSelectorMenuTimer=0xb58798,
    sCSideButtonYaw=0xa9e698,
    sCurrPlayMode=0xa9ee2c,
    sInitSelectedActNum=0xb58792,
    sLoadedActNum=0xb58795,
    sSelectableStarIndex=0xb58793,
    sSelectionFlags=0xa9e69a,
    sTransitionTimer=0xa9ee44,
    sWarpDest=0xa9ee34,
    gPaintingMarioYEntry=0xb1f064,
    gTimeStopState=0xb1f0b8,
    gTTCSpeedSetting=0xb43644,
    gLastCompletedCourseNum=0xb501f0,
    sSwimStrength=0x7bc3b8,
)

# Common struct offsets
SAVE_FILE_STRIDE = 112
SAVE_FILE_FLAGS = 8
SAVE_FILE_COURSE_STARS = 12
LAKITU_yaw = 124

MARIO_flags = 4
MARIO_action = 12
MARIO_actionState = 24
MARIO_actionTimer = 26
MARIO_faceAngle = 44
MARIO_slideYaw = 56
MARIO_pos = 60
MARIO_vel = 72
MARIO_forwardVel = 84
MARIO_slideVelX = 88
MARIO_numCoins = 168
MARIO_numStars = 170
MARIO_numLives = 173
MARIO_health = 174
MARIO_prevNumStarsForDialog = 184

ACT_GROUP_MASK = 0x000001C0
ACT_GROUP_CUTSCENE = 0x00000100
ACT_IDLE = 0x0C400201
ACT_READING_NPC_DIALOG = 0x20001306
ACT_READING_AUTOMATIC_DIALOG = 0x20001305
ACT_READING_SIGN = 0x00001308
ACT_WAITING_FOR_DIALOG = 0x0000130A
ACT_JUMBO_STAR_CUTSCENE = 0x00001909
ACT_END_PEACH_CUTSCENE = 0x00001918
ACT_CREDITS_CUTSCENE = 0x00001319
ACT_END_WAVING_CUTSCENE = 0x0000131A

DIALOG_ACTS = {
    ACT_READING_NPC_DIALOG,
    ACT_READING_AUTOMATIC_DIALOG,
    ACT_READING_SIGN,
    ACT_WAITING_FOR_DIALOG,
}
TALK_START_ACTS = {ACT_WAITING_FOR_DIALOG, ACT_READING_SIGN}
ENDING_ACTS = {ACT_JUMBO_STAR_CUTSCENE, ACT_END_PEACH_CUTSCENE, ACT_CREDITS_CUTSCENE, ACT_END_WAVING_CUTSCENE}

MENU_MODE_COURSE_COMPLETE = 2
HUB_LEVELS = {6, 16, 26}

A_BTN = 0x8000
B_BTN = 0x4000
START_BTN = 0x1000
L_TRIG = 0x0020
R_TRIG = 0x0010
NEUTRAL_PAD = GamePad(0, 0, 0)


# ---------------------------------------------------------------------------
# Fast direct memory reader
# ---------------------------------------------------------------------------
def _base_ptr(game):
    return ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value


def write_bytes(game, addr, data):
    ctypes.memmove(_base_ptr(game) + addr, data, len(data))


def dump_mutable(gen, game):
    """Serialize mutable WASM memory ranges (stack + .data/.bss/heap) to bytes."""
    base = _base_ptr(game)
    size = game.memory.data_len(game.store)
    chunks = []
    for start, end in gen.mutable_ranges:
        stop = size if end is None else min(end, size)
        if stop > start:
            chunks.append(ctypes.string_at(base + start, stop - start))
    return chunks


def restore_mutable(gen, game, chunks):
    """Restore mutable WASM memory ranges into an existing game instance."""
    base = _base_ptr(game)
    for (start, _), buf in zip(gen.mutable_ranges, chunks):
        ctypes.memmove(base + start, buf, len(buf))


def read_i8(base, addr): return ctypes.c_int8.from_address(base + addr).value
def read_i16(base, addr): return ctypes.c_int16.from_address(base + addr).value
def read_u16(base, addr): return ctypes.c_uint16.from_address(base + addr).value
def read_i32(base, addr): return ctypes.c_int32.from_address(base + addr).value
def read_u32(base, addr): return ctypes.c_uint32.from_address(base + addr).value
def read_f32(base, addr): return ctypes.c_float.from_address(base + addr).value


class FastState:
    __slots__ = ("game", "A", "base")

    def __init__(self, game, A):
        self.game = game
        self.A = A
        self.base = _base_ptr(game)

    def refresh_base(self):
        self.base = _base_ptr(self.game)

    @property
    def level(self): return read_i16(self.base, self.A["gCurrLevelNum"])
    @property
    def area(self): return read_i16(self.base, self.A["gCurrAreaIndex"])
    @property
    def act(self): return read_i16(self.base, self.A["gCurrActNum"])
    @property
    def dialog(self): return read_i16(self.base, self.A["gDialogID"])
    @property
    def dialog_state(self): return read_i8(self.base, self.A["gDialogBoxState"])
    @property
    def menu_mode(self): return read_i16(self.base, self.A["gMenuMode"])
    @property
    def act_select(self):
        return read_i8(self.base, self.A["sLoadedActNum"]) == 0 and read_i32(self.base, self.A["sActSelectorMenuTimer"]) > 0
    @property
    def play_mode(self): return read_i16(self.base, self.A["sCurrPlayMode"])
    @property
    def transition(self): return read_i16(self.base, self.A["sTransitionTimer"])
    @property
    def time_stop(self): return read_i32(self.base, self.A["gTimeStopState"])
    @property
    def gt(self): return read_u32(self.base, self.A["gGlobalTimer"])
    @property
    def rng(self): return read_u16(self.base, self.A["gRandomSeed16"])
    @property
    def red_coins(self): return read_i8(self.base, self.A["gRedCoinsCollected"])
    @property
    def action(self): return read_u32(self.base, self.A["gMarioStates"] + MARIO_action)
    @property
    def yaw(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_faceAngle + 2)
    @property
    def pos(self):
        p = self.base + self.A["gMarioStates"] + MARIO_pos
        return (
            ctypes.c_float.from_address(p).value,
            ctypes.c_float.from_address(p + 4).value,
            ctypes.c_float.from_address(p + 8).value,
        )
    @property
    def vel(self):
        p = self.base + self.A["gMarioStates"] + MARIO_vel
        return (
            ctypes.c_float.from_address(p).value,
            ctypes.c_float.from_address(p + 4).value,
            ctypes.c_float.from_address(p + 8).value,
        )
    @property
    def coins(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_numCoins)
    @property
    def stars(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_numStars)
    @property
    def save_flags(self):
        sf = max(1, read_i16(self.base, self.A["gCurrSaveFileNum"])) - 1
        return read_u32(self.base, self.A["gSaveBuffer"] + sf * SAVE_FILE_STRIDE + SAVE_FILE_FLAGS)
    @property
    def course_stars(self):
        sf = max(1, read_i16(self.base, self.A["gCurrSaveFileNum"])) - 1
        off = self.A["gSaveBuffer"] + sf * SAVE_FILE_STRIDE + SAVE_FILE_COURSE_STARS
        return ctypes.string_at(self.base + off, 25)
    @property
    def keys(self):
        fl = self.save_flags
        return (1 if (fl & ((1 << 4) | (1 << 6))) else 0) + (1 if (fl & ((1 << 5) | (1 << 7))) else 0)

    def dialog_released(self):
        if self.dialog < 0 or self.dialog_state != 3:
            return False
        if self.play_mode != 0 or self.transition != 0:
            return False
        act = self.action
        return act != 0 and (act & ACT_GROUP_MASK) != ACT_GROUP_CUTSCENE

    def in_blocking_dialog(self):
        return self.dialog >= 0 and not self.dialog_released()

    def in_save_menu(self):
        return self.menu_mode == MENU_MODE_COURSE_COMPLETE

    def busy(self):
        return (
            self.play_mode != 0
            or self.transition != 0
            or self.in_save_menu()
            or self.act_select
            or self.action == 0
        )

    def pos_dist(self, other):
        p1 = self.pos
        p2 = other.pos
        dx = p1[0] - p2[0]
        dy = p1[1] - p2[1]
        dz = p1[2] - p2[2]
        return math.sqrt(dx * dx + dy * dy + dz * dz)


# ---------------------------------------------------------------------------
# .m64 & savestate I/O
# ---------------------------------------------------------------------------
def load_m64(path):
    raw = open(path, "rb").read()
    hdr = raw[:1024]
    body = raw[1024:]
    pads = [GamePad(*struct.unpack_from(">Hbb", body, i * 4)) for i in range(len(body) // 4)]
    return hdr, pads


def save_m64(path, template_hdr, pads):
    hdr = bytearray(template_hdr)
    n = len(pads)
    struct.pack_into("<I", hdr, 0x0C, n * 2)
    struct.pack_into("<I", hdr, 0x18, n)
    body = b"".join(struct.pack(">Hbb", p.button & 0xFFFF, p.stick_x, p.stick_y) for p in pads)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(hdr)
        fp.write(body)


def save_raw_savestate(path, game):
    mem = game.memory.data_ptr(game.store)
    size = game.memory.data_len(game.store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(bytes(mem[:size]))


# ---------------------------------------------------------------------------
# Optimal 1579f JP Boot
# ---------------------------------------------------------------------------
def boot_us_and_jp(us_gen, jp_gen, us_pads):
    g_us = us_gen.create_game()
    for f in range(1646):
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    sj = FastState(g_jp, JP)
    jp_pads = []
    prev_btn = 0
    for f in range(2500):
        if f < 175:
            pad = us_pads[f]
        else:
            d = sj.dialog
            if d >= 0 and d != 20 and sj.dialog_state == 1:
                btn = B_BTN if (prev_btn & A_BTN) else A_BTN
                pad = GamePad(btn, 0, 0)
            else:
                pad = NEUTRAL_PAD
        g_jp.step_game(pad)
        jp_pads.append(pad)
        prev_btn = pad.button
        if sj.level == 16 and sj.action == ACT_IDLE:
            break
    return g_us, 1646, g_jp, jp_pads


def dialog_mash_pad(sj, prev_btn):
    d = sj.dialog
    if d >= 0 and d != 20 and sj.dialog_state == 1:
        btn = B_BTN if (prev_btn & A_BTN) else A_BTN
        return GamePad(btn, 0, 0)
    return NEUTRAL_PAD


# ---------------------------------------------------------------------------
# Stage 1 Lockstep US + JP Synchronizer
# ---------------------------------------------------------------------------
class LockstepSession:
    def __init__(self, g_us, u_idx, g_jp, us_pads, jp_pads_out=None, prev_jp_btn=0):
        self.g_us = g_us
        self.u_idx = u_idx
        self.g_jp = g_jp
        self.us_pads = us_pads
        self.jp_pads = jp_pads_out if jp_pads_out is not None else []
        self.prev_jp_btn = prev_jp_btn
        self.su = FastState(g_us, US)
        self.sj = FastState(g_jp, JP)
        self.in_paired_npc_dlg = False
        self.dialogs_synced = []
        self.busy_adjusts = 0
        self.a_to_b_swaps = []

    def _step_jp(self, pad):
        self.g_jp.step_game(pad)
        self.jp_pads.append(pad)
        self.prev_jp_btn = pad.button

    def _step_us(self):
        if self.u_idx < len(self.us_pads):
            self.g_us.step_game(self.us_pads[self.u_idx])
            self.u_idx += 1

    def step_once(self):
        su, sj = self.su, self.sj

        # 0. Paired NPC/Automatic dialog cutscene exit sync
        u_in_d = su.in_blocking_dialog() or (su.action in DIALOG_ACTS)
        j_in_d = sj.in_blocking_dialog() or (sj.action in DIALOG_ACTS)
        if u_in_d and j_in_d:
            self.in_paired_npc_dlg = True
        if self.in_paired_npc_dlg:
            if u_in_d and not j_in_d and not sj.in_blocking_dialog():
                guard = 0
                while guard < 120 and self.u_idx < len(self.us_pads):
                    if not (su.in_blocking_dialog() or su.action in DIALOG_ACTS):
                        break
                    self._step_us()
                    guard += 1
                self.in_paired_npc_dlg = False
                return
            elif j_in_d and not u_in_d and not su.in_blocking_dialog():
                guard = 0
                while guard < 120:
                    if not (sj.in_blocking_dialog() or sj.action in DIALOG_ACTS):
                        break
                    self._step_jp(dialog_mash_pad(sj, self.prev_jp_btn))
                    guard += 1
                self.in_paired_npc_dlg = False
                return
            elif not u_in_d and not j_in_d:
                self.in_paired_npc_dlg = False

        # 1. Blocking dialog sync
        u_dlg = su.in_blocking_dialog()
        j_dlg = sj.in_blocking_dialog()
        if u_dlg or j_dlg:
            if u_dlg and not j_dlg:
                for _ in range(6):
                    p = self.us_pads[self.u_idx] if self.u_idx < len(self.us_pads) else NEUTRAL_PAD
                    self._step_jp(p)
                    if sj.in_blocking_dialog():
                        j_dlg = True
                        break
            elif j_dlg and not u_dlg:
                for _ in range(6):
                    if self.u_idx >= len(self.us_pads):
                        break
                    self._step_us()
                    if su.in_blocking_dialog():
                        u_dlg = True
                        break

            if u_dlg and j_dlg:
                dlg_id_u = su.dialog
                dlg_id_j = sj.dialog
                u_start = self.u_idx
                j_start = len(self.jp_pads)

                while self.u_idx < len(self.us_pads) and su.in_blocking_dialog():
                    self._step_us()
                u_exited_released = su.dialog_released()

                guard = 0
                while guard < 400 and sj.in_blocking_dialog():
                    self._step_jp(dialog_mash_pad(sj, self.prev_jp_btn))
                    guard += 1

                if not u_exited_released and su.dialog == -1:
                    while guard < 420 and sj.dialog >= 0:
                        self._step_jp(dialog_mash_pad(sj, self.prev_jp_btn))
                        guard += 1

                for _ in range(12):
                    u_ts = su.time_stop != 0
                    j_ts = sj.time_stop != 0
                    u_da = su.action in DIALOG_ACTS
                    j_da = sj.action in DIALOG_ACTS
                    if u_ts == j_ts and u_da == j_da and (su.transition == 0) == (sj.transition == 0):
                        break
                    if (j_ts and not u_ts) or (j_da and not u_da) or (sj.transition != 0 and su.transition == 0):
                        self._step_jp(NEUTRAL_PAD)
                    elif (u_ts and not j_ts) or (u_da and not j_da) or (su.transition != 0 and sj.transition == 0):
                        self._step_us()
                    else:
                        break

                self.dialogs_synced.append({
                    "us_frame": u_start,
                    "us_id": dlg_id_u,
                    "jp_id": dlg_id_j,
                    "us_dur": self.u_idx - u_start,
                    "jp_dur": len(self.jp_pads) - j_start,
                    "delta": (len(self.jp_pads) - j_start) - (self.u_idx - u_start),
                    "post_dist": round(su.pos_dist(sj), 2),
                })
                return

        # 2. Busy / transition / save menu / act select sync
        u_busy = su.busy()
        j_busy = sj.busy()
        if u_busy != j_busy and su.level == sj.level:
            if j_busy and not u_busy:
                for _ in range(6):
                    p = NEUTRAL_PAD
                    if sj.in_save_menu() or sj.act_select:
                        p = GamePad(A_BTN if not (self.prev_jp_btn & A_BTN) else 0, 0, 0)
                    self._step_jp(p)
                    if not sj.busy():
                        self.busy_adjusts += 1
                        return
            elif u_busy and not j_busy:
                for _ in range(6):
                    if self.u_idx >= len(self.us_pads):
                        break
                    self._step_us()
                    if not su.busy():
                        self.busy_adjusts += 1
                        return

        # 3. Normal 1-frame lockstep with automatic Toad/NPC A->B swap
        if self.u_idx >= len(self.us_pads):
            return
        pad = self.us_pads[self.u_idx]
        prev_u_act = su.action
        self._step_us()

        jp_pad = pad
        if (
            (pad.button & A_BTN)
            and not (pad.button & B_BTN)
            and prev_u_act not in TALK_START_ACTS
            and su.action in TALK_START_ACTS
        ):
            jp_pad = GamePad((pad.button & ~A_BTN) | B_BTN, pad.stick_x, pad.stick_y)
            self.a_to_b_swaps.append({
                "us_frame": self.u_idx,
                "level": su.level,
                "action": hex(su.action),
            })

        self._step_jp(jp_pad)


# ---------------------------------------------------------------------------
# Visit Success Predicate & Root-Cause Classifier
# ---------------------------------------------------------------------------
def check_visit_passed(visit, su, sj, us_start_cs, us_start_sf, jp_start_cs, jp_start_sf,
                       expected_next_level=None, require_hub_pos=False):
    us_star_bits = bytes((su.course_stars[i] & (~us_start_cs[i])) & 0x7F for i in range(25))
    jp_star_bits = bytes((sj.course_stars[i] & (~jp_start_cs[i])) & 0x7F for i in range(25))
    if jp_star_bits != us_star_bits:
        return False

    IMPORTANT_SF_MASK = 0x1F00033E
    if ((sj.save_flags & (~jp_start_sf)) & IMPORTANT_SF_MASK) != ((su.save_flags & (~us_start_sf)) & IMPORTANT_SF_MASK):
        return False

    if visit["level"] == 34:
        return sj.action in ENDING_ACTS or sj.level == 25
    if expected_next_level is not None and sj.level != expected_next_level:
        return False
    if require_hub_pos and su.pos_dist(sj) > 120.0:
        return False
    return True


def classify_failure(visit, first_diff_info):
    lvl = visit["level_name"]
    stars_lbl = [s["star_label"] for s in visit["stars_collected"]]
    dlgs = [d["id"] for d in visit["dialogs"]]
    if lvl == "JRB":
        return "JRB sliding box / ship / Metal Cap timing"
    if lvl == "Castle" and any("MIPS" in s for s in stars_lbl):
        return "MIPS JP speed / rabbit RNG & pathing"
    if lvl == "Castle" and any("Toad" in s for s in stars_lbl):
        return "Castle hub BLJ / Toad approach alignment"
    if lvl == "CCM" and "S2" in stars_lbl:
        return "CCM Tuxie's Mother JP star spawn coords (3500 vs 3167)"
    if lvl == "CCM" and "100c" in stars_lbl:
        return "CCM baby penguin RNG push + 100c coin scatter"
    if lvl == "TTC":
        return "TTC clock-hand / globalTimer phase & RNG"
    if lvl == "LLL":
        return "LLL drawbridge / volcano / globalTimer phase"
    if lvl == "WF" and 114 in dlgs:
        return "WF Whomp King BUGFIX_DIALOG_TIME_STOP (+1f stop pos)"
    if lvl == "BoB" and 17 in dlgs:
        return "BoB King Bob-omb BUGFIX_DIALOG_TIME_STOP / throw timing"
    if lvl == "SSL" and 117 in dlgs:
        return "SSL Eyerok boss RNG / dialog phase"
    if lvl == "THI" and 150 in dlgs:
        return "THI Wiggler boss dialog / bounce timing"
    if lvl in ("Bowser2", "Bowser3"):
        return f"{lvl} Bowser AI RNG / bomb throw timing"
    if "100c" in stars_lbl:
        return f"{lvl} 100-coin scatter / enemy RNG"
    if visit["used_blj"] or visit["used_hyperspeed"]:
        return f"{lvl} hyperspeed / BLJ or object phase/RNG"
    if dlgs:
        return f"{lvl} dialog ({dlgs}) time-stop / post-dialog phase"
    return f"{lvl} object RNG / globalTimer phase"


# ---------------------------------------------------------------------------
# Warp JP cleanly to ANY visit's exact entry frame (reuses scratch `cj`!)
# ---------------------------------------------------------------------------
def build_jp_at_visit_entry_into(jp_gen, g_jp_base, cj, g_us_entry, wd_before, visit, gt_delta, jp_rng_seed, wait_gt=0, entry_pad=NEUTRAL_PAD):
    jp_gen.copy_to(g_jp_base, cj)
    sf = g_us_entry.read_memory(US["gSaveBuffer"], 112)
    write_bytes(cj, JP["gSaveBuffer"], sf)
    write_bytes(cj, JP["gSaveBuffer"] + 112, sf)
    write_bytes(cj, JP["gMarioStates"] + MARIO_numStars, g_us_entry.read_memory(US["gMarioStates"] + MARIO_numStars, 2))
    write_bytes(cj, JP["gMarioStates"] + MARIO_prevNumStarsForDialog, g_us_entry.read_memory(US["gMarioStates"] + MARIO_prevNumStarsForDialog, 2))
    write_bytes(cj, JP["gMarioStates"] + MARIO_numLives, g_us_entry.read_memory(US["gMarioStates"] + MARIO_numLives, 1))
    write_bytes(cj, JP["gCameraMovementFlags"], g_us_entry.read_memory(US["gCameraMovementFlags"], 2))
    write_bytes(cj, JP["sCSideButtonYaw"], g_us_entry.read_memory(US["sCSideButtonYaw"], 4))
    write_bytes(cj, JP["gPaintingMarioYEntry"], g_us_entry.read_memory(US["gPaintingMarioYEntry"], 4))
    write_bytes(cj, JP["gTTCSpeedSetting"], g_us_entry.read_memory(US["gTTCSpeedSetting"], 2))
    write_bytes(cj, JP["gLastCompletedCourseNum"], g_us_entry.read_memory(US["gLastCompletedCourseNum"], 6))
    write_bytes(cj, JP["sSwimStrength"], g_us_entry.read_memory(US["sSwimStrength"], 2))
    write_bytes(cj, JP["gMarioStates"] + MARIO_slideYaw, g_us_entry.read_memory(US["gMarioStates"] + MARIO_slideYaw, 4))
    write_bytes(cj, JP["gMarioStates"] + MARIO_slideVelX, g_us_entry.read_memory(US["gMarioStates"] + MARIO_slideVelX, 8))

    u_gt = struct.unpack("<I", g_us_entry.read_memory(US["gGlobalTimer"], 4))[0]
    write_bytes(cj, JP["gGlobalTimer"], struct.pack("<I", (u_gt + gt_delta + wait_gt - 3) & 0xFFFFFFFF))
    write_bytes(cj, JP["gRandomSeed16"], struct.pack("<H", jp_rng_seed & 0xFFFF))

    write_bytes(cj, JP["sWarpDest"], wd_before)
    write_bytes(cj, JP["sCurrPlayMode"], struct.pack("<h", 4))
    write_bytes(cj, JP["sTransitionTimer"], struct.pack("<h", 0))

    sj = FastState(cj, JP)
    for k in range(10):
        # Step with entry_pad on the level-load step (k >= 2) so frame-0 swim/action triggers identically (e.g. SA!)
        cj.step_game(entry_pad if k >= 2 else NEUTRAL_PAD)
        if sj.level == visit["level"]:
            break

    write_bytes(cj, JP["sSwimStrength"], g_us_entry.read_memory(US["sSwimStrength"], 2))
    write_bytes(cj, JP["gMarioStates"] + MARIO_prevNumStarsForDialog, g_us_entry.read_memory(US["gMarioStates"] + MARIO_prevNumStarsForDialog, 2))
    write_bytes(cj, JP["gMarioStates"] + MARIO_slideYaw, g_us_entry.read_memory(US["gMarioStates"] + MARIO_slideYaw, 4))
    write_bytes(cj, JP["gMarioStates"] + MARIO_slideVelX, g_us_entry.read_memory(US["gMarioStates"] + MARIO_slideVelX, 8))
    write_bytes(cj, JP["gGlobalTimer"], struct.pack("<I", (u_gt + gt_delta + wait_gt) & 0xFFFFFFFF))
    return cj


def run_single_visit_trial_into(us_gen, jp_gen, g_us_start, g_jp_start, cu, cj, visit, us_pads,
                                expected_next_level, extra_us_tail=2, record_first_diff=False):
    us_gen.copy_to(g_us_start, cu)
    jp_gen.copy_to(g_jp_start, cj)
    su = FastState(cu, US)
    sj = FastState(cj, JP)
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags

    u_end = min(len(us_pads), visit["exit_frame"] + extra_us_tail)
    sess = LockstepSession(cu, visit["entry_frame"], cj, us_pads, jp_pads_out=[], prev_jp_btn=0)

    first_diff = None
    while sess.u_idx < u_end:
        sess.step_once()
        if record_first_diff and first_diff is None and sess.u_idx > visit["entry_frame"] + 3:
            if not su.busy() and not sj.busy() and su.level == visit["level"]:
                d = su.pos_dist(sj)
                if d > 2.0 or (su.action != sj.action and su.action not in DIALOG_ACTS and sj.action not in DIALOG_ACTS):
                    first_diff = {
                        "us_frame": sess.u_idx,
                        "rel_frame": sess.u_idx - visit["entry_frame"],
                        "dist": round(d, 2),
                        "us_act": hex(su.action),
                        "jp_act": hex(sj.action),
                        "us_pos": [round(c, 1) for c in su.pos],
                        "jp_pos": [round(c, 1) for c in sj.pos],
                    }

    if expected_next_level is not None and sj.level != expected_next_level and su.level == expected_next_level:
        for _ in range(30):
            p = dialog_mash_pad(sj, sess.prev_jp_btn) if sj.in_blocking_dialog() else NEUTRAL_PAD
            sess._step_jp(p)
            if sj.level == expected_next_level:
                break

    passed = check_visit_passed(
        visit, su, sj, us_cs0, us_sf0, jp_cs0, jp_sf0,
        expected_next_level=expected_next_level,
        require_hub_pos=False,
    )
    return {
        "passed": passed,
        "jp_frames": len(sess.jp_pads),
        "us_frames": u_end - visit["entry_frame"],
        "delta_frames": len(sess.jp_pads) - (u_end - visit["entry_frame"]),
        "dialogs_synced": sess.dialogs_synced,
        "a_to_b_swaps": sess.a_to_b_swaps,
        "busy_adjusts": sess.busy_adjusts,
        "end_dist": round(su.pos_dist(sj), 2),
        "us_stars_end": su.stars,
        "jp_stars_end": sj.stars,
        "us_level_end": su.level,
        "jp_level_end": sj.level,
        "first_diff": first_diff,
    }


def sm64_rng_next(s):
    if s == 0x560A:
        s = 0
    s0 = ((s & 0xFF) << 8) ^ s
    s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        s = s1 ^ 0x8180
    return s & 0xFFFF


# ---------------------------------------------------------------------------
# Parallel Stage 2 Worker (loads WASM once per worker process!)
# ---------------------------------------------------------------------------
_W_US_GEN = None
_W_JP_GEN = None
_W_US_PADS = None
_W_JP_BASE = None
_W_G_US_ENTRY = None
_W_CU = None
_W_CJ = None
_W_CJ_BUILT = None


def _init_stage2_worker():
    global _W_US_GEN, _W_JP_GEN, _W_US_PADS, _W_JP_BASE, _W_G_US_ENTRY, _W_CU, _W_CJ, _W_CJ_BUILT
    _, _W_US_PADS = load_m64(US_M64)
    _W_US_GEN = SM64GameGenerator.from_file(US_ROM)
    _W_JP_GEN = SM64GameGenerator.from_file(JP_ROM)
    _, _, _W_JP_BASE, _ = boot_us_and_jp(_W_US_GEN, _W_JP_GEN, _W_US_PADS)
    _W_G_US_ENTRY = _W_US_GEN.create_game()
    _W_CU = _W_US_GEN.create_game()
    _W_CJ = _W_JP_GEN.create_game()
    _W_CJ_BUILT = _W_JP_GEN.create_game()


def _stage2_worker_task(job):
    """Run Stage 2 search for a single Stage-1-failed visit and export repair bundle if still failing."""
    v = job["visit"]
    wd_before = job["wd_before"]
    exp_next = job["expected_next_level"]
    gt_delta = job["gt_delta"]
    base_rng = job["base_rng"]
    s1_first_diff = job["s1_first_diff"]

    restore_mutable(_W_US_GEN, _W_G_US_ENTRY, job["us_entry_chunks"])

    max_w = 180 if v["level"] == 14 else 64
    ws = list(range(1, max_w))
    exact_w = (-gt_delta) % 64
    if 1 <= exact_w < max_w:
        ws.remove(exact_w)
        ws.insert(0, exact_w)

    entry_pad = _W_US_PADS[v["entry_frame"] - 1]
    # 2A: Pure entry-frame wait w = 1..63 (1..179 for TTC)
    for w in ws:
        build_jp_at_visit_entry_into(_W_JP_GEN, _W_JP_BASE, _W_CJ_BUILT, _W_G_US_ENTRY, wd_before, v, gt_delta, base_rng, wait_gt=w, entry_pad=entry_pad)
        res = run_single_visit_trial_into(_W_US_GEN, _W_JP_GEN, _W_G_US_ENTRY, _W_CJ_BUILT, _W_CU, _W_CJ, v, _W_US_PADS, exp_next)
        if res["passed"]:
            return {
                "visit_idx": v["visit_idx"],
                "recovered": True,
                "method": "entry_wait",
                "wait_frames": w,
                "rng_steps": 0,
                "delta_frames": res["delta_frames"] + w,
                "end_dist": res["end_dist"],
            }

    # 2B: Micro-RNG jitter (1..16 PRNG steps x key wait offsets [0, exact_w, 1, 2])
    r = base_rng
    wait_opts = [0]
    if exact_w not in wait_opts:
        wait_opts.append(exact_w)
    for x in (1, 2):
        if x not in wait_opts:
            wait_opts.append(x)
    for j in range(1, 17):
        r = sm64_rng_next(r)
        for w in wait_opts:
            build_jp_at_visit_entry_into(_W_JP_GEN, _W_JP_BASE, _W_CJ_BUILT, _W_G_US_ENTRY, wd_before, v, gt_delta, r, wait_gt=w, entry_pad=entry_pad)
            res = run_single_visit_trial_into(_W_US_GEN, _W_JP_GEN, _W_G_US_ENTRY, _W_CJ_BUILT, _W_CU, _W_CJ, v, _W_US_PADS, exp_next)
            if res["passed"]:
                return {
                    "visit_idx": v["visit_idx"],
                    "recovered": True,
                    "method": "rng_jitter",
                    "wait_frames": w,
                    "rng_steps": j,
                    "delta_frames": res["delta_frames"] + w,
                    "end_dist": res["end_dist"],
                }

    # 2C: Fade/entry button jitter (1..16 frames)
    for j in range(1, 17):
        build_jp_at_visit_entry_into(_W_JP_GEN, _W_JP_BASE, _W_CJ_BUILT, _W_G_US_ENTRY, wd_before, v, gt_delta, base_rng, wait_gt=0, entry_pad=entry_pad)
        sj = FastState(_W_CJ_BUILT, JP)
        if sj.busy():
            for k in range(j):
                _W_CJ_BUILT.step_game(GamePad(L_TRIG if (k % 2 == 0) else R_TRIG, 0, 0))
            res = run_single_visit_trial_into(_W_US_GEN, _W_JP_GEN, _W_G_US_ENTRY, _W_CJ_BUILT, _W_CU, _W_CJ, v, _W_US_PADS, exp_next)
            if res["passed"]:
                return {
                    "visit_idx": v["visit_idx"],
                    "recovered": True,
                    "method": "fade_jitter",
                    "wait_frames": j,
                    "rng_steps": 0,
                    "delta_frames": res["delta_frames"] + j,
                    "end_dist": res["end_dist"],
                }

    # Still failed -> export JP entry savestate (.bin) + US reference trajectory (.json)!
    build_jp_at_visit_entry_into(_W_JP_GEN, _W_JP_BASE, _W_CJ_BUILT, _W_G_US_ENTRY, wd_before, v, gt_delta, base_rng, wait_gt=0, entry_pad=entry_pad)
    cause = classify_failure(v, s1_first_diff)
    star_tag = v["stars_collected"][0]["star_label"] if v["stars_collected"] else "nostar"
    stem = f"{v['visit_idx']:03d}_{v['level_name']}_s{star_tag}"
    bin_path = os.path.join(REPAIRS_DIR, f"{stem}.bin")
    json_path = os.path.join(REPAIRS_DIR, f"{stem}.json")
    save_raw_savestate(bin_path, _W_CJ_BUILT)

    # Extract US reference trajectory
    _W_US_GEN.copy_to(_W_G_US_ENTRY, _W_CU)
    su_ref = FastState(_W_CU, US)
    us_traj = []
    us_inputs = []
    for k in range(v["entry_frame"], min(len(_W_US_PADS), v["exit_frame"] + 2)):
        p = _W_US_PADS[k]
        us_inputs.append([p.button, p.stick_x, p.stick_y])
        _W_CU.step_game(p)
        pos = su_ref.pos
        vel = su_ref.vel
        us_traj.append([
            k + 1,
            su_ref.level,
            su_ref.area,
            round(pos[0], 2), round(pos[1], 2), round(pos[2], 2),
            round(vel[0], 2), round(vel[1], 2), round(vel[2], 2),
            su_ref.yaw,
            su_ref.action,
            su_ref.coins,
            su_ref.red_coins,
            su_ref.stars,
            su_ref.save_flags,
        ])

    bundle = {
        "visit_idx": v["visit_idx"],
        "level": v["level"],
        "level_name": v["level_name"],
        "act": v["act"],
        "entry_frame": v["entry_frame"],
        "exit_frame": v["exit_frame"],
        "frame_budget": v["duration"],
        "stars_before": v["stars_before"],
        "stars_after": v["stars_after"],
        "stars_collected": v["stars_collected"],
        "dialogs": v["dialogs"],
        "expected_next_level": exp_next,
        "root_cause": cause,
        "stage1_first_diff": s1_first_diff,
        "jp_savestate_bin": bin_path,
        "jp_savestate_mem_len": _W_CJ_BUILT.memory.data_len(_W_CJ_BUILT.store),
        "us_traj_fields": [
            "frame", "level", "area", "x", "y", "z", "vx", "vy", "vz",
            "yaw", "action", "coins", "red_coins", "stars", "save_flags",
        ],
        "us_trajectory": us_traj,
        "us_inputs": us_inputs,
    }
    with open(json_path, "w") as fp:
        json.dump(bundle, fp)

    return {
        "visit_idx": v["visit_idx"],
        "recovered": False,
        "root_cause": cause,
        "repair_bundle_json": json_path,
        "repair_bundle_bin": bin_path,
    }


# ---------------------------------------------------------------------------
# Continuous End-to-End Stage 1 + Stage 2 Transpiler (100% pure .m64!)
# ---------------------------------------------------------------------------
def run_continuous_stage12(us_gen, jp_gen, hdr, us_pads, route):
    t0 = time.time()
    g_us, u_idx, g_jp, jp_pads = boot_us_and_jp(us_gen, jp_gen, us_pads)
    visits = route["visits"]
    raw_segs = route["raw_level_segments"]
    next_lvl_by_exit = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["level"] for i in range(len(raw_segs) - 1)}

    sess = LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=jp_pads, prev_jp_btn=jp_pads[-1].button)
    cu_scratch = us_gen.create_game()
    cj_scratch = jp_gen.create_game()

    passed_visits = []
    stage2_recovered = []
    stopped_at = None
    last_good_jlen = len(jp_pads)

    for v in visits:
        save_menu_cp = None
        hub_idle_cp = None
        while sess.u_idx < v["entry_frame"]:
            if save_menu_cp is None and sess.su.in_save_menu() and sess.sj.in_save_menu():
                if sess.u_idx < len(us_pads) and (us_pads[sess.u_idx].button & (A_BTN | START_BTN)):
                    save_menu_cp = (dump_mutable(us_gen, sess.g_us), sess.u_idx, dump_mutable(jp_gen, sess.g_jp), len(sess.jp_pads))
            if hub_idle_cp is None and sess.su.level in HUB_LEVELS and sess.sj.level == sess.su.level:
                if not sess.su.busy() and not sess.sj.busy() and sess.su.action == ACT_IDLE and sess.sj.action == ACT_IDLE:
                    hub_idle_cp = (dump_mutable(us_gen, sess.g_us), sess.u_idx, dump_mutable(jp_gen, sess.g_jp), len(sess.jp_pads))
            sess.step_once()

        us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
        jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags
        exp_next = next_lvl_by_exit.get(v["exit_frame"])
        u_target = min(len(us_pads), v["exit_frame"] + 2)

        while sess.u_idx < u_target:
            sess.step_once()

        if check_visit_passed(v, sess.su, sess.sj, us_cs0, us_sf0, jp_cs0, jp_sf0,
                              expected_next_level=exp_next, require_hub_pos=True):
            passed_visits.append({
                "visit_idx": v["visit_idx"],
                "level": v["level_name"],
                "stage": 1,
                "us_frame": sess.u_idx,
                "jp_frame": len(sess.jp_pads),
                "delta": len(sess.jp_pads) - sess.u_idx,
                "stars": sess.sj.stars,
                "dist": round(sess.su.pos_dist(sess.sj), 2),
            })
            last_good_jlen = len(sess.jp_pads)
            continue

        # Stage 2 live recovery in continuous stream (Save Menu wait + Hub Idle wait)
        recovered = False
        for cp_name, cp in [("save_menu", save_menu_cp), ("hub_idle", hub_idle_cp)]:
            if cp is None or recovered:
                continue
            u_ch, ui0, j_ch, jlen0 = cp
            for w in range(1, 64):
                restore_mutable(us_gen, cu_scratch, u_ch)
                restore_mutable(jp_gen, cj_scratch, j_ch)
                trial_pads = []
                for _ in range(w):
                    cj_scratch.step_game(NEUTRAL_PAD)
                    trial_pads.append(NEUTRAL_PAD)
                tsess = LockstepSession(cu_scratch, ui0, cj_scratch, us_pads, jp_pads_out=trial_pads, prev_jp_btn=0)
                while tsess.u_idx < u_target:
                    tsess.step_once()
                if check_visit_passed(v, tsess.su, tsess.sj, us_cs0, us_sf0, jp_cs0, jp_sf0,
                                      expected_next_level=exp_next, require_hub_pos=True):
                    del sess.jp_pads[jlen0:]
                    sess.jp_pads.extend(tsess.jp_pads)
                    us_gen.copy_to(cu_scratch, sess.g_us)
                    jp_gen.copy_to(cj_scratch, sess.g_jp)
                    sess.su.refresh_base()
                    sess.sj.refresh_base()
                    sess.u_idx = tsess.u_idx
                    sess.prev_jp_btn = tsess.prev_jp_btn
                    passed_visits.append({
                        "visit_idx": v["visit_idx"],
                        "level": v["level_name"],
                        "stage": 2,
                        "method": f"{cp_name}_wait_{w}f",
                        "us_frame": sess.u_idx,
                        "jp_frame": len(sess.jp_pads),
                        "delta": len(sess.jp_pads) - sess.u_idx,
                        "stars": sess.sj.stars,
                        "dist": round(sess.su.pos_dist(sess.sj), 2),
                    })
                    stage2_recovered.append(v["visit_idx"])
                    last_good_jlen = len(sess.jp_pads)
                    recovered = True
                    break

        if not recovered:
            stopped_at = {
                "visit_idx": v["visit_idx"],
                "level": v["level_name"],
                "stars_before": v["stars_before"],
                "us_stars_end": sess.su.stars,
                "jp_stars_end": sess.sj.stars,
                "end_dist": round(sess.su.pos_dist(sess.sj), 2),
            }
            del sess.jp_pads[last_good_jlen:]
            break

    m64_out = os.path.join(OUT_DIR, "7310M-120star-jp-stage12.m64")
    save_m64(m64_out, hdr, sess.jp_pads)
    return {
        "m64_path": m64_out,
        "jp_total_frames": len(sess.jp_pads),
        "boot_frames": 1579,
        "visits_passed_continuous": len(passed_visits),
        "stars_reached_continuous": passed_visits[-1]["stars"] if passed_visits else 0,
        "stage2_recovered_continuous": stage2_recovered,
        "stopped_at": stopped_at,
        "passed_visits": passed_visits,
        "elapsed_sec": round(time.time() - t0, 2),
    }


# ---------------------------------------------------------------------------
# Full 109-Visit Audit (Sequential Stage 1 + 12-Core Parallel Stage 2!)
# ---------------------------------------------------------------------------
def run_full_109_visit_audit(us_gen, jp_gen, us_pads, route, workers=12):
    t0 = time.time()
    visits = route["visits"]
    raw_segs = route["raw_level_segments"]
    next_lvl_by_exit = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["level"] for i in range(len(raw_segs) - 1)}

    _, _, g_jp_base, _ = boot_us_and_jp(us_gen, jp_gen, us_pads)
    cu_scratch = us_gen.create_game()
    cj_scratch = jp_gen.create_game()
    cj_built = jp_gen.create_game()

    # Clean repairs dir before fresh export
    os.makedirs(REPAIRS_DIR, exist_ok=True)
    for old_f in glob.glob(os.path.join(REPAIRS_DIR, "*")):
        os.remove(old_f)

    visit_by_entry = {v["entry_frame"]: v for v in visits}
    g_us = us_gen.create_game()
    cum_gt_delta = -67
    results_by_idx = {}
    stage2_jobs = []

    print("  [Phase 2A] Running Stage 1 across all 109 visits...", flush=True)
    for f, pad in enumerate(us_pads):
        wd_before = g_us.read_memory(US["sWarpDest"], 8)
        g_us.step_game(pad)
        cur_f = f + 1
        if cur_f not in visit_by_entry:
            continue

        v = visit_by_entry[cur_f]
        vi = v["visit_idx"]
        exp_next = next_lvl_by_exit.get(v["exit_frame"])
        jp_rng = (0xA5C3 ^ (vi * 2654435761)) & 0xFFFF

        build_jp_at_visit_entry_into(jp_gen, g_jp_base, cj_built, g_us, wd_before, v, cum_gt_delta, jp_rng, wait_gt=0, entry_pad=pad)
        s1 = run_single_visit_trial_into(
            us_gen, jp_gen, g_us, cj_built, cu_scratch, cj_scratch, v, us_pads, exp_next,
            extra_us_tail=2, record_first_diff=True,
        )

        rec = {
            "visit_idx": vi,
            "level": v["level"],
            "level_name": v["level_name"],
            "act": v["act"],
            "entry_frame": v["entry_frame"],
            "exit_frame": v["exit_frame"],
            "us_duration": v["duration"],
            "stars_before": v["stars_before"],
            "stars_after": v["stars_after"],
            "star_gain": v["star_gain"],
            "stars_collected": [f"{s['course_name']}:{s['star_label']}" for s in v["stars_collected"]],
            "dialogs_in_visit": [d["id"] for d in v["dialogs"]],
            "gt_delta_at_entry": cum_gt_delta,
            "stage1_pass": s1["passed"],
            "stage2_pass": False,
            "status": "stage1_pass" if s1["passed"] else "pending_stage2",
            "stage1_delta_frames": s1["delta_frames"],
            "stage1_end_dist": s1["end_dist"],
            "stage1_dialogs_synced": s1["dialogs_synced"],
            "stage1_a_to_b_swaps": s1["a_to_b_swaps"],
            "stage1_first_diff": s1["first_diff"],
        }
        results_by_idx[vi] = rec

        if s1["passed"]:
            cum_gt_delta += s1["delta_frames"]
            print(f"  [S1 PASS] {vi:3d} {v['level_name']:8s} act={v['act']} ({v['stars_before']:3d}->{v['stars_after']:3d}) d={s1['delta_frames']:+3d}f dist={s1['end_dist']:5.1f}", flush=True)
        else:
            stage2_jobs.append({
                "visit": v,
                "wd_before": wd_before,
                "expected_next_level": exp_next,
                "gt_delta": cum_gt_delta,
                "base_rng": jp_rng,
                "s1_first_diff": s1["first_diff"],
                "us_entry_chunks": dump_mutable(us_gen, g_us),
            })
            print(f"  [S1 FAIL] {vi:3d} {v['level_name']:8s} act={v['act']} ({v['stars_before']:3d}->{v['stars_after']:3d}) -> queued Stage 2", flush=True)

    t1 = time.time()
    print(f"  [Phase 2A done in {t1-t0:.1f}s] Stage 1 passed: {len(visits)-len(stage2_jobs)}/{len(visits)}; queued for Stage 2: {len(stage2_jobs)}", flush=True)

    if stage2_jobs:
        nw = min(workers, len(stage2_jobs))
        print(f"  [Phase 2B] Running Stage 2 parallel recovery ({nw} workers) on {len(stage2_jobs)} visits...", flush=True)
        with concurrent.futures.ProcessPoolExecutor(max_workers=nw, initializer=_init_stage2_worker) as pool:
            for out in pool.map(_stage2_worker_task, stage2_jobs):
                vi = out["visit_idx"]
                rec = results_by_idx[vi]
                if out["recovered"]:
                    rec["stage2_pass"] = True
                    rec["status"] = "stage2_recovered"
                    rec["stage2_method"] = out["method"]
                    rec["stage2_wait_frames"] = out["wait_frames"]
                    rec["stage2_rng_steps"] = out["rng_steps"]
                    rec["stage2_delta_frames"] = out["delta_frames"]
                    rec["stage2_end_dist"] = out["end_dist"]
                    print(
                        f"  [S2 RECOVERED] {vi:3d} {rec['level_name']:8s} ({rec['stars_before']:3d}->{rec['stars_after']:3d}) "
                        f"via {out['method']} (w={out['wait_frames']}, r={out['rng_steps']}, d={out['delta_frames']:+d}f)",
                        flush=True,
                    )
                else:
                    rec["status"] = "needs_repair"
                    rec["root_cause"] = out["root_cause"]
                    rec["frame_budget"] = rec["us_duration"]
                    rec["repair_bundle_json"] = out["repair_bundle_json"]
                    rec["repair_bundle_bin"] = out["repair_bundle_bin"]
                    print(
                        f"  [NEEDS REPAIR] {vi:3d} {rec['level_name']:8s} ({rec['stars_before']:3d}->{rec['stars_after']:3d}, "
                        f"{rec['us_duration']:4d}f) | {out['root_cause']}",
                        flush=True,
                    )

    results = [results_by_idx[i] for i in range(len(visits))]
    s1_visits = [r for r in results if r["status"] == "stage1_pass"]
    s2_visits = [r for r in results if r["status"] == "stage2_recovered"]
    fail_visits = [r for r in results if r["status"] == "needs_repair"]

    summary = {
        "total_visits": len(results),
        "total_stars": sum(r["star_gain"] for r in results),
        "stage1_passed_visits": len(s1_visits),
        "stage1_passed_stars": sum(r["star_gain"] for r in s1_visits),
        "stage2_recovered_visits": len(s2_visits),
        "stage2_recovered_stars": sum(r["star_gain"] for r in s2_visits),
        "combined_passed_visits": len(s1_visits) + len(s2_visits),
        "combined_passed_stars": sum(r["star_gain"] for r in s1_visits) + sum(r["star_gain"] for r in s2_visits),
        "remaining_failed_visits": len(fail_visits),
        "remaining_failed_stars": sum(r["star_gain"] for r in fail_visits),
        "remaining_failed_frame_budget_sum": sum(r["us_duration"] for r in fail_visits),
        "elapsed_sec": round(time.time() - t0, 2),
    }
    return summary, results


def main():
    parser = argparse.ArgumentParser(description="US -> JP .m64 Transpiler & Per-Visit Phase-Syncer")
    parser.add_argument("--skip-continuous", action="store_true")
    parser.add_argument("--skip-audit", action="store_true")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    hdr, us_pads = load_m64(US_M64)
    route = json.load(open(ROUTE_JSON))

    print("Loading US & JP WASM engines...", flush=True)
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(JP_ROM)

    cont_report = None
    if not args.skip_continuous:
        print("\n=== PART 1: CONTINUOUS ZERO-PATCH STAGE 1+2 JP TRANSPILER ===", flush=True)
        cont_report = run_continuous_stage12(us_gen, jp_gen, hdr, us_pads, route)
        print(
            f"Continuous Stage 1+2 done in {cont_report['elapsed_sec']}s: "
            f"{cont_report['visits_passed_continuous']} visits, "
            f"{cont_report['stars_reached_continuous']} stars, "
            f"{cont_report['jp_total_frames']} JP frames -> {cont_report['m64_path']}",
            flush=True,
        )
        if cont_report["stopped_at"]:
            print(f"  Continuous stream stopped at: {cont_report['stopped_at']}", flush=True)

    audit_summary = None
    audit_visits = None
    if not args.skip_audit:
        print("\n=== PART 2: FULL 109-VISIT STAGE 1+2 AUDIT & REPAIR EXPORT ===", flush=True)
        audit_summary, audit_visits = run_full_109_visit_audit(us_gen, jp_gen, us_pads, route, workers=args.workers)
        print("\n=== AUDIT SUMMARY ===", flush=True)
        print(json.dumps(audit_summary, indent=2), flush=True)

    report_path = os.path.join(OUT_DIR, "sync_report.json")
    full_report = {
        "source_m64": US_M64,
        "jp_boot_frames": 1579,
        "us_boot_frames": 1646,
        "boot_savings_frames": -67,
        "continuous_stage12": cont_report,
        "per_visit_audit_summary": audit_summary,
        "per_visit_audit": audit_visits,
    }
    with open(report_path, "w") as fp:
        json.dump(full_report, fp, indent=2)
    print(f"\nWrote complete sync report to {report_path}", flush=True)


if __name__ == "__main__":
    main()

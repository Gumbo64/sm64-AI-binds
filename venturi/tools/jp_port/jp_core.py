#!/usr/bin/env python3
"""Core US/JP SM64 WASM engine helpers, Upgraded LockstepSession, and Live Object Scanner."""
import ctypes
import math
import os
import struct
from sm64_binds import SM64GameGenerator, GamePad

# ---------------------------------------------------------------------------
# Paths & ROMs
# ---------------------------------------------------------------------------
BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
ROUTE_JSON = os.path.join(BASE_DIR, "docs/star120_7310m_route.json")
OUT_DIR = os.path.join(BASE_DIR, "tools/jp_port")
CHAIN_DIR = os.path.join(OUT_DIR, "chain")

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
    gCurrentArea=0xb09720,
    gCurrSaveFileNum=0x7ba0a0,
    gDialogBoxState=0xb09fd5,
    gDialogID=0x7bd208,
    gDialogLineNum=0x7bd20a,
    gGlobalTimer=0xb09e94,
    gLakituState=0xb097c8,
    gLastDialogPageStrPos=0xb09fda,
    gLastDialogResponse=0xb09fde,
    gMarioStates=0xb0a010,
    gMarioState=0x7bd700,
    gMenuMode=0x7bd210,
    gObjectPool=0xb8ca90,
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
    sDelayedWarpOp=0xb0a0ea,
    sDelayedWarpTimer=0xb0a100,
    gDynamicSurfacePartition=0xb06120,
    gStaticSurfacePartition=0xb07920,
    sDynamicSurfacePool=0xb06108,
    gSurfaceNodesAllocated=0xbb0890,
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
    gCurrentArea=0xa9e460,
    gCurrSaveFileNum=0x7b7ee0,
    gDialogBoxState=0xa9ed15,
    gDialogID=0x7baf48,
    gDialogLineNum=0x7baf4a,
    gGlobalTimer=0xa9ebd4,
    gLakituState=0xa9e508,
    gLastDialogPageStrPos=0xa9ed1a,
    gLastDialogResponse=0xa9ed1e,
    gMarioStates=0xa9ed50,
    gMarioState=0x7bb380,
    gMenuMode=0x7baf50,
    gObjectPool=0xb1f7d0,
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
    sDelayedWarpOp=0xa9ee2a,
    sDelayedWarpTimer=0xa9ee40,
    gDynamicSurfacePartition=0xa9ae60,
    gStaticSurfacePartition=0xa9c660,
    sDynamicSurfacePool=0xa9ae48,
    gSurfaceNodesAllocated=0xb435d0,
    gPaintingMarioYEntry=0xb1f064,
    gTimeStopState=0xb1f0b8,
    gTTCSpeedSetting=0xb43644,
    gLastCompletedCourseNum=0xb501f0,
    sSwimStrength=0x7bc3b8,
)

# JP Behavior script addresses (core/src/layout/jp.rs)
JP_BHV_STAR = 0x7f8a10
JP_BHV_STAR_SPAWN_COORDS = 0x7f8a40
JP_BHV_SPAWNED_STAR = 0x7f5230
JP_BHV_SPAWNED_STAR_NO_EXIT = 0x7f5250
JP_BHV_BOWSER_KEY = 0x7f61d0
JP_BHV_GRAND_STAR = 0x7f6200
JP_BHV_TOAD_MESSAGE = 0x7f7a30
JP_BHV_MIPS = 0x7f91c0
JP_BHV_HIDDEN_RED_COIN_STAR = 0x7f8a70
JP_BHV_HIDDEN_STAR = 0x7f8af0

JP_STAR_BEHAVIORS = {
    JP_BHV_STAR,
    JP_BHV_STAR_SPAWN_COORDS,
    JP_BHV_SPAWNED_STAR,
    JP_BHV_SPAWNED_STAR_NO_EXIT,
    JP_BHV_BOWSER_KEY,
    JP_BHV_GRAND_STAR,
}

# Common struct offsets (core/src/layout/common.rs)
OBJECT_SIZE = 608
OBJECT_COUNT = 240
OBJ_parentObj = 0x68
OBJ_activeFlags = 116
OBJ_numCollidedObjs = 0x76
OBJ_collidedObjs = 0x78
OBJ_oIntangibleTimer = 0x9C
OBJ_oPosX = 160
OBJ_oPosY = 164
OBJ_oPosZ = 168
OBJ_oForwardVel = 184
OBJ_oVelY = 0xB0
OBJ_oMoveAngleYaw = 200
OBJ_oFaceAnglePitch = 0xD0
OBJ_oSeesawPlatformPitchVel = 0xF4
OBJ_oAngleVelPitch = 0x114
OBJ_oHeldState = 0x124
OBJ_oInteractType = 304
OBJ_oInteractStatus = 0x134
OBJ_oAction = 332
OBJ_oSubAction = 0x150
OBJ_oTimer = 0x154
OBJ_oDamageOrCoinValue = 384
OBJ_oBehParams = 392
OBJ_behavior = 524
OBJ_collisionData = 0x218
INTERACT_COIN = 0x10
INTERACT_STAR_OR_KEY = 4096
TIME_STOP_MARIO_AND_DOORS = 0x08

SAVE_FILE_STRIDE = 112
SAVE_FILE_FLAGS = 8
SAVE_FILE_COURSE_STARS = 12
LAKITU_yaw = 124

MARIO_flags = 4
MARIO_action = 12
MARIO_prevAction = 16
MARIO_actionState = 24
MARIO_actionTimer = 26
MARIO_faceAngle = 44
MARIO_slideYaw = 56
MARIO_pos = 60
MARIO_vel = 72
MARIO_forwardVel = 84
MARIO_slideVelX = 88
MARIO_STATE_SIZE = 200
MARIO_interactObj = 0x78
MARIO_heldObj = 124
MARIO_usedObj = 0x80
MARIO_riddenObj = 0x84
MARIO_marioObj = 0x88
MARIO_numCoins = 168
MARIO_numStars = 170
MARIO_numLives = 173
MARIO_health = 174
MARIO_prevNumStarsForDialog = 184

ACT_GROUP_MASK = 0x000001C0
ACT_GROUP_CUTSCENE = 0x00000100
ACT_IDLE = 0x0C400201
ACT_STAR_DANCE_EXIT = 0x00001302
ACT_STAR_DANCE_WATER = 0x00001303
ACT_STAR_DANCE_NO_EXIT = 0x00001307
ACT_FALL_AFTER_STAR_GRAB = 0x00001904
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
ENDING_ACTS = {
    ACT_JUMBO_STAR_CUTSCENE,
    ACT_END_PEACH_CUTSCENE,
    ACT_CREDITS_CUTSCENE,
    ACT_END_WAVING_CUTSCENE,
}

MENU_MODE_COURSE_COMPLETE = 2
HUB_LEVELS = {6, 16, 26}
IMPORTANT_SF_MASK = 0x1F00033E

A_BTN = 0x8000
B_BTN = 0x4000
Z_TRIG = 0x2000
START_BTN = 0x1000
L_TRIG = 0x0020
R_TRIG = 0x0010
U_CBUTTONS = 0x0008
D_CBUTTONS = 0x0004
L_CBUTTONS = 0x0002
R_CBUTTONS = 0x0001
NEUTRAL_PAD = GamePad(0, 0, 0)


# ---------------------------------------------------------------------------
# Fast direct memory access
# ---------------------------------------------------------------------------
def _base_ptr(game):
    return ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value


def write_bytes(game, addr, data):
    ctypes.memmove(_base_ptr(game) + addr, data, len(data))


def dump_mutable(gen, game):
    base = _base_ptr(game)
    size = game.memory.data_len(game.store)
    chunks = []
    for start, end in gen.mutable_ranges:
        stop = size if end is None else min(end, size)
        if stop > start:
            chunks.append(ctypes.string_at(base + start, stop - start))
    return chunks


def restore_mutable(gen, game, chunks):
    base = _base_ptr(game)
    for (start, _), buf in zip(gen.mutable_ranges, chunks):
        ctypes.memmove(base + start, buf, len(buf))


def read_i8(base, addr): return ctypes.c_int8.from_address(base + addr).value
def read_i16(base, addr): return ctypes.c_int16.from_address(base + addr).value
def read_u16(base, addr): return ctypes.c_uint16.from_address(base + addr).value
def read_i32(base, addr): return ctypes.c_int32.from_address(base + addr).value
def read_u32(base, addr): return ctypes.c_uint32.from_address(base + addr).value
def read_f32(base, addr): return ctypes.c_float.from_address(base + addr).value


def object_slot(pool, pointer):
    """Convert a WASM object pointer to a slot, rejecting null and interior pointers."""
    slot, remainder = divmod(pointer - pool, OBJECT_SIZE)
    return slot if pointer and 0 <= slot < OBJECT_COUNT and remainder == 0 else None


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
    def ttc_speed(self): return read_i16(self.base, self.A["gTTCSpeedSetting"])

    @property
    def camera_selection_flags(self): return read_u16(self.base, self.A["sSelectionFlags"])
    @property
    def gt(self): return read_u32(self.base, self.A["gGlobalTimer"])
    @property
    def rng(self): return read_u16(self.base, self.A["gRandomSeed16"])
    @property
    def red_coins(self): return read_i8(self.base, self.A["gRedCoinsCollected"])
    @property
    def flags(self): return read_u32(self.base, self.A["gMarioStates"] + 4)
    @property
    def action(self): return read_u32(self.base, self.A["gMarioStates"] + MARIO_action)
    @property
    def prev_action(self): return read_u32(self.base, self.A["gMarioStates"] + MARIO_prevAction)
    @property
    def action_state(self): return read_u16(self.base, self.A["gMarioStates"] + MARIO_actionState)
    @property
    def action_timer(self): return read_u16(self.base, self.A["gMarioStates"] + MARIO_actionTimer)
    @property
    def yaw(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_faceAngle + 2)
    @property
    def lakitu_yaw(self): return read_i16(self.base, self.A["gLakituState"] + LAKITU_yaw)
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
    def fvel(self): return read_f32(self.base, self.A["gMarioStates"] + MARIO_forwardVel)
    @property
    def held_obj(self): return read_u32(self.base, self.A["gMarioStates"] + MARIO_heldObj)
    @property
    def coins(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_numCoins)
    @property
    def stars(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_numStars)
    @property
    def health(self): return read_i16(self.base, self.A["gMarioStates"] + MARIO_health)
    @property
    def save_flags(self):
        sf = max(1, read_i16(self.base, self.A["gCurrSaveFileNum"])) - 1
        return read_u32(self.base, self.A["gSaveBuffer"] + sf * SAVE_FILE_STRIDE + SAVE_FILE_FLAGS)
    @property
    def course_stars(self):
        sf = max(1, read_i16(self.base, self.A["gCurrSaveFileNum"])) - 1
        off = self.A["gSaveBuffer"] + sf * SAVE_FILE_STRIDE + SAVE_FILE_COURSE_STARS
        return ctypes.string_at(self.base + off, 25)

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

    def vel_dist(self, other):
        v1 = self.vel
        v2 = other.vel
        dx = v1[0] - v2[0]
        dy = v1[1] - v2[1]
        dz = v1[2] - v2[2]
        return math.sqrt(dx * dx + dy * dy + dz * dz)


# ---------------------------------------------------------------------------
# Live JP Object Scanner (Stars, Keys, Toad, MIPS)
# ---------------------------------------------------------------------------
def scan_jp_objects(sj, behaviors=None, star_or_key_only=False):
    """Return list of dicts {slot, bhv, pos, beh_params, star_idx, interact_type, action}."""
    base = sj.base
    pool = JP["gObjectPool"]
    out = []
    for i in range(240):
        off = pool + i * OBJECT_SIZE
        af = read_i16(base, off + OBJ_activeFlags)
        if af == 0:
            continue
        bhv = read_u32(base, off + OBJ_behavior)
        itype = read_u32(base, off + OBJ_oInteractType)
        if star_or_key_only:
            if not ((itype & INTERACT_STAR_OR_KEY) or bhv in JP_STAR_BEHAVIORS):
                continue
        elif behaviors is not None and bhv not in behaviors:
            continue
        x = read_f32(base, off + OBJ_oPosX)
        y = read_f32(base, off + OBJ_oPosY)
        z = read_f32(base, off + OBJ_oPosZ)
        bp = read_u32(base, off + OBJ_oBehParams)
        out.append({
            "slot": i,
            "bhv": bhv,
            "pos": (x, y, z),
            "beh_params": bp,
            "star_idx": (bp >> 24) & 0xFF,
            "interact_type": itype,
            "action": read_i32(base, off + OBJ_oAction),
        })
    return out


# ---------------------------------------------------------------------------
# .m64 I/O
# ---------------------------------------------------------------------------
def load_m64(path):
    raw = open(path, "rb").read()
    hdr = raw[:1024]
    body = raw[1024:]
    pads = [GamePad(*struct.unpack_from(">Hbb", body, i * 4)) for i in range(len(body) // 4)]
    return hdr, pads


def save_m64(path, template_hdr, pads, *, rom="jp"):
    if template_hdr and len(template_hdr) >= 1024:
        hdr = bytearray(template_hdr[:1024])
    else:
        hdr = bytearray(1024)
        hdr[0:4] = b"M64\x1a"
        struct.pack_into("<I", hdr, 4, 3)
        hdr[0x15] = 1
        hdr[0x1C] = 2
        struct.pack_into("<I", hdr, 0x20, 1)
        hdr[0xC4:0xC4 + 14] = b"SUPER MARIO 64"
    n = len(pads)
    struct.pack_into("<I", hdr, 0x0C, n * 2)
    struct.pack_into("<I", hdr, 0x18, n)
    crc, country = {"jp": (0x4EAA3D0E, 0x004A), "us": (0x635A2BFF, 0x0045)}[rom]
    struct.pack_into("<I", hdr, 0xE4, crc)
    struct.pack_into("<H", hdr, 0xE8, country)
    body = b"".join(struct.pack(">Hbb", p.button & 0xFFFF, p.stick_x, p.stick_y) for p in pads)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(hdr)
        fp.write(body)


def pads_to_tuples(pads):
    return [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads]


def tuples_to_pads(tups):
    return [GamePad(b, sx, sy) for (b, sx, sy) in tups]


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


def save_menu_mash_pad(sj, prev_btn):
    if sj.in_save_menu() or sj.act_select:
        return GamePad(A_BTN if not (prev_btn & A_BTN) else 0, 0, 0)
    return dialog_mash_pad(sj, prev_btn)


# ---------------------------------------------------------------------------
# Upgraded Lockstep US + JP Synchronizer
# ---------------------------------------------------------------------------
class LockstepSession:
    """Upgraded Lockstep US+JP synchronizer with:
      - Paired dialog + post-dialog time_stop/action_timer/action alignment
      - Non-dialog TIME_STOP_MARIO_AND_DOORS (0x08) star-spawn cutscene sync
      - Pause-menu accidental Exit-Course protection (fixes V029 VCutM!)
      - Generic NPC/Sign A->B swap
      - Busy / Save Menu / Act Select sync
    """
    def __init__(self, g_us, u_idx, g_jp, us_pads, jp_pads_out=None, prev_jp_btn=0, jp_gen=None, pd_gain=None):
        self.g_us = g_us
        self.u_idx = u_idx
        self.g_jp = g_jp
        self.us_pads = us_pads
        self.jp_pads = jp_pads_out if jp_pads_out is not None else []
        self.prev_jp_btn = prev_jp_btn
        self.jp_gen = jp_gen
        self.pd_gain = pd_gain  # Optional (kp, kd, cap) for closed-loop US-trajectory tracking
        self.su = FastState(g_us, US)
        self.sj = FastState(g_jp, JP)
        self.in_paired_npc_dlg = False
        self.in_paired_mstop = False
        self.dialogs_synced = []
        self.busy_adjusts = 0
        self.a_to_b_swaps = []
        self._pause_snap = None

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

        # 0B. Unpaired hub/milestone dialog (e.g., 50★/70★ star-door announcement when star count is offset by +/-1):
        #     flush JP's unpaired DIALOG_ACTS while holding US in place so pos stays 0.00u aligned!
        if (sj.action in DIALOG_ACTS) and (su.action not in DIALOG_ACTS) and not su.in_blocking_dialog() and su.level in HUB_LEVELS and sj.level == su.level:
            guard = 0
            while guard < 180 and ((sj.action in DIALOG_ACTS) or sj.in_blocking_dialog() or (sj.time_stop & 0x48)):
                self._step_jp(dialog_mash_pad(sj, self.prev_jp_btn))
                guard += 1
            self.busy_adjusts += 1
            return
        if (su.action in DIALOG_ACTS) and (sj.action not in DIALOG_ACTS) and not sj.in_blocking_dialog() and su.level in HUB_LEVELS and sj.level == su.level:
            guard = 0
            while guard < 180 and self.u_idx < len(self.us_pads) and ((su.action in DIALOG_ACTS) or su.in_blocking_dialog() or (su.time_stop & 0x48)):
                self._step_us()
                guard += 1
            self.busy_adjusts += 1
            return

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

                # Sync post-dialog time_stop (incl. TIME_STOP_DIALOG 0x40 for V040 CotMC!), DIALOG_ACTS, ACT_STAR_DANCE_NO_EXIT, and transition
                for _ in range(25):
                    u_ts = (su.time_stop & 0x4A) != 0
                    j_ts = (sj.time_stop & 0x4A) != 0
                    u_da = su.action in DIALOG_ACTS
                    j_da = sj.action in DIALOG_ACTS
                    u_sd = su.action == ACT_STAR_DANCE_NO_EXIT
                    j_sd = sj.action == ACT_STAR_DANCE_NO_EXIT
                    if (
                        u_ts == j_ts
                        and u_da == j_da
                        and u_sd == j_sd
                        and (su.transition == 0) == (sj.transition == 0)
                    ):
                        # If both in ACT_STAR_DANCE_NO_EXIT, align action_timer if off by 1-3 frames
                        if u_sd and j_sd and su.action_timer != sj.action_timer:
                            if sj.action_timer < su.action_timer:
                                self._step_jp(NEUTRAL_PAD)
                                continue
                            else:
                                self._step_us()
                                continue
                        break
                    if (
                        (j_ts and not u_ts)
                        or (j_da and not u_da)
                        or (j_sd and not u_sd)
                        or (sj.transition != 0 and su.transition == 0)
                    ):
                        self._step_jp(NEUTRAL_PAD)
                    elif (
                        (u_ts and not j_ts)
                        or (u_da and not j_da)
                        or (u_sd and not j_sd)
                        or (su.transition != 0 and sj.transition == 0)
                    ):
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

        # 1B. Paired non-dialog TIME_STOP_MARIO_AND_DOORS (0x08) exit sync (star spawn cutscenes!)
        # Only sync EXIT once BOTH have entered mstop — never fast-forward US 24f if JP is 1f away from coin #100!
        if su.level == sj.level and not su.busy() and not sj.busy():
            u_mstop = (su.time_stop & 0x08) != 0
            j_mstop = (sj.time_stop & 0x08) != 0
            if u_mstop and j_mstop:
                self.in_paired_mstop = True
            elif self.in_paired_mstop:
                if j_mstop and not u_mstop:
                    for _ in range(40):
                        self._step_jp(NEUTRAL_PAD)
                        if (sj.time_stop & 0x08) == 0 or sj.busy():
                            break
                    self.in_paired_mstop = False
                    self.busy_adjusts += 1
                    return
                elif u_mstop and not j_mstop:
                    for _ in range(40):
                        if self.u_idx >= len(self.us_pads):
                            break
                        self._step_us()
                        if (su.time_stop & 0x08) == 0 or su.busy():
                            break
                    self.in_paired_mstop = False
                    self.busy_adjusts += 1
                    return
                else:
                    self.in_paired_mstop = False

        # 2. Busy / transition / save menu / act select sync
        u_busy = su.busy()
        j_busy = sj.busy()
        if u_busy != j_busy and su.level == sj.level:
            if j_busy and not u_busy:
                for _ in range(8):
                    p = NEUTRAL_PAD
                    if sj.in_save_menu() or sj.act_select:
                        p = GamePad(A_BTN if not (self.prev_jp_btn & A_BTN) else 0, 0, 0)
                    elif sj.play_mode == 2:
                        # Still paused on JP while US unpaused: press START!
                        p = GamePad(START_BTN if not (self.prev_jp_btn & START_BTN) else 0, 0, 0)
                    self._step_jp(p)
                    if not sj.busy():
                        self.busy_adjusts += 1
                        return
            elif u_busy and not j_busy:
                for _ in range(8):
                    if self.u_idx >= len(self.us_pads):
                        break
                    self._step_us()
                    if not su.busy():
                        self.busy_adjusts += 1
                        return

        # 2B. Landing/exit-cutscene sync (ACT_EXIT_LAND_SAVE_DIALOG 0x1327,
        #     ACT_SPAWN_NO_SPIN_LANDING 0x1325, ACT_SPAWN_SPIN_LANDING 0x1323,
        #     ACT_EXIT_AIRBORNE 0x1926):
        #     prevents 1-frame offset on first playable frame after Castle exit or course spawn!
        if su.level == sj.level and not su.busy() and not sj.busy():
            if su.action in (0x00001926, 0x0000192B, 0x00001320, 0x00001321) and sj.action == su.action and su.action_timer != sj.action_timer:
                if sj.action_timer < su.action_timer and (su.action_timer - sj.action_timer) <= 16:
                    while sj.action == su.action and sj.action_timer < su.action_timer:
                        self._step_jp(NEUTRAL_PAD)
                    self.busy_adjusts += 1
                    return
                elif su.action_timer < sj.action_timer and (sj.action_timer - su.action_timer) <= 16:
                    while self.u_idx < len(self.us_pads) and su.action == sj.action and su.action_timer < sj.action_timer:
                        self._step_us()
                    self.busy_adjusts += 1
                    return
            _LAND_ACTS = (0x00001327, 0x00001325, 0x00001323, 0x00020467)
            u_land = su.action in _LAND_ACTS
            j_land = sj.action in _LAND_ACTS
            if u_land != j_land and su.pos_dist(sj) < 25.0:
                if j_land and not u_land:
                    for _ in range(120):
                        if sj.in_save_menu() or sj.in_blocking_dialog():
                            p_l = save_menu_mash_pad(sj, self.prev_jp_btn)
                        elif sj.action == 0x00001327:
                            p_l = GamePad(A_BTN if not (self.prev_jp_btn & A_BTN) else 0, 0, 0)
                        else:
                            p_l = NEUTRAL_PAD
                        self._step_jp(p_l)
                        if sj.action not in _LAND_ACTS or (sj.busy() and not sj.in_save_menu() and sj.action != 0x00001327):
                            break
                    self.busy_adjusts += 1
                    return
                elif u_land and not j_land:
                    for _ in range(120):
                        if self.u_idx >= len(self.us_pads):
                            break
                        self._step_us()
                        if su.action not in _LAND_ACTS or su.busy():
                            break
                    self.busy_adjusts += 1
                    return

        # 3. Normal 1-frame lockstep with:
        #    (a) Pause-menu accidental Exit-Course protection (fixes V029 VCutM!)
        #    (b) Automatic Toad/NPC A->B swap
        #    (c) Camera-yaw-compensated stick rotation (matches world intendedYaw!)
        if self.u_idx >= len(self.us_pads):
            return
        pad = self.us_pads[self.u_idx]
        prev_u_act = su.action
        both_paused = (su.play_mode == 2 and sj.play_mode == 2)
        if both_paused and self._pause_snap is None and self.jp_gen is not None:
            self._pause_snap = (
                dump_mutable(self.jp_gen, self.g_jp),
                len(self.jp_pads),
                self.prev_jp_btn,
                self.u_idx,
            )
        elif su.play_mode == 0 and sj.play_mode == 0:
            self._pause_snap = None
        jp_pre_chunks = dump_mutable(self.jp_gen, self.g_jp) if (both_paused and self.jp_gen is not None) else None

        # Compute camera yaw diff & optional closed-loop PD correction BEFORE stepping!
        d_cam = 0
        pd_corr = None
        can_steer = (
            not su.busy()
            and not sj.busy()
            and su.level == sj.level
            and su.area == sj.area
            and su.action not in DIALOG_ACTS
            and sj.action not in DIALOG_ACTS
            and (su.time_stop & 0x08) == 0
            and (sj.time_stop & 0x08) == 0
        )
        if can_steer:
            if pad.stick_x != 0 or pad.stick_y != 0:
                d_cam = angle_diff_u16(su.lakitu_yaw, sj.lakitu_yaw)
            if self.pd_gain is not None:
                kp, kd, cap = self.pd_gain
                up = su.pos; jp = sj.pos
                uv = su.vel; jv = sj.vel
                ex = (up[0] - jp[0]) + kd * (uv[0] - jv[0])
                ez = (up[2] - jp[2]) + kd * (uv[2] - jv[2])
                emag = math.hypot(ex, ez)
                if 0.6 < emag < 350.0:
                    world_yaw = math.atan2(ex, ez)
                    a = world_yaw - sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
                    corr = min(cap, kp * emag)
                    pd_corr = (corr * math.sin(a), -corr * math.cos(a))

        self._step_us()

        jp_pad = turned_pad(pad, d_cam) if abs(d_cam) >= 16 else pad
        # Never allow US stick_y on save menu to accidentally move JP cursor onto "Save & Quit"!
        if sj.in_save_menu() and (jp_pad.stick_x != 0 or jp_pad.stick_y != 0):
            jp_pad = GamePad(jp_pad.button, 0, 0)
        if pd_corr is not None:
            nsx = max(-127, min(127, int(round(jp_pad.stick_x + pd_corr[0]))))
            nsy = max(-127, min(127, int(round(jp_pad.stick_y + pd_corr[1]))))
            jp_pad = GamePad(jp_pad.button, nsx, nsy)
        if (
            (jp_pad.button & A_BTN)
            and not (jp_pad.button & B_BTN)
            and prev_u_act not in TALK_START_ACTS
            and su.action in TALK_START_ACTS
        ):
            jp_pad = GamePad((jp_pad.button & ~A_BTN) | B_BTN, jp_pad.stick_x, jp_pad.stick_y)
            self.a_to_b_swaps.append({
                "us_frame": self.u_idx,
                "level": su.level,
                "action": hex(su.action),
            })

        self._step_jp(jp_pad)

        # If we were paused and US did NOT exit course (play_mode != 4) while JP accidentally selected EXIT COURSE (play_mode == 4)!
        if su.play_mode != 4 and sj.play_mode == 4 and (jp_pre_chunks is not None or self._pause_snap is not None):
            if self._pause_snap is not None and su.play_mode == 0:
                snap_chunks, snap_jlen, snap_btn, snap_uidx = self._pause_snap
                restore_mutable(self.jp_gen, self.g_jp, snap_chunks)
                sj.refresh_base()
                del self.jp_pads[snap_jlen:]
                self.prev_jp_btn = snap_btn
                steps_elapsed = self.u_idx - snap_uidx
                for k in range(steps_elapsed):
                    p_unp = GamePad(START_BTN, 0, 0) if k == steps_elapsed - 2 else NEUTRAL_PAD
                    self._step_jp(p_unp)
                self._pause_snap = None
                self.busy_adjusts += 1
            elif jp_pre_chunks is not None:
                restore_mutable(self.jp_gen, self.g_jp, jp_pre_chunks)
                sj.refresh_base()
                self.jp_pads.pop()
                fix_pad = GamePad(START_BTN, 0, 0) if su.play_mode == 0 else NEUTRAL_PAD
                self._step_jp(fix_pad)
                self.busy_adjusts += 1


# ---------------------------------------------------------------------------
# Visit Success Predicate
# ---------------------------------------------------------------------------
def target_star_bits(us_cs0, us_cs1):
    return bytes((us_cs1[i] & (~us_cs0[i])) & 0x7F for i in range(25))


def target_sf_bits(us_sf0, us_sf1):
    return (us_sf1 & (~us_sf0)) & IMPORTANT_SF_MASK


def check_visit_passed(visit, su, sj, us_start_cs, us_start_sf, jp_start_cs, jp_start_sf,
                       expected_next_level=None, max_hub_dist=None, expected_next_area=None):
    us_sb = target_star_bits(us_start_cs, su.course_stars)
    jp_sb = target_star_bits(jp_start_cs, sj.course_stars)
    if jp_sb != us_sb:
        return False

    if target_sf_bits(jp_start_sf, sj.save_flags) != target_sf_bits(us_start_sf, su.save_flags):
        return False

    if visit["level"] == 34:
        return sj.action in ENDING_ACTS or sj.level == 25
    if expected_next_level is not None:
        if sj.level != expected_next_level:
            return False
        if expected_next_area is not None and sj.area != expected_next_area:
            return False
    if max_hub_dist is not None and su.pos_dist(sj) > max_hub_dist:
        return False
    return True


def check_jp_only_passed(visit, sj, req_star_bits, req_sf_bits, jp_start_cs, jp_start_sf,
                         expected_next_level, expected_next_area=None):
    jp_sb = target_star_bits(jp_start_cs, sj.course_stars)
    if jp_sb != req_star_bits:
        return False
    if target_sf_bits(jp_start_sf, sj.save_flags) != req_sf_bits:
        return False
    if visit["level"] == 34:
        return sj.action in ENDING_ACTS or sj.level == 25
    if expected_next_level is not None:
        if sj.level != expected_next_level:
            return False
        if expected_next_area is not None and sj.area != expected_next_area:
            return False
    return True


def angle_diff_u16(a, b):
    d = (a - b) & 0xFFFF
    return d - 65536 if d >= 32768 else d


def _eff_stick(rx, ry):
    """Exact SM64 adjust_analog_stick(rawStickX, rawStickY) -> (stickX, stickY, stickMag)."""
    ex = float(rx + 6) if rx <= -8 else (float(rx - 6) if rx >= 8 else 0.0)
    ey = float(ry + 6) if ry <= -8 else (float(ry - 6) if ry >= 8 else 0.0)
    mag = math.hypot(ex, ey)
    if mag > 64.0:
        scale = 64.0 / mag
        ex *= scale
        ey *= scale
        mag = 64.0
    return ex, ey, mag


def turned_pad(pad, d_u16):
    """Rotate stick (sx, sy) by d_u16 = us_cam_yaw - jp_cam_yaw inverting SM64's exact deadzone."""
    if abs(d_u16) < 16 or (pad.stick_x == 0 and pad.stick_y == 0):
        return pad
    ex, ey, emag = _eff_stick(pad.stick_x, pad.stick_y)
    if emag < 1e-6:
        return GamePad(pad.button, 0, 0)
    target_a = math.atan2(ex, -ey) + d_u16 * (2.0 * math.pi / 65536.0)
    # When US stick is saturated (emag >= 63.99), use a larger radius (100) so near-cardinal
    # components stay well outside SM64's [-7,+7] deadzone and match exact intendedYaw!
    r_use = 100.0 if emag >= 63.99 else emag
    tx = r_use * math.sin(target_a)
    ty = -r_use * math.cos(target_a)

    def _cands(t):
        out = []
        if abs(t) < 2.5:
            out.extend([0, 8 if t >= 0 else -8])
        if t >= 1.0:
            base = max(8, min(127, int(round(t)) + 6))
            out.extend([base - 1, base, base + 1])
        elif t <= -1.0:
            base = min(-8, max(-127, int(round(t)) - 6))
            out.extend([base - 1, base, base + 1])
        return sorted(set(max(-127, min(127, c)) for c in out if c == 0 or abs(c) >= 8))

    best = (1e18, pad.stick_x, pad.stick_y)
    cxs = _cands(tx) or [0]
    cys = _cands(ty) or [0]
    for rx in cxs:
        for ry in cys:
            cx, cy, cmag = _eff_stick(rx, ry)
            if cmag < 1e-6:
                continue
            ca = math.atan2(cx, -cy)
            da = abs((ca - target_a + math.pi) % (2.0 * math.pi) - math.pi)
            dm = abs(cmag - emag)
            loss = da * 200.0 + dm * 0.5
            if loss < best[0]:
                best = (loss, rx, ry)
    return GamePad(pad.button, best[1], best[2])

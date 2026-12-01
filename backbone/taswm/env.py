"""Shared paths, sm64env pool loader, and exact .m64 I/O helpers for taswm."""
import glob
import json
import os
import struct
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if os.environ.get("TASWM_COLAB") == "1":
    ORIG = "/content/taswm_work"
    V2 = ORIG
    ROM = ""
    ARCHIVE_WM = HERE
    ARCHIVE_DATA = "/content/taswm_work/data"
    DATA_DIR = "/content/taswm_work/data"
    CKPT_DIR = "/content/drive/MyDrive/taswm/ckpt_xl"
    RUNS_DIR = "/content/drive/MyDrive/taswm/runs_xl"
else:
    ORIG = "/workspaces/sm64-combined/sm64-AI-binds"
    V2 = os.path.join(ORIG, "objective-rrt-v2")
    ROM = os.path.join(ORIG, "baserom.us.z64")
    ARCHIVE_WM = "/workspaces/sm64-combined/archive/papers-lab/sm64-AI-binds/backbone/wm"
    ARCHIVE_DATA = "/workspaces/sm64-combined/archive/papers-lab/wmdata"
    SM64ENV_DIR = os.path.join(ARCHIVE_WM, "lib3")
    if SM64ENV_DIR not in sys.path:
        sys.path.insert(0, SM64ENV_DIR)
    DATA_DIR = os.path.join(HERE, "data")
    CKPT_DIR = os.path.join(HERE, "ckpt")
    RUNS_DIR = os.path.join(HERE, "runs")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(CKPT_DIR, exist_ok=True)
os.makedirs(RUNS_DIR, exist_ok=True)

SCHEMA = json.load(open(os.path.join(ORIG, "backbone/data/schema.json")))
INT_COLS = SCHEMA["int_cols"]
FLT_COLS = SCHEMA["flt_cols"]
EVENTS = SCHEMA["events"]

ENV = {
    "OBRRT_MOVES": "1", "OBRRT_MOVE_GA": "1", "OBRRT_MOVE_GA_EXTRA": "1",
    "OBRRT_MOVES_MODES": "1", "OBRRT_MOVES_EXTRA": "1", "OBRRT_MOVES_SEEDED": "1",
    "OBRRT_CALM": "1", "OBRRT_LAKITU_ARC": "1", "OBRRT_PAINTING_FAST": "1",
    "OBRRT_GP_CATCH": "1", "OBRRT_SWIM_HOLD": "1", "OBRRT_TECH": "all",
}

A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
START_BTN = 0x1000


def ci(name: str) -> int:
    return INT_COLS.index(name)


def cf(name: str) -> int:
    return FLT_COLS.index(name)


def zone_tris():
    """Load merged static collision triangles for all zones."""
    best = {}
    for d in ("tree14", "tas120"):
        for z in glob.glob(os.path.join(ORIG, "backbone/data", d, "zones", "*.f32")):
            lv, ar = map(int, os.path.basename(z)[:-4].split("_"))
            t = np.fromfile(z, np.float32).reshape(-1, 18)
            if len(t) > len(best.get((lv, ar), ())):
                best[(lv, ar)] = t
    return best


def make_pool(n: int, threads: int = 8, configure: bool = True):
    for k, v in ENV.items():
        os.environ.setdefault(k, v)
    import sm64env
    if configure:
        sm64env.Pool.configure()
    pool = sm64env.Pool(ROM, n, threads)
    for (lv, ar), t in zone_tris().items():
        pool.set_zone(lv, ar, t)
    return pool


def read_movie(path: str) -> np.ndarray:
    """Read raw or M64-headered movie as uint32 pads: (btn<<16) | ((x&0xff)<<8) | (y&0xff)."""
    b = open(path, "rb").read()
    if len(b) >= 0x400 and b[:4] == b"M64\x1a":
        n = int.from_bytes(b[0x18:0x1C], "little")
        body = b[0x400:]
        body = body[: min(n * 4, len(body) // 4 * 4)]
    else:
        body = b[: len(body := b) // 4 * 4]
    a = np.frombuffer(body, np.uint8).reshape(-1, 4)
    btn = (a[:, 0].astype(np.uint32) << 8) | a[:, 1]
    return (btn << 16) | (a[:, 2].astype(np.uint32) << 8) | a[:, 3]


def write_movie(path: str, pads: np.ndarray, header_from: str = None):
    """Write uint32 pads as raw .m64 (same format used by campaign/tasplay/credits.py)
    or with M64 header if header_from is provided and headered."""
    p = np.asarray(pads, dtype=np.uint32)
    out = np.empty((len(p), 4), dtype=np.uint8)
    out[:, 0] = (p >> 24) & 0xFF
    out[:, 1] = (p >> 16) & 0xFF
    out[:, 2] = (p >> 8) & 0xFF
    out[:, 3] = p & 0xFF
    body = out.tobytes()
    hdr = b""
    if header_from and os.path.exists(header_from):
        hb = open(header_from, "rb").read(0x400)
        if len(hb) == 0x400 and hb[:4] == b"M64\x1a":
            hb = bytearray(hb)
            hb[0x18:0x1C] = struct.pack("<I", len(p))
            hdr = bytes(hb)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        if hdr:
            f.write(hdr)
        f.write(body)
    os.replace(tmp, path)


def pack_pads(btn, x, y) -> np.ndarray:
    btn = np.asarray(btn, dtype=np.uint32)
    x = np.clip(np.round(x), -128, 127).astype(np.int32) & 0xFF
    y = np.clip(np.round(y), -128, 127).astype(np.int32) & 0xFF
    return (btn << 16) | (x.astype(np.uint32) << 8) | y.astype(np.uint32)


def unpack_pads(p: np.ndarray):
    p = np.asarray(p, dtype=np.uint32)
    btn = (p >> 16) & 0xFFFF
    x = ((p >> 8) & 0xFF).astype(np.uint8).astype(np.int8).astype(np.int32)
    y = (p & 0xFF).astype(np.uint8).astype(np.int8).astype(np.int32)
    return btn, x, y


def world_to_pad(th: np.ndarray, mag: np.ndarray, btn_bits: np.ndarray, cam_yaw_rad: np.ndarray) -> np.ndarray:
    """Convert world-frame stick (theta, mag in [0,1]) + button bitmask to N64 GamePad uint32,
    inverting SM64's ±6 deadzone shift accurately."""
    rel = th - cam_yaw_rad
    r = 64.0 * np.sqrt(np.clip(mag, 0.0, 1.0))
    xp = r * np.sin(rel)
    yp = -r * np.cos(rel)
    # Undo SM64 deadzone shift (process_stick: >=8 -> -6, <=-8 -> +6)
    sx = np.where(xp > 0.5, xp + 6.0, np.where(xp < -0.5, xp - 6.0, 0.0))
    sy = np.where(yp > 0.5, yp + 6.0, np.where(yp < -0.5, yp - 6.0, 0.0))
    sx = np.where(mag < 0.02, 0.0, sx)
    sy = np.where(mag < 0.02, 0.0, sy)
    return pack_pads(btn_bits, sx, sy)

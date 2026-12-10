#!/usr/bin/env python3
"""Real-N64 per-visit VI scorer (`venturi_cli.py vi-score`).

Measures real-time N64 vertical interrupts (VIs, 60 Hz NTSC) per chronological
visit `V000..V0NN` of a 120* `.m64` by replaying it on headless
`libmupen64plus.so.2` (stock core CPU timing model, HLE RSP, null RDP that
completes display lists instantly):

  * DETERMINISTIC (v87): mupen64plus-core 2.6.0 defaults `Core/RandomizeInterrupt
    = True`, which adds `rand()` jitter (seeded from `time(NULL)`) to PI/SI DMA
    interrupt timing.  That made identical movies score +-1..8 VIs apart (DDD
    V029/V030/V032).  The harness now forces `RandomizeInterrupt = False`
    (`--randomize-interrupt` restores the old jittered behaviour for studies);

  * a tiny GFX plugin counts `UpdateScreen()` calls (the core invokes it on
    EVERY vertical interrupt) -> exact emulated VI counter;
  * a tiny input plugin plays the movie with the Mupen64Plus `+1f` neutral boot
    poll (AGENTS.md rule 6) and records, at every controller poll, the VI
    counter + N64 RDRAM `gGlobalTimer` / `gCurrLevelNum` (alignment check);
  * every run uses a FRESH blank EEPROM `HOME` (temp dir).

Visit boundaries come from `tools/gpu_matrix/segment_db.extract_visit_boundaries`
(WASM replay) so `V###` ids align 1-to-1 with `segment_db_{us,jp}.json`.

Per visit:  dur_frames = input frames (polls), dur_vis = VIs elapsed,
            lag_vis = dur_vis - 2 * dur_frames  (SM64 runs at 30 fps = 2 VI/frame).

CAVEAT: the null video plugin renders nothing, so RDP fill-rate lag (overdraw,
transparent layers, big water/fog surfaces) is NOT in `dur_vis`; only CPU/RSP
lag and VI-phase effects are. The per-visit hardware lag RISK breakdown
(active objects, dynamic-collision objects, billboard/particle objects, camera
`cf`, star-dance facing yaw) flags RDP hotspots explicitly (`rdp_hotspot`).

Usage:
  vi_scorer.py score  --m64 F.m64 --rom us [--out vi.json] [--visits V089..V099]
  vi_scorer.py bench  --rom us --m64 A.m64 --m64 B.m64 ... --out-dir DIR [--diff-visits V089..V099]
  vi_scorer.py self-test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = Path(__file__).resolve().parent
BASE_DIR = THIS_DIR.parent
sys.path.insert(0, str(THIS_DIR / "jp_port"))
sys.path.insert(0, str(THIS_DIR / "gpu_matrix"))
sys.path.insert(0, str(THIS_DIR))

LIBM64P = "/usr/lib/x86_64-linux-gnu/libmupen64plus.so.2"
RSP_HLE = "/usr/lib/x86_64-linux-gnu/mupen64plus/mupen64plus-rsp-hle.so"
M64P_DATA = "/usr/share/games/mupen64plus"
ROMS = {
    "us": "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64",
    "jp": "/workspaces/sm64-combined/baserom.jp.z64",
}
# Real N64 virtual addresses (KSEG0) read from RDRAM at every poll for alignment checks.
N64 = {
    "us": {"gGlobalTimer": 0x8032D5D4, "gCurrLevelNum": 0x8032DDF8},
    "jp": {"gGlobalTimer": 0x8032C694, "gCurrLevelNum": 0x8032CE98},
}
# Levels known for heavy RDP fill (transparent water/fog/lava, big skyboxes, particles).
RDP_HEAVY_LEVELS = {"DDD", "WDW", "JRB", "RR", "TTC", "BitS", "BitFS", "LLL", "SSL", "WF", "SL", "CCM", "THI"}

_C_SRC = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <dlfcn.h>
#define M64P_PLUGIN_PROTOTYPES 1
#include <mupen64plus/m64p_types.h>
#include <mupen64plus/m64p_plugin.h>
#include <mupen64plus/m64p_frontend.h>

#if defined(BUILD_GFX)
static GFX_INFO g;
EXPORT volatile long vis_vi_count = 0;
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n, int *c) {
  if (t) *t = M64PLUGIN_GFX; if (v) *v = 0x020000; if (a) *a = 0x020200; if (n) *n = "vi-scorer gfx"; if (c) *c = 0; return M64ERR_SUCCESS; }
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *c, void (*d)(void *, int, const char *)) { return M64ERR_SUCCESS; }
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT int CALL InitiateGFX(GFX_INFO info) { g = info; return 1; }
EXPORT void CALL ProcessDList(void) { *g.MI_INTR_REG |= 0x20; g.CheckInterrupts(); }
EXPORT void CALL ProcessRDPList(void) { *g.MI_INTR_REG |= 0x20; g.CheckInterrupts(); }
EXPORT void CALL ChangeWindow(void) {}
EXPORT void CALL MoveScreen(int x, int y) {}
EXPORT void CALL ShowCFB(void) {}
EXPORT void CALL UpdateScreen(void) { vis_vi_count++; }   /* called by the core on every VI */
EXPORT void CALL ViStatusChanged(void) {}
EXPORT void CALL ViWidthChanged(void) {}
EXPORT void CALL ReadScreen2(void *d, int *w, int *h, int f) {}
EXPORT void CALL SetRenderingCallback(void (*cb)(int)) {}
EXPORT void CALL ResizeVideoOutput(int w, int h) {}
EXPORT void CALL FBWrite(unsigned int a, unsigned int s) {}
EXPORT void CALL FBRead(unsigned int a) {}
EXPORT void CALL FBGetFrameBufferInfo(void *p) {}
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}

#elif defined(BUILD_INPUT)
static unsigned char *movie; static long nframes, poll, quit_at = -1, lead = 1;
static int (*core_do)(m64p_command, int, void *);
static unsigned char *(*dbg_ptr)(int);
static volatile long *vi_ptr; static FILE *out; static unsigned a_gt, a_lv;
static unsigned rd32(unsigned char *r, unsigned a) { a &= 0x7FFFFF; return *(uint32_t *)(r + a); }
static int rd16(unsigned char *r, unsigned a) { a &= 0x7FFFFF; return (int16_t)(*(uint16_t *)(r + (a ^ 2))); }
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n, int *c) {
  if (t) *t = M64PLUGIN_INPUT; if (v) *v = 0x020000; if (a) *a = 0x020100; if (n) *n = "vi-scorer input"; if (c) *c = 0; return M64ERR_SUCCESS; }
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle core, void *ctx, void (*dbg)(void *, int, const char *)) {
  core_do = (int (*)(m64p_command, int, void *))dlsym(core, "CoreDoCommand");
  dbg_ptr = (unsigned char *(*)(int))dlsym(core, "DebugMemGetPointer");
  vi_ptr = (volatile long *)dlsym(RTLD_DEFAULT, "vis_vi_count");
  FILE *fp = fopen(getenv("VIS_M64"), "rb"); if (!fp) return M64ERR_INPUT_NOT_FOUND;
  fseek(fp, 0, SEEK_END); long n = ftell(fp); fseek(fp, 0x400, SEEK_SET);
  nframes = (n - 0x400) / 4; movie = malloc(nframes * 4 + 4);
  if (fread(movie, 4, nframes, fp) != (size_t)nframes) return M64ERR_INPUT_NOT_FOUND; fclose(fp);
  quit_at = atol(getenv("VIS_QUIT_AT")); lead = atol(getenv("VIS_LEAD"));
  a_gt = strtoul(getenv("VIS_A_GT"), 0, 0); a_lv = strtoul(getenv("VIS_A_LV"), 0, 0);
  out = fopen(getenv("VIS_OUT"), "wb");
  return M64ERR_SUCCESS; }
EXPORT m64p_error CALL PluginShutdown(void) { if (out) fflush(out); return M64ERR_SUCCESS; }
EXPORT void CALL InitiateControllers(CONTROL_INFO ci) {
  for (int i = 0; i < 4; i++) { ci.Controls[i].Present = i == 0; ci.Controls[i].RawData = 0; ci.Controls[i].Plugin = PLUGIN_NONE; } }
EXPORT void CALL GetKeys(int c, BUTTONS *k) {
  k->Value = 0; if (c != 0) return;
  if (poll == 0) { int off = 0; core_do(M64CMD_CORE_STATE_SET, M64CORE_SPEED_LIMITER, &off); }
  long f = poll - lead;               /* +1f neutral boot poll(s) */
  if (f >= 0 && f < nframes) memcpy(&k->Value, movie + f * 4, 4);
  unsigned char *r = dbg_ptr ? dbg_ptr(1) : NULL;
  int32_t rec[4] = { (int32_t)poll, (int32_t)(vi_ptr ? *vi_ptr : -1),
                     r ? (int32_t)rd32(r, a_gt) : -1, r ? rd16(r, a_lv) : -1 };
  fwrite(rec, sizeof rec, 1, out);
  poll++;
  if (poll > quit_at) { fflush(out); core_do(M64CMD_STOP, 0, NULL); } }
EXPORT void CALL ControllerCommand(int c, unsigned char *cmd) {}
EXPORT void CALL ReadController(int c, unsigned char *cmd) {}
EXPORT void CALL SDL_KeyDown(int m, int k) {}
EXPORT void CALL SDL_KeyUp(int m, int k) {}
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}

#else  /* frontend */
static void dbgcb(void *c, int l, const char *m) { if (l <= 1) fprintf(stderr, "[m64p] %s\n", m); }
static void stcb(void *c, m64p_core_param p, int v) {}
int main(int argc, char **argv) {
  if (argc < 5) { fprintf(stderr, "vis_frontend ROM RSP INPUT GFX\n"); return 2; }
  void *core = dlopen(getenv("VIS_CORE") ? getenv("VIS_CORE") : "libmupen64plus.so.2", RTLD_NOW | RTLD_GLOBAL);
  if (!core) { fprintf(stderr, "core: %s\n", dlerror()); return 1; }
  m64p_error (*Startup)(int, const char *, const char *, void *, ptr_DebugCallback, void *, ptr_StateCallback) = dlsym(core, "CoreStartup");
  m64p_error (*Do)(m64p_command, int, void *) = dlsym(core, "CoreDoCommand");
  m64p_error (*Attach)(m64p_plugin_type, m64p_dynlib_handle) = dlsym(core, "CoreAttachPlugin");
  if (Startup(0x020001, getenv("HOME"), getenv("VIS_DATA"), NULL, dbgcb, NULL, stcb)) return 1;
  FILE *f = fopen(argv[1], "rb"); fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
  void *rom = malloc(n); if (fread(rom, 1, n, f) != (size_t)n) return 1; fclose(f);
  if (Do(M64CMD_ROM_OPEN, (int)n, rom)) { fprintf(stderr, "rom open failed\n"); return 1; }
  /* GFX first and RTLD_GLOBAL so the input plugin can find vis_vi_count */
  const char *plug[3] = {argv[4], argv[3], argv[2]}; m64p_plugin_type ty[3] = {M64PLUGIN_GFX, M64PLUGIN_INPUT, M64PLUGIN_RSP};
  for (int i = 0; i < 3; i++) {
    void *h = dlopen(plug[i], RTLD_NOW | RTLD_GLOBAL); if (!h) { fprintf(stderr, "%s: %s\n", plug[i], dlerror()); return 1; }
    m64p_error (*ps)(m64p_dynlib_handle, void *, void *) = dlsym(h, "PluginStartup");
    if (ps(core, NULL, dbgcb)) { fprintf(stderr, "PluginStartup %s failed\n", plug[i]); return 1; }
    if (Attach(ty[i], h)) { fprintf(stderr, "attach %s failed\n", plug[i]); return 1; } }
  { m64p_error (*Open)(const char *, m64p_handle *) = dlsym(core, "ConfigOpenSection");
    m64p_error (*Set)(m64p_handle, const char *, m64p_type, const void *) = dlsym(core, "ConfigSetParameter");
    m64p_handle sec; if (!Open || !Set || Open("Core", &sec)) { fprintf(stderr, "config open failed\n"); return 1; }
    int rnd = getenv("VIS_RANDOMIZE") ? atoi(getenv("VIS_RANDOMIZE")) : 0;
    if (Set(sec, "RandomizeInterrupt", M64TYPE_BOOL, &rnd)) { fprintf(stderr, "set RandomizeInterrupt failed\n"); return 1; }
    if (getenv("VIS_EMUMODE")) { int em = atoi(getenv("VIS_EMUMODE")); Set(sec, "R4300Emulator", M64TYPE_INT, &em); } }
  int off = 0; Do(M64CMD_CORE_STATE_SET, M64CORE_SPEED_LIMITER, &off);
  int mute = 1; Do(M64CMD_CORE_STATE_SET, M64CORE_AUDIO_MUTE, &mute);
  int r = Do(M64CMD_EXECUTE, 0, NULL);
  Do(M64CMD_ROM_CLOSE, 0, NULL);
  return r ? 1 : 0; }
#endif
"""


def build_harness() -> Dict[str, Path]:
    digest = hashlib.sha256(_C_SRC.encode()).hexdigest()[:12]
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "venturi_vi_scorer" / digest
    cache.mkdir(parents=True, exist_ok=True)
    out = {"gfx": cache / "gfx.so", "input": cache / "input.so", "frontend": cache / "frontend"}
    if all(p.exists() for p in out.values()):
        return out
    src = cache / "vi_harness.c"
    src.write_text(_C_SRC)
    tmp = f".{os.getpid()}"
    cmds = [
        (out["gfx"], ["gcc", "-O2", "-fPIC", "-shared", "-DBUILD_GFX", str(src), "-o"]),
        (out["input"], ["gcc", "-O2", "-fPIC", "-shared", "-DBUILD_INPUT", str(src), "-o"]),
        (out["frontend"], ["gcc", "-O2", str(src), "-ldl", "-o"]),
    ]
    for dst, cmd in cmds:
        subprocess.run(cmd + [str(dst) + tmp], check=True, capture_output=True, text=True)
        os.replace(str(dst) + tmp, dst)
    return out


def read_m64_frames(path: str) -> int:
    return (os.path.getsize(path) - 0x400) // 4


def mupen_trace(m64: str, rom: str, *, lead: int = 1, extra: int = 240,
                randomize_interrupt: Optional[bool] = None) -> Dict[str, Any]:
    """Replay `m64` on libmupen64plus with `lead` neutral boot polls; return per-poll (vi, gt, level) arrays.

    `randomize_interrupt=False` (default) pins mupen64plus-core's `Core/RandomizeInterrupt` off so the
    VI count is bit-exact repeatable; True reproduces the stock (time-seeded, jittered) PI/SI timing."""
    from array import array
    if randomize_interrupt is None:  # CLI `--randomize-interrupt` exports VIS_RANDOMIZE=1 (survives forkserver pools)
        randomize_interrupt = os.environ.get("VIS_RANDOMIZE", "0") == "1"
    h = build_harness()
    n = read_m64_frames(m64)
    with tempfile.TemporaryDirectory(prefix="vis_home_") as home:  # fresh blank EEPROM every run
        trace = os.path.join(home, "trace.bin")
        env = dict(os.environ)
        env.update({
            "HOME": home, "XDG_DATA_HOME": f"{home}/.local/share", "XDG_CONFIG_HOME": f"{home}/.config",
            "XDG_CACHE_HOME": f"{home}/.cache", "VIS_DATA": M64P_DATA, "VIS_CORE": LIBM64P,
            "VIS_M64": os.path.abspath(m64), "VIS_OUT": trace, "VIS_QUIT_AT": str(n + lead + extra),
            "VIS_LEAD": str(lead), "VIS_RANDOMIZE": "1" if randomize_interrupt else "0", "VIS_A_GT": hex(N64[rom]["gGlobalTimer"]), "VIS_A_LV": hex(N64[rom]["gCurrLevelNum"]),
        })
        t0 = time.time()
        p = subprocess.run([str(h["frontend"]), ROMS[rom], RSP_HLE, str(h["input"]), str(h["gfx"])],
                           env=env, capture_output=True, text=True)
        el = time.time() - t0
        raw = Path(trace).read_bytes() if os.path.exists(trace) else b""
    arr = array("i", raw[: len(raw) // 16 * 16])
    if len(arr) // 4 < n + lead:
        raise RuntimeError(f"mupen trace too short ({len(arr) // 4} polls < {n + lead}); rc={p.returncode} {p.stderr[-800:]}")
    return {"poll": list(arr[0::4]), "vi": list(arr[1::4]), "gt": list(arr[2::4]), "level": list(arr[3::4]),
            "lead": lead, "n_frames": n, "elapsed_s": round(el, 1), "randomize_interrupt": bool(randomize_interrupt)}


BACKENDS = ("mupen", "ares", "ares-gpu")
# Neutral boot polls before m64 frame 0 is consumed, per backend (Mupen64Plus polls +1f on boot, AGENTS.md rule 6).
DEFAULT_LEAD = {"mupen": 1, "ares": 0, "ares-gpu": 0}
VIS_ARES_DEFAULT = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "venturi_vis_ares" / "vis_ares"
LVP_ICD = "/usr/share/vulkan/icd.d/lvp_icd.json"
NVIDIA_ICD = "/etc/vulkan/icd.d/nvidia_icd.json"


def current_backend() -> str:
    b = os.environ.get("VIS_BACKEND", "mupen")
    if b not in BACKENDS:
        raise ValueError(f"VIS_BACKEND={b!r} not in {BACKENDS}")
    return b


def find_vis_ares() -> Path:
    """`VIS_ARES` env > ~/.cache/venturi_vis_ares/vis_ares (build: tools/ares_vi/build_vis_ares.sh)."""
    p = Path(os.environ.get("VIS_ARES", VIS_ARES_DEFAULT))
    if not p.is_file():
        raise FileNotFoundError(f"vis_ares not found at {p}; build it with tools/ares_vi/build_vis_ares.sh "
                                f"(or set VIS_ARES=/path/to/vis_ares)")
    return p


def vulkan_icd_env(backend: str) -> Dict[str, str]:
    """ares-gpu: NVIDIA Vulkan ICD when /dev/nvidia0 is visible (host), else lavapipe CPU Vulkan (bwrap sandbox).
    `ares` uses the same paraLLEl-RDP path on lavapipe: ares' non-Vulkan RDP renders nothing and SM64
    hangs in the Goddard intro (see REPORT_v91), so a Vulkan device is always required."""
    if os.environ.get("VK_ICD_FILENAMES"):
        return {}
    if backend == "ares-gpu" and os.path.exists("/dev/nvidia0") and os.path.exists(NVIDIA_ICD):
        return {"VK_ICD_FILENAMES": NVIDIA_ICD}
    return {"VK_ICD_FILENAMES": LVP_ICD} if os.path.exists(LVP_ICD) else {}


def ares_cmd(m64: str, rom: str, trace: str, *, lead: int, extra: int, stats: Optional[str] = None,
             binary: Optional[str] = None) -> List[str]:
    cmd = [str(binary or find_vis_ares()), "--rom", ROMS[rom], "--m64", os.path.abspath(m64), "--trace", trace,
           "--lead", str(lead), "--extra", str(extra), "--rdp", "vulkan",
           "--a-gt", hex(N64[rom]["gGlobalTimer"]), "--a-lv", hex(N64[rom]["gCurrLevelNum"]),
           "--region", "NTSC"]  # US + JP both NTSC console timing (ares only knows NTSC/PAL)
    if stats:
        cmd += ["--stats", stats]
    return cmd


def ares_trace(m64: str, rom: str, *, lead: int = 0, extra: int = 240, backend: str = "ares",
               with_stats: bool = False) -> Dict[str, Any]:
    """Replay `m64` on headless ares/n64 (`vis_ares`, paraLLEl-RDP) -> same per-poll dict as `mupen_trace`.

    ares models VR4300 + RSP cycle counts and RDRAM/RCP bus stalls; RDP *rendering* time is NOT modelled by
    ares (DP interrupt fires when SyncFull is parsed), so ares VIs = CPU + RSP lag (+ cache/bus stalls)."""
    from array import array
    n = read_m64_frames(m64)
    with tempfile.TemporaryDirectory(prefix="vis_ares_") as home:
        trace, stats = os.path.join(home, "trace.bin"), os.path.join(home, "stats.bin")
        env = dict(os.environ, HOME=home)
        env.update(vulkan_icd_env(backend))
        t0 = time.time()
        p = subprocess.run(ares_cmd(m64, rom, trace, lead=lead, extra=extra, stats=stats if with_stats else None),
                           env=env, capture_output=True, text=True)
        el = time.time() - t0
        raw = Path(trace).read_bytes() if os.path.exists(trace) else b""
        sraw = Path(stats).read_bytes() if with_stats and os.path.exists(stats) else b""
    arr = array("i", raw[: len(raw) // 16 * 16])
    if len(arr) // 4 < n + lead:
        raise RuntimeError(f"ares trace too short ({len(arr) // 4} polls < {n + lead}); rc={p.returncode} {p.stderr[-800:]}")
    out: Dict[str, Any] = {"poll": list(arr[0::4]), "vi": list(arr[1::4]), "gt": list(arr[2::4]),
                           "level": list(arr[3::4]), "lead": lead, "n_frames": n, "elapsed_s": round(el, 1),
                           "backend": backend, "randomize_interrupt": False,
                           "vk_icd": env.get("VK_ICD_FILENAMES", "")}
    if sraw:
        s = array("q", sraw[: len(sraw) // 40 * 40])
        out["stats"] = {k: list(s[i::5]) for i, k in enumerate(("rsp_cycles", "rdp_tri", "rdp_texrect", "rdp_fill", "rdp_cmds"))}
    return out


def trace_movie(m64: str, rom: str, *, lead: Optional[int] = None, extra: int = 240,
                backend: Optional[str] = None) -> Dict[str, Any]:
    """Backend dispatch (`--backend` / `VIS_BACKEND`): mupen (default, fast CPU-lag screen) | ares | ares-gpu."""
    backend = backend or current_backend()
    if lead is None:
        lead = DEFAULT_LEAD[backend]
    if backend == "mupen":
        return mupen_trace(m64, rom, lead=lead, extra=extra)
    return ares_trace(m64, rom, lead=lead, extra=extra, backend=backend)


def wasm_visits_and_risk(m64: str, rom: str, sample_every: int = 4) -> Dict[str, Any]:
    """WASM replay: segment_db-aligned visit boundaries + per-frame hardware lag-risk samples."""
    import segment_db as sdb
    import jp_core as jc
    from sm64_binds import SM64GameGenerator
    visits, pads = sdb.extract_visit_boundaries(rom, m64)
    A = jc.JP if rom == "jp" else jc.US
    g = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM).create_game()
    st = jc.FastState(g, A)
    import ctypes
    pool = A["gObjectPool"]
    OS = jc.OBJECT_SIZE
    n = len(pads)
    m = (n + sample_every - 1) // sample_every
    act = [0] * m; coll = [0] * m; bill = [0] * m; cf = [0] * m; gts = [0] * m
    u16 = struct.Struct("<h"); u32 = struct.Struct("<I")
    for f, p in enumerate(pads):
        g.step_game(p)
        if f % sample_every:
            continue
        i = f // sample_every
        blob = ctypes.string_at(st.base + pool, 240 * OS)
        na = nc = nb = 0
        for o in range(0, 240 * OS, OS):
            if blob[o + 116] or blob[o + 117]:
                na += 1
                if u32.unpack_from(blob, o + 0x218)[0]:
                    nc += 1
                if blob[o + 2] & 4:  # GRAPH_RENDER_BILLBOARD (particles, coins, sparkles, smoke)
                    nb += 1
        act[i] = na; coll[i] = nc; bill[i] = nb
        cf[i] = st.camera_selection_flags
        gts[i] = st.gt
        if f == 0 or f % 4096 == 0:
            st.refresh_base()
    return {"visits": visits, "n": n, "every": sample_every, "act": act, "coll": coll, "bill": bill, "cf": cf, "gt": gts}


# Upper-quartile thresholds measured on the US 120* WR (vi_bench, 100 visits): obj_mean p75=103.8,
# dyn_coll_mean p75=31.6, billboard_mean p75=29.4.
HOT_OBJ_MEAN, HOT_COLL_MEAN, HOT_BILL_MEAN = 100.0, 30.0, 29.0


def rdp_hotspot(risk: Dict[str, Any]) -> bool:
    """RDP fill-rate hotspot: heavy-fill course AND an upper-quartile object/particle load, or any
    course with BOTH heavy object and billboard (particle/transparent) load."""
    heavy_load = risk.get("obj_mean", 0) >= HOT_OBJ_MEAN or risk.get("dyn_coll_mean", 0) >= HOT_COLL_MEAN \
        or risk.get("billboard_mean", 0) >= HOT_BILL_MEAN
    both = risk.get("obj_mean", 0) >= HOT_OBJ_MEAN and risk.get("billboard_mean", 0) >= HOT_BILL_MEAN
    return bool((risk.get("rdp_heavy_level") and heavy_load) or both)


def _risk_for(r: Dict[str, Any], f0: int, f1: int) -> Dict[str, Any]:
    e = r["every"]
    a, b = f0 // e, max(f0 // e + 1, f1 // e)
    act, coll, bill, cf = r["act"][a:b], r["coll"][a:b], r["bill"][a:b], r["cf"][a:b]
    if len(act) == 0:
        return {}
    mean = lambda x: round(sum(x) / len(x), 1)
    return {
        "obj_mean": mean(act), "obj_max": max(act),
        "dyn_coll_mean": mean(coll), "dyn_coll_max": max(coll),
        "billboard_mean": mean(bill), "billboard_max": max(bill),
        "cf_in": int(cf[0]), "cf_out": int(cf[-1]), "cf4_frac": round(sum(1 for c in cf if c & 4) / len(cf), 3),
    }


# ---------------------------------------------------------------------------
# Per-frame lag-spike logger (`--lag-spikes`)
# ---------------------------------------------------------------------------

MIN_VI_DELTA = 3          # real N64 lag frame: vi_delta > 2  <=>  vi_delta >= 3
FAIR_VI_PER_FRAME = 2     # SM64 runs at 30 fps = 2 VI/frame

# Frames within FADE_WINDOW frames before/after a level change are excluded:
# level transitions + black fades at warp/level-entry/level-exit are not gameplay lag.
FADE_WINDOW = 30

# SM64 level ids that are not in-course/hub gameplay.
NON_GAMEPLAY_LEVELS = {1}   # LEVEL_FILE_SELECT; transitions handled separately


def per_frame_vi_deltas(m64: str, rom: str, *, lead: int = 1, trace: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Per-input-frame VI deltas + per-frame level / gGlobalTimer from a real `libmupen64plus` replay."""
    if trace is None:
        trace = trace_movie(m64, rom, lead=lead)
    n = int(trace["n_frames"])
    vi = [int(x) for x in trace["vi"]]
    gt = [int(x) for x in trace["gt"]]
    lv = [int(x) for x in trace["level"]]

    def vi_at(f: int) -> int:
        return vi[min(max(f + lead, 0), len(vi) - 1)]

    def gt_at(f: int) -> int:
        return gt[min(max(f + lead, 0), len(gt) - 1)]

    def lv_at(f: int) -> int:
        return lv[min(max(f + lead, 0), len(lv) - 1)] if lv else -1

    frames = []
    for f in range(n):
        vi_delta = vi_at(f + 1) - vi_at(f)
        gt_delta = gt_at(f + 1) - gt_at(f)
        frames.append({
            "f": f, "vi_delta": vi_delta, "extra_vis": max(0, vi_delta - FAIR_VI_PER_FRAME),
            "gt_delta": gt_delta, "level": lv_at(f),
        })
    return {"n_frames": n, "frames": frames, "trace": trace}


def _gameplay_mask(frames: List[Dict[str, Any]], fade_window: int = FADE_WINDOW) -> Tuple[List[bool], Dict[str, int]]:
    """Per-frame 'real gameplay' classification: exclude level transitions, black fades, paused frames,
    non-gameplay levels. Returns (mask, excluded_counts)."""
    n = len(frames)
    levels = [fr["level"] for fr in frames]
    mask = [True] * n
    excluded = {"level_transition_fade": 0, "paused_or_frozen": 0, "non_gameplay_level": 0}

    change_points: List[int] = []
    for f in range(1, n):
        if levels[f] != levels[f - 1]:
            change_points.append(f)
    if levels and levels[0] in NON_GAMEPLAY_LEVELS:
        pass
    # black-fade windows around every level change (warp fade-out + fade-in + level load)
    for c in change_points:
        lo = max(0, c - fade_window)
        hi = min(n, c + fade_window + 1)
        for f in range(lo, hi):
            if mask[f]:
                mask[f] = False
                excluded["level_transition_fade"] += 1
    for f, fr in enumerate(frames):
        if not mask[f]:
            continue
        if fr["gt_delta"] != 1:
            mask[f] = False
            excluded["paused_or_frozen"] += 1
            continue
        if fr["level"] in NON_GAMEPLAY_LEVELS:
            mask[f] = False
            excluded["non_gameplay_level"] += 1
    # leading black fade at movie start / trailing at movie end
    for f in range(0, min(fade_window, n)):
        if mask[f]:
            mask[f] = False
            excluded["level_transition_fade"] += 1
    for f in range(max(0, n - fade_window), n):
        if mask[f]:
            mask[f] = False
            excluded["level_transition_fade"] += 1
    return mask, excluded


def _course_name(level: int) -> str:
    try:
        from segment_db import LEVEL_NAMES
        return LEVEL_NAMES.get(level, f"L{level}")
    except Exception:
        return f"L{level}"


def lag_spikes(m64: str, rom: str, *, lead: int = 1, min_vi_delta: int = MIN_VI_DELTA,
               top: int = 10, fade_window: int = FADE_WINDOW,
               trace: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Log per-frame real N64 lag spikes (`vi_delta >= min_vi_delta`, i.e. `vi_delta > 2`) inside gameplay,
    excluding level transitions / black fades / paused frames; group contiguous lag windows
    `[start_f..end_f]` with total `extra_vis`.  Returns chronological + `top` ranked clusters."""
    pf = per_frame_vi_deltas(m64, rom, lead=lead, trace=trace)
    frames = pf["frames"]
    n = pf["n_frames"]
    gameplay, excluded = _gameplay_mask(frames, fade_window=fade_window)

    spike = [bool(gameplay[f]) and frames[f]["vi_delta"] >= min_vi_delta for f in range(n)]
    spike_excluded = [frames[f]["vi_delta"] >= min_vi_delta and not gameplay[f] for f in range(n)]

    clusters: List[Dict[str, Any]] = []
    f = 0
    while f < n:
        if not spike[f]:
            f += 1
            continue
        s = f
        while f + 1 < n and spike[f + 1]:
            f += 1
        e = f
        k = list(range(s, e + 1))
        extra_vis = sum(frames[j]["vi_delta"] - FAIR_VI_PER_FRAME for j in k)
        vi_sum = sum(frames[j]["vi_delta"] for j in k)
        max_vi_delta = max(frames[j]["vi_delta"] for j in k)
        lv = frames[s]["level"]
        clusters.append({
            "start_f": s, "end_f": e,                      # inclusive input-frame window [start_f..end_f]
            "n_frames": e - s + 1,
            "extra_vis": extra_vis,                        # total VIs beyond the fair 2 VI/frame
            "vi_delta_sum": vi_sum,
            "max_vi_delta": max_vi_delta,
            "mean_vi_delta": round(vi_sum / len(k), 3),
            "level": lv, "course": _course_name(lv),
            # suggested injection window: 10..40 frames BEFORE the cluster
            "inject_from_f": max(0, s - 40), "inject_to_f": max(0, s - 10),
        })
        f += 1

    ranked = sorted(clusters, key=lambda c: (-c["extra_vis"], -c["max_vi_delta"], c["start_f"]))
    for rank, c in enumerate(ranked, 1):
        c["rank_by_extra_vis"] = rank
    top_n = ranked[: max(0, top)]

    spike_frames = [frames[f] | {"f": f} for f in range(n) if spike[f]]
    total_extra = sum(frames[f]["vi_delta"] - FAIR_VI_PER_FRAME for f in range(n) if spike[f])
    trace_info = pf["trace"]
    return {
        "m64": os.path.abspath(m64), "rom": rom, "lead_polls": lead, "fresh_eeprom": True,
        "core": LIBM64P, "total_frames": n,
        "min_vi_delta": min_vi_delta, "min_vi_delta_note": "real N64 lag frame = vi_delta > 2  i.e.  vi_delta >= 3",
        "fade_window": fade_window, "mupen_elapsed_s": trace_info.get("elapsed_s"),
        "n_lag_frames_gameplay": sum(spike), "n_lag_frames_excluded": sum(spike_excluded),
        "n_clusters": len(clusters), "total_extra_vis_gameplay_clusters": total_extra,
        "excluded_counts": excluded,
        "clusters_chronological": clusters,
        "clusters": clusters,            # back-compat alias
        "top": top_n, "top_clusters": top_n,
        "spike_frames": spike_frames,
        "frames": frames,                # full per-frame vi_delta / level / gt_delta + gameplay flag
        "gameplay_mask": gameplay,
    }


def print_lag_spikes(r: Dict[str, Any], top: int = 10, show_frames: bool = False) -> None:
    print(f"{Path(r['m64']).name}: frames={r['total_frames']} gameplay lag clusters={r['n_clusters']} "
          f"lag frames(gameplay)={r['n_lag_frames_gameplay']} excluded(lag frames,transitions/fades/menu)={r['n_lag_frames_excluded']} "
          f"extra_vis={r['total_extra_vis_gameplay_clusters']}")
    print(f"(min_vi_delta={r['min_vi_delta']}  vi_delta>2 ; fade_window={r['fade_window']}f ; excluding level transitions / black fades / paused frames)")
    hdr = f"{'#':>2s} {'window [start..end]':>21s} {'n':>4s} {'extra_vis':>9s} {'max_vi':>6s} {'course':>8s} {'inject 10..40f before':>22s}"
    print(hdr)
    for c in r["top"][:top]:
        print(f"{c['rank_by_extra_vis']:2d} [{c['start_f']:>7d}..{c['end_f']:>7d}] {c['n_frames']:4d} "
              f"{c['extra_vis']:9d} {c['max_vi_delta']:6d} {c['course']:>8s} "
              f"[{c['inject_from_f']}..{c['inject_to_f']}]")
    if show_frames:
        for c in r["top"][:top]:
            print(f"  cluster {c['start_f']}..{c['end_f']} per-frame vi_delta: "
                  + ",".join(str(fr["vi_delta"]) for fr in r["spike_frames"] if c["start_f"] <= fr["f"] <= c["end_f"]))


def score_movie(m64: str, rom: str, *, lead: int = 1, sample_every: int = 4,
                trace: Optional[Dict[str, Any]] = None, wasm: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if trace is None or wasm is None:
        with ProcessPoolExecutor(2) as ex:
            ft = ex.submit(trace_movie, m64, rom, lead=lead) if trace is None else None
            fw = ex.submit(wasm_visits_and_risk, m64, rom, sample_every) if wasm is None else None
            trace = trace or ft.result()
            wasm = wasm or fw.result()
    vi = trace["vi"]
    n = trace["n_frames"]
    # m64 frame f is consumed at poll f+lead; VI stamp taken at that poll.
    def vi_at(f: int) -> int:
        return int(vi[min(f + lead, len(vi) - 1)])
    # Alignment check: N64 gGlobalTimer deltas must equal frame deltas once the game loop runs.
    gt = trace["gt"]
    gt_ok = int(gt[n + lead - 1] - gt[lead + 1000]) == (n - 1 - 1000) if n > 2000 else None
    out_visits = []
    for v in wasm["visits"]:
        f0, f1 = int(v["start_f"]), int(v["end_f"])
        dur_f = f1 - f0
        dvis = vi_at(f1) - vi_at(f0)
        ce = v.get("course_entry_f")
        rec = {
            "visit": v["visit_id"], "idx": v["idx"], "course": v["course"], "is_100c": v["is_100c"],
            "stars_in": v["stars_in"], "stars_out": v["stars_out"],
            "start_frame": f0, "end_frame": f1, "course_entry_f": ce,
            "dur_frames": dur_f, "dur_vis": dvis, "lag_vis": dvis - 2 * dur_f,
            "in_rng": v["entry_state"]["rng"], "in_gt": v["entry_state"]["gt"],
            "in_cf": v["entry_state"]["cf"], "out_cf": v["exit_state"]["cf"],
        }
        risk = _risk_for(wasm, f0, f1)
        risk["rdp_heavy_level"] = v["course"] in RDP_HEAVY_LEVELS
        risk["rdp_hotspot"] = rdp_hotspot(risk)
        rec["risk"] = risk
        out_visits.append(rec)
    tot_f = n
    tot_vis = vi_at(n) - vi_at(0)
    return {
        "rom": rom, "movie": os.path.abspath(m64), "lead_polls": lead, "fresh_eeprom": True,
        "core": LIBM64P, "rsp": "hle (RSP tasks instant)", "gfx": "null (RDP instant; fill-rate lag not modelled)",
        "randomize_interrupt": trace.get("randomize_interrupt", False),
        "deterministic": not trace.get("randomize_interrupt", False),
        "total_frames": tot_f, "total_vis": tot_vis, "total_lag_vis": tot_vis - 2 * tot_f,
        "boot_vis": vi_at(0), "gt_alignment_ok": gt_ok, "mupen_elapsed_s": trace["elapsed_s"],
        "visits": out_visits,
    }


def _parse_range(s: Optional[str]) -> Optional[range]:
    if not s:
        return None
    a, _, b = s.upper().replace("V", "").partition("..")
    return range(int(a), int(b or a) + 1)


def bench(m64s: Sequence[str], rom: str, out_dir: str, diff_visits: Optional[str] = None, labels: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    os.makedirs(out_dir, exist_ok=True)
    labels = list(labels or [Path(m).stem for m in m64s])
    with ProcessPoolExecutor(min(6, 2 * len(m64s))) as ex:
        tf = [ex.submit(mupen_trace, m, rom) for m in m64s]
        wf = [ex.submit(wasm_visits_and_risk, m, rom) for m in m64s]
        res = [score_movie(m, rom, trace=t.result(), wasm=w.result()) for m, t, w in zip(m64s, tf, wf)]
    for lab, r in zip(labels, res):
        Path(out_dir, f"vi_{lab}.json").write_text(json.dumps(r, indent=1))
    rr = _parse_range(diff_visits) or range(0, 200)
    lines = ["# Real-N64 VI benchmark (libmupen64plus, HLE RSP, null RDP, +1f boot, fresh EEPROM)", "",
             "| movie | frames | VIs | lag VIs | Δframes vs #1 | ΔVIs vs #1 | gt-align |", "|---|---:|---:|---:|---:|---:|---|"]
    b = res[0]
    for lab, r in zip(labels, res):
        lines.append(f"| {lab} | {r['total_frames']} | {r['total_vis']} | {r['total_lag_vis']} | "
                     f"{r['total_frames'] - b['total_frames']:+d} | {r['total_vis'] - b['total_vis']:+d} | {r['gt_alignment_ok']} |")
    lines += ["", f"## Per-visit (V{rr.start:03d}..V{rr.stop - 1:03d})", "",
              "| visit | course | " + " | ".join(f"{lab} f / VI / lag" for lab in labels) + " | ΔVI vs #1 |",
              "|---|---|" + "---:|" * (len(labels) + 1)]
    maps = [{v["visit"]: v for v in r["visits"]} for r in res]
    for i in rr:
        vid = f"V{i:03d}"
        if vid not in maps[0]:
            continue
        row = [vid, maps[0][vid]["course"]]
        for mp_ in maps:
            v = mp_.get(vid)
            row.append(f"{v['dur_frames']} / {v['dur_vis']} / {v['lag_vis']}" if v else "-")
        row.append(", ".join(f"{(mp_[vid]['dur_vis'] - maps[0][vid]['dur_vis']):+d}" if vid in mp_ else "-" for mp_ in maps[1:]))
        lines.append("| " + " | ".join(row) + " |")
    md = "\n".join(lines) + "\n"
    Path(out_dir, "vi_benchmark.md").write_text(md)
    summ = {"labels": labels, "totals": [{k: r[k] for k in ("total_frames", "total_vis", "total_lag_vis", "gt_alignment_ok")} for r in res]}
    Path(out_dir, "vi_benchmark.json").write_text(json.dumps(summ, indent=1))
    print(md)
    return summ


def self_test() -> int:
    """Fast smoke: compile harness, replay the first 600 frames of 7310M on mupen, check VI/poll sanity."""
    h = build_harness()
    assert all(p.exists() for p in h.values())
    src = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
    with tempfile.TemporaryDirectory() as td:
        short = os.path.join(td, "short.m64")
        raw = open(src, "rb").read()
        open(short, "wb").write(raw[:0x400 + 4 * 600])
        t = mupen_trace(short, "us", extra=10)
        t2 = mupen_trace(short, "us", extra=10)   # determinism: byte-identical VI trace on a 2nd run
    vi = t["vi"]
    d = [b - a for a, b in zip(vi[200:600], vi[201:600])]
    same = t["vi"] == t2["vi"] and t["gt"] == t2["gt"]
    ok = bool(vi[-1] > 2 * 500 and min(d) >= 1 and (same or t["randomize_interrupt"]))
    print(f"[vi_scorer self-test] polls={len(vi)} vis={int(vi[-1])} vi/poll(200..600) min={min(d)} max={max(d)} mean={sum(d)/len(d):.3f}"
          f" repeat_identical={same} randomize_interrupt={t['randomize_interrupt']} -> {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("--m64", required=True); s.add_argument("--rom", choices=("us", "jp"), required=True)
    s.add_argument("--out"); s.add_argument("--visits", help="print range, e.g. V089..V099")
    s.add_argument("--lead", type=int, default=None, help="neutral boot polls (default: mupen 1 = Mupen64Plus +1f, ares 0)")
    s.add_argument("--lag-spikes", action="store_true",
                   help="per-frame lag-spike logger: real N64 frames inside gameplay (excluding level transitions / "
                        "black fades / paused) with vi_delta >= 3 (vi_delta > 2), grouped into contiguous lag windows "
                        "[start_f..end_f] with total extra_vis; prints + saves Top-N clusters (default 10).")
    s.add_argument("--lag-spikes-top", type=int, default=10, help="number of clusters printed/saved in `top` (default 10)")
    s.add_argument("--fade-window", type=int, default=FADE_WINDOW, help="frames before/after level change excluded as black-fade (default 30)")
    s.add_argument("--lag-spikes-show-frames", action="store_true", help="also print per-frame vi_delta inside each top cluster")
    b = sub.add_parser("bench")
    b.add_argument("--rom", choices=("us", "jp"), required=True)
    b.add_argument("--m64", action="append", required=True); b.add_argument("--label", action="append")
    b.add_argument("--out-dir", required=True); b.add_argument("--diff-visits", default="V089..V099")
    sub.add_parser("self-test")
    for sp in (s, b):
        sp.add_argument("--backend", choices=BACKENDS, default=None,
                        help="mupen (default; libmupen64plus, CPU-lag screen) | ares (vis_ares, lavapipe Vulkan) | "
                             "ares-gpu (vis_ares, NVIDIA Vulkan on host). Env: VIS_BACKEND, VIS_ARES")
        sp.add_argument("--randomize-interrupt", action="store_true",
                        help="restore mupen64plus-core's stock time-seeded PI/SI interrupt jitter (NON-deterministic, "
                             "+-1..8 VIs per visit); default is deterministic RandomizeInterrupt=False")
    a = ap.parse_args(argv)
    if getattr(a, "backend", None):
        os.environ["VIS_BACKEND"] = a.backend  # survives forkserver/ProcessPool workers
        if getattr(a, "lead", None) is None:
            a.lead = DEFAULT_LEAD[a.backend]
    if getattr(a, "lead", 0) is None:
        a.lead = DEFAULT_LEAD[current_backend()]
    if getattr(a, "randomize_interrupt", False):
        os.environ["VIS_RANDOMIZE"] = "1"
    if a.cmd == "self-test":
        return self_test()
    if a.cmd == "bench":
        bench(a.m64, a.rom, a.out_dir, a.diff_visits, a.label)
        return 0
    if getattr(a, "lag_spikes", False):
        r = lag_spikes(a.m64, a.rom, lead=a.lead, top=a.lag_spikes_top, fade_window=a.fade_window)
        if a.out:
            Path(a.out).write_text(json.dumps(r, indent=1))
        print_lag_spikes(r, top=a.lag_spikes_top, show_frames=a.lag_spikes_show_frames)
        return 0
    r = score_movie(a.m64, a.rom, lead=a.lead)
    if a.out:
        Path(a.out).write_text(json.dumps(r, indent=1))
    rr = _parse_range(a.visits)
    print(f"{Path(a.m64).name}: frames={r['total_frames']} VIs={r['total_vis']} lag_vis={r['total_lag_vis']} gt_align={r['gt_alignment_ok']}")
    for v in r["visits"]:
        if rr is None or v["idx"] in rr:
            k = v["risk"]
            print(f"  {v['visit']} {v['course']:7s} f={v['dur_frames']:5d} vis={v['dur_vis']:6d} lag={v['lag_vis']:5d} "
                  f"obj={k.get('obj_mean')}/{k.get('obj_max')} coll={k.get('dyn_coll_max')} bb={k.get('billboard_max')} "
                  f"cf={k.get('cf_in')}->{k.get('cf_out')} {'RDP!' if k.get('rdp_hotspot') else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

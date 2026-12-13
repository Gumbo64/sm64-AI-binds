// ABC Trials trace frontend and plugins, adapted from the supplied abc_tracer.c.
// Read-only US RDRAM. One little-endian Rec per poll, before applying the pad.
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define M64P_PLUGIN_PROTOTYPES 1
#include <mupen64plus/m64p_frontend.h>
#include <mupen64plus/m64p_plugin.h>
#include <mupen64plus/m64p_types.h>

#if defined(BUILD_GFX)
static GFX_INFO g;
EXPORT volatile long vis_vi_count = 0;
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n,
                                        int *c) {
  if (t)
    *t = M64PLUGIN_GFX;
  if (v)
    *v = 0x020000;
  if (a)
    *a = 0x020200;
  if (n)
    *n = "abc-tracer gfx";
  if (c)
    *c = 0;
  return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *c,
                                     void (*d)(void *, int, const char *)) {
  return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT int CALL InitiateGFX(GFX_INFO info) {
  g = info;
  return 1;
}
EXPORT void CALL ProcessDList(void) {
  *g.MI_INTR_REG |= 0x20;
  g.CheckInterrupts();
}
EXPORT void CALL ProcessRDPList(void) {
  *g.MI_INTR_REG |= 0x20;
  g.CheckInterrupts();
}
EXPORT void CALL ChangeWindow(void) {}
EXPORT void CALL MoveScreen(int x, int y) {}
EXPORT void CALL ShowCFB(void) {}
EXPORT void CALL UpdateScreen(void) { vis_vi_count++; }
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
static unsigned char *movie;
static long nframes, poll, quit_at = -1, lead = 1;
static int (*core_do)(m64p_command, int, void *);
static unsigned char *(*dbg_ptr)(int);
static volatile long *vi_ptr;
static FILE *out;
static uint32_t rd32(unsigned char *r, unsigned a) {
  a &= 0x7FFFFF;
  return *(uint32_t *)(r + a);
}
static int16_t rd16(unsigned char *r, unsigned a) {
  a &= 0x7FFFFF;
  return (int16_t)(*(uint16_t *)(r + (a ^ 2)));
}
static float rdf32(unsigned char *r, unsigned a) {
  uint32_t u = rd32(r, a);
  float f;
  memcpy(&f, &u, 4);
  return f;
}

typedef struct {
  int32_t poll, vi;
  uint32_t gt, action, held_obj, held_bhv;
  int16_t level, area, stars, health, yaw;
  uint16_t rng;
  float x, y, z, vx, vy, vz, fv, hx, hy, hz;
} Rec;
_Static_assert(sizeof(Rec) == 76, "unexpected record layout");

EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n,
                                        int *c) {
  if (t)
    *t = M64PLUGIN_INPUT;
  if (v)
    *v = 0x020000;
  if (a)
    *a = 0x020100;
  if (n)
    *n = "abc-tracer input";
  if (c)
    *c = 0;
  return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle core, void *ctx,
                                     void (*dbg)(void *, int, const char *)) {
  core_do = (int (*)(m64p_command, int, void *))dlsym(core, "CoreDoCommand");
  dbg_ptr = (unsigned char *(*)(int))dlsym(core, "DebugMemGetPointer");
  vi_ptr = (volatile long *)dlsym(RTLD_DEFAULT, "vis_vi_count");
  FILE *fp = fopen(getenv("VIS_M64"), "rb");
  if (!fp)
    return M64ERR_INPUT_NOT_FOUND;
  fseek(fp, 0, SEEK_END);
  long n = ftell(fp);
  fseek(fp, 0x400, SEEK_SET);
  nframes = (n - 0x400) / 4;
  movie = malloc(nframes * 4 + 4);
  if (fread(movie, 4, nframes, fp) != (size_t)nframes)
    return M64ERR_INPUT_NOT_FOUND;
  fclose(fp);
  quit_at = atol(getenv("VIS_QUIT_AT"));
  lead = atol(getenv("VIS_LEAD"));
  out = fopen(getenv("VIS_OUT"), "wb");
  if (!out || !core_do || !dbg_ptr)
    return M64ERR_INPUT_NOT_FOUND;
  return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) {
  if (out)
    fflush(out);
  return M64ERR_SUCCESS;
}
EXPORT void CALL InitiateControllers(CONTROL_INFO ci) {
  for (int i = 0; i < 4; i++) {
    ci.Controls[i].Present = i == 0;
    ci.Controls[i].RawData = 0;
    ci.Controls[i].Plugin = PLUGIN_NONE;
  }
}
EXPORT void CALL GetKeys(int c, BUTTONS *k) {
  k->Value = 0;
  if (c != 0)
    return;
  if (poll == 0) {
    int off = 0;
    core_do(M64CMD_CORE_STATE_SET, M64CORE_SPEED_LIMITER, &off);
  }
  long f = poll - lead;
  if (f >= 0 && f < nframes)
    memcpy(&k->Value, movie + f * 4, 4);
  unsigned char *r = dbg_ptr ? dbg_ptr(1) : NULL;
  Rec rec;
  memset(&rec, 0, sizeof rec);
  rec.poll = (int32_t)poll;
  rec.vi = (int32_t)(vi_ptr ? *vi_ptr : -1);
  if (r) {
    rec.gt = rd32(r, 0x8032D5D4);
    rec.level = rd16(r, 0x8032DDF8);
    rec.area = rd16(r, 0x8033BACA);
    rec.rng = (uint16_t)rd16(r, 0x8038EEE0);
    rec.action = rd32(r, 0x8033B17C);
    rec.yaw = rd16(r, 0x8033B19E);
    rec.x = rdf32(r, 0x8033B1AC);
    rec.y = rdf32(r, 0x8033B1B0);
    rec.z = rdf32(r, 0x8033B1B4);
    rec.vx = rdf32(r, 0x8033B1B8);
    rec.vy = rdf32(r, 0x8033B1BC);
    rec.vz = rdf32(r, 0x8033B1C0);
    rec.fv = rdf32(r, 0x8033B1C4);
    rec.held_obj = rd32(r, 0x8033B1EC);
    if ((rec.held_obj & 0xFF800000u) == 0x80000000u) {
      rec.held_bhv = rd32(r, rec.held_obj + 0x20C);
    }
    rec.stars = rd16(r, 0x8033B21A);
    rec.health = rd16(r, 0x8033B21E);
    rec.hx = rdf32(r, 0x8033B3C8);
    rec.hy = rdf32(r, 0x8033B3CC);
    rec.hz = rdf32(r, 0x8033B3D0);
  }
  fwrite(&rec, sizeof rec, 1, out);
  poll++;
  if (poll > quit_at) {
    fflush(out);
    core_do(M64CMD_STOP, 0, NULL);
  }
}
EXPORT void CALL ControllerCommand(int c, unsigned char *cmd) {}
EXPORT void CALL ReadController(int c, unsigned char *cmd) {}
EXPORT void CALL SDL_KeyDown(int m, int k) {}
EXPORT void CALL SDL_KeyUp(int m, int k) {}
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}

#else
static void dbgcb(void *c, int l, const char *m) {
  if (l <= 1)
    fprintf(stderr, "[m64p] %s\n", m);
}
static void stcb(void *c, m64p_core_param p, int v) {}
int main(int argc, char **argv) {
  if (argc < 5)
    return 2;
  void *core = dlopen("/usr/lib/x86_64-linux-gnu/libmupen64plus.so.2", RTLD_NOW | RTLD_GLOBAL);
  if (!core) {
    fprintf(stderr, "core: %s\n", dlerror());
    return 1;
  }
  m64p_error (*Startup)(int, const char *, const char *, void *, ptr_DebugCallback, void *,
                        ptr_StateCallback) = dlsym(core, "CoreStartup");
  m64p_error (*Do)(m64p_command, int, void *) = dlsym(core, "CoreDoCommand");
  m64p_error (*Attach)(m64p_plugin_type, m64p_dynlib_handle) = dlsym(core, "CoreAttachPlugin");
  if (Startup(0x020001, getenv("HOME"), "/usr/share/games/mupen64plus", NULL, dbgcb, NULL, stcb))
    return 1;
  FILE *f = fopen(argv[1], "rb");
  if (!f)
    return 1;
  fseek(f, 0, SEEK_END);
  long n = ftell(f);
  fseek(f, 0, SEEK_SET);
  void *rom = malloc(n);
  if (fread(rom, 1, n, f) != (size_t)n)
    return 1;
  fclose(f);
  if (Do(M64CMD_ROM_OPEN, (int)n, rom)) {
    fprintf(stderr, "rom open failed\n");
    return 1;
  }
  const char *plug[3] = {argv[4], argv[3], argv[2]};
  m64p_plugin_type ty[3] = {M64PLUGIN_GFX, M64PLUGIN_INPUT, M64PLUGIN_RSP};
  for (int i = 0; i < 3; i++) {
    void *h = dlopen(plug[i], RTLD_NOW | RTLD_GLOBAL);
    if (!h) {
      fprintf(stderr, "%s: %s\n", plug[i], dlerror());
      return 1;
    }
    m64p_error (*ps)(m64p_dynlib_handle, void *, void *) = dlsym(h, "PluginStartup");
    if (ps(core, NULL, dbgcb)) {
      fprintf(stderr, "PluginStartup %s failed\n", plug[i]);
      return 1;
    }
    if (Attach(ty[i], h)) {
      fprintf(stderr, "attach %s failed\n", plug[i]);
      return 1;
    }
  }
  {
    m64p_error (*Open)(const char *, m64p_handle *) = dlsym(core, "ConfigOpenSection");
    m64p_error (*Set)(m64p_handle, const char *, m64p_type, const void *) =
        dlsym(core, "ConfigSetParameter");
    m64p_handle sec;
    if (!Open || !Set || Open("Core", &sec))
      return 1;
    else {
      int rnd = 0, noextra = 0;
      if (Set(sec, "RandomizeInterrupt", M64TYPE_BOOL, &rnd))
        return 1;
      if (Set(sec, "DisableExtraMem", M64TYPE_BOOL, &noextra))
        return 1;
    }
  }
  int off = 0;
  Do(M64CMD_CORE_STATE_SET, M64CORE_SPEED_LIMITER, &off);
  int mute = 1;
  Do(M64CMD_CORE_STATE_SET, M64CORE_AUDIO_MUTE, &mute);
  int r = Do(M64CMD_EXECUTE, 0, NULL);
  Do(M64CMD_ROM_CLOSE, 0, NULL);
  return r ? 1 : 0;
}
#endif

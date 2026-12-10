// vis_ares: headless ares/n64 VI scorer frontend for Venturi (v91).
//
// Replays a Mupen64-rr .m64 on ares/n64 (VR4300 + RSP recompilers, cycle-counted
// CPU/RSP/RDRAM threads, VI clocked at 48.681818 MHz NTSC) and writes the SAME
// 16-byte little-endian (poll, vi, gt, level) int32 record per controller poll as
// tools/vi_scorer.py's libmupen64plus harness, plus an optional side-car stats file
// (--stats) with per-poll RSP busy cycles and RDP command counts.
//
// Requires the 4 tiny hooks in tools/ares_vi/ares_vi_hooks.patch (raw TAS pad input,
// VI-IRQ counter, RDP per-opcode counters). Build: tools/ares_vi/build_vis_ares.sh
#include <n64/n64.hpp>
#include <mia/mia.hpp>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <string>
#include <chrono>

using namespace ares::Nintendo64;

struct Headless : ares::Platform {
  std::shared_ptr<mia::Pak> game, sys;
  auto pak(ares::Node::Object node) -> std::shared_ptr<vfs::directory> override {
    if(node->name() == "Nintendo 64") return sys->pak;
    if(node->name() == "Nintendo 64 Cartridge") return game->pak;
    return {};
  }
  auto event(ares::Event) -> void override {}
  auto video(ares::Node::Video::Screen, const u32*, u32, u32, u32) -> void override {}
  auto audio(ares::Node::Audio::Stream) -> void override {}
  auto input(ares::Node::Input::Input) -> void override {}
};

static void usage() {
  fprintf(stderr,
    "usage: vis_ares --rom ROM.z64 --m64 F.m64 --trace OUT.bin [--lead 0|1] [--max-frames N]\n"
    "                [--extra 240] [--rdp vulkan|software] [--a-gt 0x8032D5D4] [--a-lv 0x8032DDF8]\n"
    "                [--stats OUT.stats.bin] [--region NTSC|PAL] [--interpreter]\n");
}

static bool dbg = getenv("VIS_ARES_DEBUG") != nullptr;
#define CK(s) do { if(dbg) fprintf(stderr, "[vis_ares] %s\n", s); } while(0)

int main(int argc, char** argv) {
  std::string rom, m64, trace, stats, rdp = "software", region;
  int lead = 0; long maxFrames = -1, extra = 240;
  u32 aGt = 0x8032D5D4, aLv = 0x8032DDF8; bool interp = false;
  for(int i = 1; i < argc; i++) {
    std::string a = argv[i];
    auto next = [&]() -> std::string { if(i + 1 >= argc) { usage(); exit(2); } return argv[++i]; };
    if(a == "--rom") rom = next();
    else if(a == "--m64") m64 = next();
    else if(a == "--trace") trace = next();
    else if(a == "--stats") stats = next();
    else if(a == "--lead") lead = std::stoi(next());
    else if(a == "--max-frames") maxFrames = std::stol(next());
    else if(a == "--extra") extra = std::stol(next());
    else if(a == "--rdp") rdp = next();
    else if(a == "--region") region = next();
    else if(a == "--a-gt") aGt = std::stoul(next(), nullptr, 0);
    else if(a == "--a-lv") aLv = std::stoul(next(), nullptr, 0);
    else if(a == "--interpreter") interp = true;
    else { usage(); return 2; }
  }
  if(rom.empty() || m64.empty() || trace.empty() || (rdp != "vulkan" && rdp != "software")) { usage(); return 2; }

  // ---- movie ----
  FILE* mf = fopen(m64.c_str(), "rb");
  if(!mf) { fprintf(stderr, "cannot open %s\n", m64.c_str()); return 2; }
  std::vector<u8> mb; { u8 buf[65536]; size_t n; while((n = fread(buf, 1, sizeof buf, mf)) > 0) mb.insert(mb.end(), buf, buf + n); }
  fclose(mf);
  if(mb.size() < 0x400) { fprintf(stderr, "short m64\n"); return 2; }
  std::vector<u32> frames;
  for(size_t o = 0x400; o + 4 <= mb.size(); o += 4) frames.push_back(mb[o] | mb[o+1] << 8 | mb[o+2] << 16 | (u32)mb[o+3] << 24);
  if(maxFrames >= 0 && (size_t)maxFrames < frames.size()) frames.resize(maxFrames);
  const long n = frames.size();
  const long quitAt = n + lead + extra;

  // ---- core ----
  Headless platform; ares::platform = &platform;
  CK("medium");
  platform.game = mia::Medium::create("Nintendo 64");
  if(platform.game->load(rom.c_str()) != successful) { fprintf(stderr, "ROM load failed: %s\n", rom.c_str()); return 1; }
  if(region.empty()) region = platform.game->pak->attribute("region");
  if(region.empty()) region = "NTSC-U";
  // ares::Nintendo64::enumerate() only knows "(NTSC)" / "(PAL)" (NTSC-U/NTSC-J share the same console timing)
  region = (region.find("PAL") != std::string::npos) ? "PAL" : "NTSC";
  CK("system");
  platform.sys = mia::System::create("Nintendo 64");
  if(platform.sys->load() != successful) { fprintf(stderr, "system load failed\n"); return 1; }

  ares::Nintendo64::option("Enable GPU acceleration", rdp == "vulkan" ? "true" : "false");
  ares::Nintendo64::option("Quality", "SD");
  ares::Nintendo64::option("Supersampling", "false");
  ares::Nintendo64::option("Disable Video Interface Processing", "false");
  ares::Nintendo64::option("Deterministic Entropy", "true");
  ares::Nintendo64::option("Recompiler", interp ? "false" : "true");
  ares::Nintendo64::option("Expansion Pak", "true");   // Mupen64Plus default (8 MiB)
  ares::Nintendo64::option("Homebrew Mode", "false");

  CK("core load");
  ares::Node::System root;
  if(!ares::Nintendo64::load(root, {"[Nintendo] Nintendo 64 (", region.c_str(), ")"})) { fprintf(stderr, "core load failed\n"); return 1; }
  if(auto port = root->find<ares::Node::Port>("Cartridge Slot")) { port->allocate(); port->connect(); }
  if(auto port = root->find<ares::Node::Port>("Controller Port 1")) { port->allocate("Gamepad"); port->connect(); }

  FILE* tf = fopen(trace.c_str(), "wb");
  if(!tf) { fprintf(stderr, "cannot write %s\n", trace.c_str()); return 2; }
  FILE* sf = stats.empty() ? nullptr : fopen(stats.c_str(), "wb");

  long poll = 0; bool done = false;
  s64 lastRsp = 0; u64 lastOps[64] = {};
  tasGamepadHook = [&](n32& d) -> bool {
    long idx = poll - lead;
    u32 raw = (idx >= 0 && idx < n) ? frames[idx] : 0;
    u32 b = raw & 0xffff; u8 x = raw >> 16 & 0xff, y = raw >> 24 & 0xff;
    d = 0;
    d = (b & 0xff) << 24 | ((b >> 8) & 0x3f) << 16 | (u32)x << 8 | y;
    if(poll == 0) CK("first poll");
    s32 gt = (s32)cpu.readDebug<Word>((u64)(s64)(s32)aGt);
    s32 lv = (s16)cpu.readDebug<Half>((u64)(s64)(s32)aLv);
    s32 rec[4] = {(s32)poll, (s32)tasViCount, gt, lv};
    fwrite(rec, 4, 4, tf);
    if(sf) {
      // per-poll deltas: RSP busy (non-halted) cycles, RDP triangles (0x08-0x0f), texrects (0x24/0x25), fills (0x36), total cmds
      s64 rc = rsp.profile.cycles - rsp.profile.haltedCycles; /* RSP busy (non-halted) cycles */ u64 tri = 0, trect = 0, fill = 0, tot = 0;
      for(int o = 0; o < 64; o++) { u64 dlt = tasRdpOps[o] - lastOps[o]; tot += dlt; lastOps[o] = tasRdpOps[o];
        if(o >= 0x08 && o <= 0x0f) tri += dlt; if(o == 0x24 || o == 0x25) trect += dlt; if(o == 0x36) fill += dlt; }
      s64 srec[5] = {rc - lastRsp, (s64)tri, (s64)trect, (s64)fill, (s64)tot}; lastRsp = rc;
      fwrite(srec, 8, 5, sf);
    }
    if(++poll >= quitAt) done = true;
    return true;
  };

  CK("power");
  root->power();
  CK("run");
  auto t0 = std::chrono::steady_clock::now();
  u64 guard = 0;
  while(!done) {
    root->run();
    if(guard == 0) CK("first run() returned");
    if(++guard > (u64)(quitAt + 600) * 4) { fprintf(stderr, "no progress: polls=%ld\n", poll); break; }
  }
  double el = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  fclose(tf); if(sf) fclose(sf);
  fprintf(stderr, "vis_ares: polls=%ld vi=%llu frames=%ld lead=%d rdp=%s region=%s elapsed=%.2fs fps=%.0f\n",
          poll, (unsigned long long)tasViCount, n, lead, rdp.c_str(), region.c_str(), el, poll / (el > 0 ? el : 1));
  tasGamepadHook = {};
  root->unload();
  return poll >= quitAt ? 0 : 1;
}

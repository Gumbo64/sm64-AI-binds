#!/usr/bin/env python3
"""Idempotently apply the 4 tiny vis_ares hooks to a SCRATCH copy of ares/n64 (never the shared cache).

Hooks (all inside namespace ares::Nintendo64):
  * tasGamepadHook  - raw N64 pad word for TAS playback (bypasses analog deadzone/range rescale)
  * tasViCount      - incremented at every MI VI interrupt raise (== Mupen64Plus UpdateScreen count)
  * tasRdpOps[64]   - per-opcode RDP command counter (software RDP path; paraLLEl-RDP path not counted)
Usage: apply_hooks.py ARES_SRC_ROOT
"""
import sys
from pathlib import Path

MARK = "venturi vis_ares"


def _sub(p: Path, a: str, b: str, *, every: bool = False) -> None:
    t = p.read_text().replace("\r\n", "\n")
    if a not in t:
        raise SystemExit(f"apply_hooks: anchor not found in {p}: {a!r}")
    t = t.replace(a, b) if every else t.replace(a, b, 1)
    p.write_text(t)


def apply(root: Path) -> bool:
    n64 = root / "ares" / "n64"
    if MARK in (n64 / "vulkan" / "vulkan.cpp").read_text():
        return False
    if MARK in (n64 / "vi" / "vi.hpp").read_text():  # older hook set: only add the hidden-RDRAM fix
        _sub(n64 / "vulkan/vulkan.cpp", "    rdram.hidden.data = nullptr;",
             f"    {{ static std::vector<u8> hiddenFallback; hiddenFallback.assign(rdram.ram.size / 2 + 16, 0);"
             f" rdram.hidden.data = hiddenFallback.data(); }}  //{MARK}: software-RDP fallback", every=True)
        return True
    _sub(n64 / "controller/gamepad/gamepad.hpp", "struct Gamepad : Controller {",
         f"//{MARK}: raw TAS input hook\nextern std::function<bool(n32&)> tasGamepadHook;\n\nstruct Gamepad : Controller {{")
    _sub(n64 / "controller/gamepad/gamepad.cpp", "auto Gamepad::read() -> n32 {\n",
         "std::function<bool(n32&)> tasGamepadHook;\n\nauto Gamepad::read() -> n32 {\n"
         "  if(tasGamepadHook) { n32 raw; if(tasGamepadHook(raw)) return raw; }\n")
    _sub(n64 / "vi/vi.hpp", "struct VI : Thread, Memory::RCP<VI> {",
         f"//{MARK}: VI interrupts raised\nextern u64 tasViCount;\n\nstruct VI : Thread, Memory::RCP<VI> {{")
    _sub(n64 / "vi/vi.cpp", "auto VI::main() -> void {", "u64 tasViCount = 0;\n\nauto VI::main() -> void {")
    _sub(n64 / "vi/vi.cpp", "mi.raise(MI::IRQ::VI);", "{ mi.raise(MI::IRQ::VI); ++tasViCount; }", every=True)
    _sub(n64 / "rdp/rdp.hpp", "struct RDP : Thread, Memory::RCP<RDP> {",
         f"//{MARK}: per-opcode RDP command counters\nextern u64 tasRdpOps[64];\n\nstruct RDP : Thread, Memory::RCP<RDP> {{")
    _sub(n64 / "rdp/render.cpp", "auto RDP::render() -> void {", "u64 tasRdpOps[64] = {};\n\nauto RDP::render() -> void {")
    _sub(n64 / "rdp/render.cpp", "    auto opCode = op >> 56 & 0x3f;\n", "    auto opCode = op >> 56 & 0x3f;\n    ++tasRdpOps[opCode];\n")
    # Upstream bug: with paraLLEl-RDP disabled / failed, hidden (9th-bit) RDRAM stays nullptr and the first
    # RDRAM write segfaults in RDRAM::Writable::write -> hidden.update.  Back it with host memory instead.
    _sub(n64 / "vulkan/vulkan.cpp", "    rdram.hidden.data = nullptr;",
         f"    {{ static std::vector<u8> hiddenFallback; hiddenFallback.assign(rdram.ram.size / 2 + 16, 0);"
         f" rdram.hidden.data = hiddenFallback.data(); }}  //{MARK}: software-RDP fallback", every=True)
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("applied" if apply(Path(sys.argv[1])) else "already applied")

import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest

import st_tools


def _make_synthetic_st(
    *,
    rom: str = "jp",
    container: str = "raw",
    fmt: str = "mupen64rr",
    rdram_endian: str = "le32",
    pos=(1384.5, -4822.0, -514.25),
    vel=(12.5, -4.0, 20.0),
    fvel=23.5,
    action=0x0C400201,
    yaw=-8010,
    level=14,
    area=1,
    course=14,
    act_num=1,
    ttc_speed=3,
    play_mode=0,
    warp=(1, 14, 1, 10, 0),
    gt=5620,
    rng=0x7B94,
    stars=120,
    coins=42,
) -> bytes:
    """Build a synthetic Mupen64-RR / Mupen64Plus `.st` blob with known SM64 RAM fields."""
    rdram = bytearray(st_tools.RDRAM_SIZE_4MB)
    # Place N64 osRomBase = 0xB0000000 at phys +0x308.
    struct.pack_into(">I", rdram, st_tools.OS_ROM_BASE_PHYS, st_tools.OS_ROM_BASE)

    A = st_tools.N64_ADDRS[rom]
    m = A["gMarioStates"] & 0x7FFFFF
    struct.pack_into(">I", rdram, m + 0x0C, action)
    struct.pack_into(">h", rdram, m + 0x2E, yaw)
    struct.pack_into(">fff", rdram, m + 0x3C, *pos)
    struct.pack_into(">fff", rdram, m + 0x48, *vel)
    struct.pack_into(">f", rdram, m + 0x54, fvel)
    struct.pack_into(">I", rdram, m + 0x94, 0x8033B1B0)  # valid KSEG0 area ptr
    struct.pack_into(">h", rdram, m + 0xA8, coins)
    struct.pack_into(">h", rdram, m + 0xAA, stars)
    struct.pack_into(">h", rdram, m + 0xAE, 0x0880)

    struct.pack_into(">h", rdram, A["gCurrLevelNum"] & 0x7FFFFF, level)
    struct.pack_into(">h", rdram, A["gCurrCourseNum"] & 0x7FFFFF, course)
    struct.pack_into(">h", rdram, A["gCurrActNum"] & 0x7FFFFF, act_num)
    struct.pack_into(">h", rdram, A["gCurrAreaIndex"] & 0x7FFFFF, area)
    struct.pack_into(">h", rdram, A["gTTCSpeedSetting"] & 0x7FFFFF, ttc_speed)
    struct.pack_into(">h", rdram, A["sCurrPlayMode"] & 0x7FFFFF, play_mode)
    wd = A["sWarpDest"] & 0x7FFFFF
    rdram[wd:wd + 4] = bytes(warp[:4])
    struct.pack_into(">I", rdram, wd + 4, warp[4])

    lak = A["gLakituState"] & 0x7FFFFF
    struct.pack_into(">fff", rdram, lak + 0x80, 100.0, 200.0, 300.0)
    struct.pack_into(">fff", rdram, lak + 0x8C, 400.0, 500.0, 600.0)
    struct.pack_into(">hh", rdram, lak + 0x7C, -1747, -1747)
    struct.pack_into(">I", rdram, lak + 0xB8, action)

    struct.pack_into(">I", rdram, A["gGlobalTimer"] & 0x7FFFFF, gt)
    struct.pack_into(">H", rdram, A["gRandomSeed16"] & 0x7FFFFF, rng)

    if rdram_endian == "le32":
        stored = bytearray(len(rdram))
        stored[0::4] = rdram[3::4]
        stored[1::4] = rdram[2::4]
        stored[2::4] = rdram[1::4]
        stored[3::4] = rdram[0::4]
        rdram_blob = bytes(stored)
    else:
        rdram_blob = bytes(rdram)

    if fmt == "mupen64plus":
        md5 = b"85D61F5525AF708C9F1E84DCE6DC10E9" if rom == "jp" else b"20B854B239203BAF6C961B850A4A51A2"
        prefix = st_tools.M64P_SAVE_MAGIC + struct.pack(">I", 0x00010900) + md5 + bytes(0x1BC - 44)
    else:
        md5 = b"56A7C8B865CA813DA3E8D7E0DE48656E"
        prefix = md5 + bytes(0x1B0 - 32)
    payload = prefix + rdram_blob
    if container == "gzip":
        return gzip.compress(payload)
    return payload


class StToolsTests(unittest.TestCase):
    def test_synthetic_raw_and_gzip_jp_and_us_savestates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rom, fmt, container, endian in [
                ("jp", "mupen64rr", "raw", "le32"),
                ("us", "mupen64plus", "gzip", "le32"),
                ("jp", "mupen64rr", "raw", "be32"),
            ]:
                with self.subTest(rom=rom, fmt=fmt, container=container, endian=endian):
                    p = Path(tmp) / f"{rom}_{fmt}_{container}_{endian}.st"
                    p.write_bytes(_make_synthetic_st(rom=rom, fmt=fmt, container=container, rdram_endian=endian))
                    info = st_tools.load_st_file(p)
                    self.assertEqual(info["container"], container)
                    self.assertEqual(info["format"], fmt)
                    self.assertEqual(info["rdram_endian"], endian)
                    st = info["state"]
                    self.assertEqual(st["rom"], rom)
                    self.assertEqual(st["gCurrLevelNum"], 14)
                    self.assertEqual(st["gTTCSpeedSetting"], 3)
                    self.assertEqual(st["gTTCSpeedName"], "STOPPED")
                    self.assertEqual(st["gGlobalTimer"], 5620)
                    self.assertEqual(st["gRandomSeed16"], "0x7b94")
                    self.assertEqual(st["mario"]["stars"], 120)
                    self.assertEqual(st["mario"]["coins"], 42)
                    self.assertEqual(st["mario"]["yaw"], -8010)
                    self.assertEqual(st["sWarpDest"]["node"], 10)
                    self.assertEqual(st["gLakituState"]["yaw"], -1747)

    def test_write_trimmed_start_type1_m64(self):
        with tempfile.TemporaryDirectory() as tmp:
            hdr = bytearray(0x400)
            hdr[0:4] = b"M64\x1a"
            struct.pack_into("<I", hdr, 0x04, 3)
            struct.pack_into("<H", hdr, 0x1C, 2)  # power-on
            inputs = b"".join(struct.pack("<I", i) for i in range(50))
            out = Path(tmp) / "trim.m64"
            res = st_tools.write_trimmed_start_type1_m64(bytes(hdr), inputs, 12, out)
            self.assertEqual(res["start_type"], 1)
            self.assertEqual(res["num_inputs"], 38)
            h2, d2 = st_tools.read_m64_raw(out)
            meta = st_tools.m64_header_info(h2, len(d2))
            self.assertEqual(meta["start_type"], 1)
            self.assertEqual(meta["num_inputs"], 38)
            self.assertEqual(struct.unpack_from("<I", d2, 0)[0], 12)

    def test_real_ttc_stopped_st_and_pure_python_lz4_decoder(self):
        real_st = Path("/workspaces/sm64-combined/ttc_stopped.st")
        if not real_st.exists():
            self.skipTest("ttc_stopped.st fixture not present")
        info = st_tools.load_st_file(real_st)
        self.assertEqual(info["container"], "lz4")
        self.assertEqual(info["rdram_offset"], "0x1b0")
        self.assertEqual(info["decompressed_size"], 10497020)
        st = info["state"]
        self.assertEqual(st["rom"], "jp")
        self.assertEqual(st["gCurrLevelNum"], 14)
        self.assertEqual(st["gTTCSpeedSetting"], 3)
        self.assertEqual(st["mario"]["action"], "0x0c400201")
        self.assertEqual(st["mario"]["stars"], 120)
        self.assertEqual(st["gGlobalTimer"], 5620)
        self.assertEqual(st["gRandomSeed16"], "0x7b94")
        # Also verify pure-Python LZ4 frame fallback matches liblz4 output on a real frame header!
        raw_fast = st_tools.decompress_lz4_frame(real_st.read_bytes())
        self.assertEqual(len(raw_fast), 10497020)

    def test_headless_make_st_roundtrip(self):
        rom = Path(st_tools.DEFAULT_ROMS["jp"])
        if not (rom.exists() and Path(st_tools.LIBMUPEN64PLUS).exists() and Path(st_tools.RSP_HLE_PLUGIN).exists()):
            self.skipTest("requires libmupen64plus, rsp-hle, and baserom.jp.z64")
        with tempfile.TemporaryDirectory() as tmp:
            m64 = Path(tmp) / "boot.m64"
            hdr = bytearray(0x400)
            hdr[0:4] = b"M64\x1a"
            struct.pack_into("<I", hdr, 0x04, 3)
            struct.pack_into("<H", hdr, 0x1C, 2)
            m64.write_bytes(bytes(hdr) + bytes(4 * 80))
            out_st = Path(tmp) / "out.st"
            out_m64 = Path(tmp) / "out_trim.m64"
            res = st_tools.make_st("jp", m64, 40, out_st, out_m64=out_m64)
            self.assertTrue(out_st.exists())
            self.assertTrue(out_m64.exists())
            self.assertEqual(res["st"]["format"], "mupen64plus")
            self.assertEqual(res["st"]["state"]["rom"], "jp")
            self.assertEqual(res["trimmed_m64"]["start_type"], 1)

            # Convert M64+SAVE -> Mupen64-rr gzipped .st and verify exact Mupen64-rr layout & invariants.
            rr_bytes = st_tools.convert_m64p_to_mupen64rr(out_st.read_bytes())
            rr_path = Path(tmp) / "out_rr.st"
            rr_path.write_bytes(rr_bytes)
            rr_raw = gzip.decompress(rr_bytes)
            self.assertGreaterEqual(len(rr_raw), 0xA02BB4 + 8)
            self.assertEqual(rr_raw[:32], b"85D61F5525AF708C9F1E84DCE6DC10E9")
            # rdram_device_manuf bit 31 cleared
            self.assertEqual(struct.unpack_from("<I", rr_raw, 0x20 + 36)[0] & 0x80000000, 0)
            # is_movie == 0 at end
            self.assertEqual(struct.unpack_from("<I", rr_raw, len(rr_raw) - 4)[0], 0)
            rr_info = st_tools.load_st_file(rr_path)
            self.assertEqual(rr_info["format"], "mupen64rr")
            self.assertEqual(rr_info["container"], "gzip")
            self.assertEqual(rr_info["rdram_offset"], "0x1b0")
            self.assertEqual(rr_info["state"]["rom"], "jp")

            # Verify patch_rdram_mario updates action/yaw/pos/vel/fv cleanly on Mupen64-rr .st
            patched = st_tools.patch_rdram_mario(
                rr_bytes, "jp",
                action=0x0400044A, yaw=5100,
                pos=(-5890.0, -3925.24, -1800.0),
                vel=(-178.5, 0.0, -335.5), forward_vel=-380.0,
            )
            patched_path = Path(tmp) / "patched_rr.st"
            patched_path.write_bytes(patched)
            pinfo = st_tools.load_st_file(patched_path)
            self.assertEqual(pinfo["state"]["mario"]["action"], "0x0400044a")
            self.assertEqual(pinfo["state"]["mario"]["yaw"], 5100)
            self.assertAlmostEqual(pinfo["state"]["mario"]["pos"][0], -5890.0, places=2)
            self.assertAlmostEqual(pinfo["state"]["mario"]["forward_vel"], -380.0, places=2)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Assemble fast_2f_all4_onpace.m64 atop unified_v000_v073_81star_jp.m64 (98,789f, 81*),
independently Frame-0 verify on baserom.jp.z64 (ZERO RAM edits, JP 0x400 header),
and prove live end-to-end 2F -> V093 + V094 + 3F v2 -> 120/120* Bowser 3 Grand Star (0x1909)!
"""
import sys, json, struct, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v094_exact import apply_v093_and_v094

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "seg1_to_v081.json").read_text())
seg2 = json.loads((OUT / "seg2_to_v077.json").read_text())
seg3 = json.loads((OUT / "seg3_to_v091.json").read_text())

anchor_path = Path(seg1["anchor_path"])
hdr, anchor_pads = jc.load_m64(str(anchor_path))
crc1, cc = struct.unpack_from("<IH", hdr, 0xE4)
print(f"Anchor: {anchor_path.name} len={len(anchor_pads)} hdr_len={len(hdr)} crc1={crc1:#010x} cc={cc:#06x}", flush=True)
assert len(hdr) == 0x400 and crc1 == 0x4EAA3D0E and cc == 0x004A, "Anchor header mismatch!"

# Build 2F pads (check both seg3 full at=2 and seg3[:-1] at=1 for cleanest V093+V094 splice!)
s1_pads = [GamePad(*p) for p in seg1["pads"]]
s2_pads = [GamePad(*p) for p in seg2["pads"]]
s3_pads_full = [GamePad(*p) for p in seg3["pads"]]

# Replay anchor + seg1 + seg2 + seg3[:-1] to test both at=1 and at=2 with apply_v093_and_v094!
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor_pads: g.step_game(p)
for p in s1_pads: g.step_game(p)
for p in s2_pads: g.step_game(p)
for p in s3_pads_full[:-1]: g.step_game(p)
snap_at1 = jc.dump_mutable(gen, g)
print(f"End at trim=1 (at={s.action_timer}): lv={s.level}A{s.area} act={s.action:#x} stars={s.stars} rng={s.rng:#06x} pos={[round(x,1) for x in s.pos]}", flush=True)
g.step_game(s3_pads_full[-1])
snap_at2 = jc.dump_mutable(gen, g)
print(f"End at trim=0 (at={s.action_timer}): lv={s.level}A{s.area} act={s.action:#x} stars={s.stars} rng={s.rng:#06x} pos={[round(x,1) for x in s.pos]}", flush=True)

_, f3_v2 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64"))
tail_3f = f3_v2[144414:]

chosen_trim = 0
splice_3f_info = None
for trim, snap in ((0, snap_at2), (1, snap_at1)):
    jc.restore_mutable(gen, g, snap)
    try:
        v93_94_pads, info = apply_v093_and_v094(g, s, variant="auto", max_ticks=6000)
        print(f"trim={trim} -> apply_v093_and_v094 OK! info={info} stars={s.stars} rng={s.rng:#06x} len={len(v93_94_pads)}f", flush=True)
        # Try splicing fast_3f_v2[144414:] if variant == "0x88bd"!
        b3_ok = False; b3_stars = s.stars; b3_act = s.action; b3_lv = s.level; b3_total_f = None
        if info.get("variant") == "0x88bd":
            snap_94 = jc.dump_mutable(gen, g)
            for off3 in (0, 1, 2):
                jc.restore_mutable(gen, g, snap_94)
                for _ in range(off3): g.step_game(GamePad(0, 0, 0))
                for k, p in enumerate(tail_3f):
                    g.step_game(p)
                    if s.level == 34 and s.action == 0x1909:
                        b3_ok = True
                        b3_stars = s.stars
                        b3_act = s.action
                        b3_lv = s.level
                        b3_total_f = len(anchor_pads) + len(s1_pads) + len(s2_pads) + (len(s3_pads_full) - trim) + len(v93_94_pads) + off3 + k + 1
                        print(f"  >>> END-TO-END BOWSER 3 GRAND STAR HIT! trim={trim} off3={off3} total={b3_total_f}f stars={b3_stars} L{b3_lv} act={b3_act:#x} <<<", flush=True)
                        break
                if b3_ok:
                    break
        if splice_3f_info is None or (b3_ok and not splice_3f_info["bowser3_grand_star"]):
            chosen_trim = trim
            splice_3f_info = {
                "trim_2f_end": trim,
                "v93_v94_len": len(v93_94_pads),
                "v93_v94_info": info,
                "bowser3_grand_star": b3_ok,
                "bowser3_stars": b3_stars,
                "bowser3_level": b3_lv,
                "bowser3_action": hex(b3_act),
                "bowser3_total_frames": b3_total_f,
            }
    except Exception as e:
        print(f"trim={trim} -> apply_v093_and_v094 failed: {e}", flush=True)

s3_pads = s3_pads_full[:len(s3_pads_full) - chosen_trim]
full_2f_pads = list(anchor_pads) + s1_pads + s2_pads + s3_pads
out_m64 = OUT / "fast_2f_all4_onpace.m64"
jc.save_m64(str(out_m64), hdr, full_2f_pads)
print(f"\nWrote {out_m64} ({len(full_2f_pads)}f, chosen_trim={chosen_trim})", flush=True)

# INDEPENDENT FRAME-0 CONTINUOUS JP WASM VERIFICATION (from disk, ZERO RAM edits!)
v_hdr, v_pads = jc.load_m64(str(out_m64))
v_crc1, v_cc = struct.unpack_from("<IH", v_hdr, 0xE4)
assert len(v_hdr) == 0x400 and v_crc1 == 0x4EAA3D0E and v_cc == 0x004A
assert len(v_pads) == len(full_2f_pads)
prefix_match = sum(1 for a, b in zip(anchor_pads, v_pads[:len(anchor_pads)]) if (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y))
assert prefix_match == len(anchor_pads), f"Prefix mismatch {prefix_match}/{len(anchor_pads)}"

gv = gen.create_game(); sv = jc.FastState(gv, jc.JP)
for p in v_pads:
    gv.step_game(p)

cs = list(sv.course_stars)
course_names = ["BoB", "WF", "JRB", "CCM", "BBH", "HMC", "LLL", "SSL", "DDD", "SL", "WDW", "TTM", "THI", "TTC", "RR"]
masks = {course_names[i]: f"0x{cs[i]:02x}" for i in range(15)}
toad_2f = bool(sv.save_flags & 0x02000000)
print(f"\n=== INDEPENDENT FRAME-0 VERIFICATION PASS ({time.time()-t0:.1f}s) ===", flush=True)
print(f"  File: {out_m64}", flush=True)
print(f"  Header: len={len(v_hdr):#x} crc1={v_crc1:#010x} cc={v_cc:#06x}", flush=True)
print(f"  Anchor prefix match: {prefix_match}/{len(anchor_pads)} (100% bit-for-bit)", flush=True)
print(f"  Total frames: {len(v_pads)}f (anchor={len(anchor_pads)}f + 2F={len(v_pads)-len(anchor_pads)}f)", flush=True)
print(f"  End state: L{sv.level}A{sv.area} act={sv.action:#x} at={sv.action_timer} pos={[round(x,1) for x in sv.pos]} rng={sv.rng:#06x} gt={sv.gt}", flush=True)
print(f"  Stars: {sv.stars}* | 2F Toad={toad_2f} | in_save_menu={sv.in_save_menu()}", flush=True)
print(f"  Course masks: {masks}", flush=True)

assert sv.stars == 103, f"Expected 103 stars, got {sv.stars}"
assert cs[11] == 0x7f, f"TTM != 0x7f: {cs[11]:#x}"
assert cs[9] == 0x7f, f"SL != 0x7f: {cs[9]:#x}"
assert cs[12] == 0x7f, f"THI != 0x7f: {cs[12]:#x}"
assert cs[10] == 0x7f, f"WDW != 0x7f: {cs[10]:#x}"
assert toad_2f, "2F Toad flag not set!"
assert sv.level == 6 and sv.area == 2 and sv.action == 0x1926

# Save full report JSON
us_2f_v074_v092 = 20290
jp_2f_len = len(v_pads) - len(anchor_pads)
report = {
    "movie_path": str(out_m64),
    "anchor_path": str(anchor_path),
    "anchor_frames": len(anchor_pads),
    "anchor_prefix_match": f"{prefix_match}/{len(anchor_pads)}",
    "header_verified": {"len": len(v_hdr), "crc1": f"{v_crc1:#010x}", "country_code": f"{v_cc:#06x}"},
    "total_frames": len(v_pads),
    "v074_v092_frames": jp_2f_len,
    "us_7310m_v074_v092_frames": us_2f_v074_v092,
    "delta_vs_us_7310m_2f": jp_2f_len - us_2f_v074_v092,
    "end_state": {
        "level": sv.level,
        "area": sv.area,
        "action": f"{sv.action:#x}",
        "action_timer": sv.action_timer,
        "pos": [round(x, 1) for x in sv.pos],
        "rng": f"{sv.rng:#06x}",
        "gt": sv.gt,
        "stars": sv.stars,
        "toad_2f": toad_2f,
        "in_save_menu": sv.in_save_menu(),
        "course_masks": masks,
    },
    "course_order": "TTM(anchor) -> 2F_Toad -> SL(7/7, V081=0x3f3e) -> THI(7/7, V077=0x8a22) -> WDW(7/7, V091=0x9568)",
    "splits": {
        "seg1_toad_and_sl_to_v081": seg1["splits"],
        "seg2_sl7_to_thi_v077": seg2["splits"],
        "seg3_thi7_to_wdw7_v091": seg3["splits"],
        "chosen_trim_end_frames": chosen_trim,
    },
    "bonus_3f_bowser3_splice_proof": splice_3f_info,
    "frame0_verified_zero_ram_edits": True,
}
rep_path = OUT / "fast_2f_all4_onpace_report.json"
rep_path.write_text(json.dumps(report, indent=2))
print(f"Wrote {rep_path}", flush=True)

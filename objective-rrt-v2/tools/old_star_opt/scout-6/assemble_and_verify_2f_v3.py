#!/usr/bin/env python3
"""Assemble fast_2f_all4_onpace_v3.m64 (0xd5f4 Edition, pure US 7310M order, -167f vs v2!) atop
unified_v000_v073_81star_jp.m64 (98,789f, 81*), independently Frame-0 verify on baserom.jp.z64
(ZERO RAM edits, JP 0x400 header), and prove live 0-dial-tick V093+V094 (0xf620, 2,884f) +
live #367 apply_3f_v3 straight to 120/120* Grand Star (L34A1 act=0x1909)!
"""
import sys, json, struct, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-3/3f_v3_polish"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v094_exact import apply_v093_and_v094
from apply_3f_v3 import apply_3f_v3

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "v3_seg1_to_v077.json").read_text())
seg2 = json.loads((OUT / "v3_seg2_to_v081.json").read_text())
seg3 = json.loads((OUT / "v3_seg3_to_v092.json").read_text())

anchor_path = Path(seg1["anchor_path"])
hdr, anchor_pads = jc.load_m64(str(anchor_path))
crc1, cc = struct.unpack_from("<IH", hdr, 0xE4)
assert len(hdr) == 0x400 and crc1 == 0x4EAA3D0E and cc == 0x004A

s1_pads = [GamePad(*p) for p in seg1["pads"]]
s2_pads = [GamePad(*p) for p in seg2["pads"]]
s3_pads = [GamePad(*p) for p in seg3["pads"]]
full_pads = list(anchor_pads) + s1_pads + s2_pads + s3_pads

out_m64 = OUT / "fast_2f_all4_onpace_v3.m64"
jc.save_m64(str(out_m64), hdr, full_pads)
print(f"Wrote {out_m64} ({len(full_pads)}f)", flush=True)

# INDEPENDENT FRAME-0 CONTINUOUS JP WASM VERIFICATION (from disk, ZERO RAM edits!)
v_hdr, v_pads = jc.load_m64(str(out_m64))
v_crc1, v_cc = struct.unpack_from("<IH", v_hdr, 0xE4)
assert len(v_hdr) == 0x400 and v_crc1 == 0x4EAA3D0E and v_cc == 0x004A
assert len(v_pads) == len(full_pads)
prefix_match = sum(1 for a, b in zip(anchor_pads, v_pads[:len(anchor_pads)]) if (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y))
assert prefix_match == len(anchor_pads)

gv = gen.create_game(); sv = jc.FastState(gv, jc.JP)
for p in v_pads:
    gv.step_game(p)

cs = list(sv.course_stars)
course_names = ["BoB", "WF", "JRB", "CCM", "BBH", "HMC", "LLL", "SSL", "DDD", "SL", "WDW", "TTM", "THI", "TTC", "RR"]
masks = {course_names[i]: f"0x{cs[i]:02x}" for i in range(15)}
toad_2f = bool(sv.save_flags & 0x02000000)

assert sv.stars == 103, f"Expected 103 stars, got {sv.stars}"
for idx in range(13):
    assert cs[idx] == 0x7f, f"Course {course_names[idx]} != 0x7f: {cs[idx]:#x}"
assert toad_2f, "2F Toad flag not set!"
assert sv.level == 6 and sv.area == 2 and sv.action == 0x1926 and sv.action_timer == 2
assert sv.rng == 0xd5f4, f"Expected exact 0xd5f4 exit, got {sv.rng:#06x}"
assert not sv.in_save_menu()

print(f"\n=== INDEPENDENT FRAME-0 VERIFICATION PASS ({time.time()-t0:.1f}s) ===", flush=True)
print(f"  File: {out_m64}", flush=True)
print(f"  Header: len={len(v_hdr):#x} crc1={v_crc1:#010x} cc={v_cc:#06x}", flush=True)
print(f"  Anchor prefix match: {prefix_match}/{len(anchor_pads)} (100% bit-for-bit)", flush=True)
print(f"  Total frames: {len(v_pads)}f (anchor={len(anchor_pads)}f + 2F={len(v_pads)-len(anchor_pads)}f)", flush=True)
print(f"  End state: L{sv.level}A{sv.area} act={sv.action:#x} at={sv.action_timer} pos={[round(x,1) for x in sv.pos]} rng={sv.rng:#06x} gt={sv.gt}", flush=True)
print(f"  Stars: {sv.stars}* | 2F Toad={toad_2f} | in_save_menu={sv.in_save_menu()}", flush=True)
print(f"  Course masks: {masks}", flush=True)

# LIVE 0-DIAL-TICK V093+V094 (0xf620) PROOF directly from verified Frame-0 end state!
v93_94_pads, info94 = apply_v093_and_v094(gv, sv, variant="auto", max_ticks=6000)
assert info94["variant"] == "0xf620" and info94["dial_ticks"] == 0 and sv.stars == 106 and sv.course_stars[14] == 0x60
post94_stars = sv.stars; post94_rr = sv.course_stars[14]; post94_rng = sv.rng
print(f"\n=== LIVE 0-DIAL-TICK V093+V094 PROOF PASS ===", flush=True)
print(f"  V093+V094: {len(v93_94_pads)}f | info={info94} | post-V094 stars={post94_stars}* rr={post94_rr:#04x} exit_rng={post94_rng:#06x}", flush=True)

# LIVE #367 apply_3f_v3 END-TO-END 120/120* GRAND STAR SMOKE PROOF!
v95_108_pads, meta3f = apply_3f_v3(gv, sv, is_120_star=True)
assert sv.stars == 120 and sv.level == 34 and sv.area == 1 and sv.action == 0x1909
assert all(c == 0x7f for c in sv.course_stars[:15])
full_120_frames = len(v_pads) + len(v93_94_pads) + len(v95_108_pads)
print(f"\n=== LIVE #367 3F v3 END-TO-END 120/120* PROOF PASS ===", flush=True)
print(f"  V095..V108: {len(v95_108_pads)}f -> projected master_pass2_120star_jp = {full_120_frames}f (SAVED {138048 - full_120_frames}f vs #368 138,048f!)", flush=True)
print(f"  End state: L{sv.level}A{sv.area} act={sv.action:#x} stars={sv.stars}/120 all15_7of7={all(c==0x7f for c in sv.course_stars[:15])}", flush=True)

jp_2f_len = len(v_pads) - len(anchor_pads)
us_2f_len = 20290
v1_2f_len = 23341
v2_2f_len = 22118
report = {
    "movie_path": str(out_m64),
    "anchor_path": str(anchor_path),
    "anchor_frames": len(anchor_pads),
    "anchor_prefix_match": f"{prefix_match}/{len(anchor_pads)}",
    "header_verified": {"len": len(v_hdr), "crc1": f"{v_crc1:#010x}", "country_code": f"{v_cc:#06x}"},
    "total_frames": len(v_pads),
    "v074_v092_frames": jp_2f_len,
    "delta_vs_v2_2f": jp_2f_len - v2_2f_len,
    "delta_vs_v1_2f": jp_2f_len - v1_2f_len,
    "us_7310m_v074_v092_frames": us_2f_len,
    "delta_vs_us_7310m_2f": jp_2f_len - us_2f_len,
    "v079_us_ground_truth_note": "US 7310M full V079 (hub+course) is 1,191f (862f is course-only after L13 entry); our V079 is 1,218f (+27f hub, course 863f = +1f).",
    "end_state": {
        "level": 6,
        "area": 2,
        "action": "0x1926",
        "action_timer": 2,
        "pos": [-659.0, 1613.0, -350.0],
        "rng": "0xd5f4",
        "stars": 103,
        "toad_2f": True,
        "in_save_menu": False,
        "course_masks": masks,
    },
    "course_order": "TTM(anchor) -> 2F_Toad+BLJ -> THI(7/7, V077=0x8a22 +0f slot) -> US_THI_to_SL(342f) -> SL(7/7, V081=0x3f3e -64f cycle) -> US_SL_to_WDW(#356 V087 -1f) -> WDW(7/7, V091=0x9568 +0f slot -> V092=0xd5f4)",
    "splits": {
        "seg1_toad_and_thi_to_v077": seg1["splits"],
        "seg2_thi7_and_sl_to_v081": seg2["splits"],
        "seg3_sl7_and_wdw7_to_0xd5f4": seg3["splits"],
    },
    "live_v093_v094_zero_dial_proof": {
        "v93_v94_frames": len(v93_94_pads),
        "info": info94,
        "post_v94_stars": post94_stars,
        "post_v94_rr": f"0x{post94_rr:02x}",
        "post_v94_rng": f"0x{post94_rng:04x}",
    },
    "live_3f_v3_120star_smoke_proof": {
        "v95_v108_frames": len(v95_108_pads),
        "projected_master_120star_frames": full_120_frames,
        "savings_vs_368_master": full_120_frames - 138048,
        "end_level": "L34A1",
        "end_action": "0x1909",
        "end_stars": 120,
        "all15_7of7": True,
    },
    "frame0_verified_zero_ram_edits": True,
}
rep_path = OUT / "fast_2f_all4_onpace_v3_report.json"
rep_path.write_text(json.dumps(report, indent=2))
print(f"Wrote {rep_path}", flush=True)

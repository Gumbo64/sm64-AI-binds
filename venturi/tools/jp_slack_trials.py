"""Replay fixed donor cuts against v136. No input generation or RAM pokes."""
import argparse
from pathlib import Path

from jp_postsl_splice import BASE, BASE_SHA, checked, with_inputs

US = "us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64"
US_SHA = "15061939f8588e763f61448793122614a928c23026c5a7cd7398fd7756516fc0"


def cuts(notes, jp, us):
    # Each tuple gives the first replaced input, the resume point and donor bytes.
    for load, pad in [(4424, 9), (7938, 4), (10766, 8), (40561, 1),
                      (55304, 9), (74132, 1), (87685, 1), (101243, 3)]:
        yield f"selector-{load}", load+26, load+26+pad, b""
    for frame in (112916, 112921, 112927, 112986, 112994):
        if jp[4*frame:4*frame+4] != bytes(4):
            raise ValueError("Expected neutral hub input")
        yield f"idle-{frame}", frame, frame+1, b""
    yield "SL1", 101290, 101519, (notes / "sl_s1_v45_minus1f_prefix103852.m64").read_bytes()[1024+103624*4:]
    for name, start, stop, offset, gain in [
        ("zone56_ms1_castle104_minus1f_PREFIX_NOT_BANKED.m64", 112519, 113002, 325, 1),
        ("../pool_v9_slot_glm53_innov_v9_001_01/ttc_timer_minus2.m64", 120184, 121630, 597, 2),
        ("../claude_jp_v093_slot91_manip_v87/s_g72a.m64", 121769, 122033, 73, 5),
        ("../claude_jp_wmotr21_and_vi_v86/cand_b3_from_us.m64", 126770, 128330, 73, 4),
        ("../savant_jp_bits_b3_m20f_v86/cand_bits_jp129241.m64", 126770, 128330, 73, 8),
        ("rr_s4_v62b_minus6f_109star_118144.m64", 117454, 117785, 69, 0),
        ("ttc_s6_100c_v17_minus1f_122898.m64", 121769, 122033, 591, 1),
        ("ttc_s3_v27_minus1f_rngbreak.m64", 121769, 122033, 399, 1),
        ("wmotr_s1_v20_parity_126588.m64", 124951, 126040, 527, 0),
        ("cand_jp_wmotr21_129249.m64", 124681, 126156, 73, 0),
        ("v37_ttc_100c_s6_1f_122367.m64", 120698, 122033, 335, 1),
        ("../bits_ttc/ttc_100c_m2f_122385.m64", 121769, 122033, 79, 2),
        ("../claude_jp_v093_slot91_manip_v87/cand_g74a_m3f_ttc_rngoff3.m64",
         121769, 122033, 73, 3),
        ("ttc_100c_v61b_minus4f_114star_122383.m64", 121769, 122033, 79, 4),
        ("v41_ds_ttc_v115_m4f_mask66_CANDIDATE.m64", 122457, 122744, 335, 4),
        ("v44_ds_ttc_s117_m2f_arrival_CANDIDATE.m64", 123759, 123937, 271, 2),
    ]:
        data = (notes / name).read_bytes()[1024:]
        part = data[(start+offset)*4:(stop+offset-gain)*4]
        if len(part) != 4*(stop-start-gain):
            raise ValueError(name)
        yield Path(name).stem, start, stop, part
    for name, start, stop, a, b in (
        ("US-WF", 15877, 16760, 15839, 16699),
        ("US-BBH", 29987, 31188, 29904, 31041),
        ("US-LLL", 66523, 68380, 66235, 68063),
        ("US-THI", 95767, 97995, 94673, 96780),
    ):
        yield name, start, stop, us[4*a:4*b]
    yield "US-TTC", 120698, 122033, us[120341*4:121655*4]
    yield "US-clone-JP-menu", 121769, 122033, (
        us[121412*4:121539*4] + jp[121906*4:122033*4])
    yield "US-B3", 128717, 128874, us[128327*4:128483*4]


def main():
    import venturi_cli as cli
    from midlevel_0f import build_rng_index
    import struct

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--early", action="store_true", help="Only pre-SL and SL trials")
    parser.add_argument("--only", nargs="+", help="Restrict to named donor stems")
    args = parser.parse_args()
    base = checked(args.notes / BASE, BASE_SHA)
    jp = base[1024:]
    us = checked(args.notes / US, US_SHA)[1024:]
    args.out.mkdir(exist_ok=False)
    idx = build_rng_index()
    due = {v["star_frame"]: v["star_num"] for v in
           cli._collect_phases(str(args.notes / BASE), "jp")["visits"]}
    emu = cli.Emu("jp")
    pads = cli.read_m64(str(args.notes / BASE))[1]
    for name, start, stop, part in sorted(cuts(args.notes, jp, us), key=lambda c: c[1]):
        if args.only and name not in args.only:
            continue
        if args.early and start >= 110000:
            break
        emu.run_to(pads, start)
        snapshot = emu.snapshot()
        body = jp[:4*start] + part + jp[4*stop:]
        shift = (len(jp)-len(body))//4
        state = emu.st
        stars = state.stars
        events = []
        bad = None
        for pad in struct.iter_unpack(">Hbb", body[4*start:]):
            emu.step(pad)
            if not state.camera_selection_flags & 4:
                bad = bad or emu.frame
            if state.stars != stars or emu.frame+shift in (122413, 124317, 124951, 126580):
                stars = state.stars
                events.append((emu.frame, stars, state.level, idx.get(state.rng)))
            if cli._is_grand_star(state):
                break
            if start < 110000 and stars < due.get(emu.frame+shift, 0):
                break
        print(name, shift, events, hex(state.action), 'cf_loss', bad, flush=True)
        if start >= 110000:
            with (args.out / (name+'.m64')).open('xb') as out:
                out.write(with_inputs(base[:1024], body))
        emu.restore(snapshot)


if __name__ == "__main__":
    main()

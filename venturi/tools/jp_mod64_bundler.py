"""Exact 0-mod-64 multi-visit bundle planner for JP 120-star pre-SL slack.

Models every measured pre-SL JP saving (verified donors on disk, selector trims,
and real playable search targets after separating JP ROM dialog/dance floors),
respects mutual exclusions, and checks every empirically measured JP v136
gGlobalTimer phase gate (64-residue sweeps at fixed reference RNG):
  - V037 HMC:100c:        51/64 pass (saved mod 64 not in HMC_DEAD_SAVED_MOD64)
  - V043..V047 LLL_1..5:  saved == 0 (mod 8)
  - V048 LLL:100c:        saved == 0 (mod 8)   [measured 8/64, period 8]
  - V052 SSL:100c:        saved % 32 in {0, 1, 14..31} [measured 40/64 = 20/32]
  - V056 JRB:100c:        64/64 pass (period 1 at fixed RNG)
  - V064 TTM:100c:        saved == 0 (mod 2)   [measured 32/64, period 2]
  - V071 THI:100c:        64/64 pass at fixed RNG (optional strict mod 4)
  - V078 SL:100c:         saved == 0 (mod 64)  [measured 1/64, period 64]

Note: V011 WF:S1 (+23f raw vs US v135) is a 100% non-playable JP ROM dialog
floor (-5f dlg 30 + +16f dlg 114 + +12f dlg 115; 0f climb/fight/grab delta) and
is intentionally excluded from playable slack items.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class SlackItem:
    item_id: str
    visit: int          # JP visit index where delta applies
    frames: int         # positive integer frames saved (D -= frames)
    status: str         # verified_on_disk | selector_trim | search_target
    conflict_group: Optional[str] = None
    note: str = ""


# Empirically measured JP v136 V037 HMC:100c dead saved_frames (mod 64):
# 51/64 pass; fails ONLY on these 13 residues (period 64).
HMC_DEAD_SAVED_MOD64 = frozenset({9, 10, 11, 25, 26, 27, 28, 42, 43, 44, 58, 59, 60})

# Empirically measured JP v136 V052 SSL:100c passing saved_frames (mod 32):
# 40/64 (20/32) pass: saved % 32 in {0, 1, 14..31} (gt0%64=34 -> gt%32 in [1..20]).
SSL_ALLOWED_SAVED_MOD32 = frozenset({0, 1, *range(14, 32)})


def hmc_phase_ok(saved_through_v037_sel: int) -> bool:
    return (saved_through_v037_sel % 64) not in HMC_DEAD_SAVED_MOD64


def ssl_phase_ok(saved_before_v052: int) -> bool:
    return (saved_before_v052 % 32) in SSL_ALLOWED_SAVED_MOD32


# Catalog of JP v136 pre-SL slack items (all verified against US v135 + on-disk donors)
JP_PRESL_ITEMS: Tuple[SlackItem, ...] = (
    # --- Already verified on disk (Frame-0 verified JP prefixes) ---
    SlackItem(
        "m16_ddd_hmc",
        37,
        16,
        "verified_on_disk",
        conflict_group="ddd_hmc_base",
        note="neon_jp_v136_truecf4_m16f_93star_103593_PREFIX.m64 (V029 DDD -9f + V037 HMC sel -7f, 100% true cf=4)",
    ),
    SlackItem(
        "v037_sel_m8",
        37,
        8,
        "verified_on_disk",
        conflict_group="ddd_hmc_base",
        note="neon_jp_v136_v037_sel_m8f_62star_71217_PREFIX.m64 (standalone V037 HMC sel 53->45, bit-identical RNG)",
    ),
    SlackItem(
        "v048_lll_v62b",
        48,
        8,
        "verified_on_disk",
        conflict_group="v048_first8",
        note="lll_100c_v62b_rebased129270_minus8f_59star_68677.m64 (V048 Area 1 -8f; stacks on truecf4_m16 -> -24f@62*)",
    ),
    SlackItem(
        "v074_sl_s1_m13",
        74,
        13,
        "verified_on_disk",
        conflict_group="v074_sl1",
        note="astra_jp_v136_sl13_93star_103596 (V074 hub -9f + sel -3f + play -1f; stacks on truecf4_m16 -> -29f@93*)",
    ),
    SlackItem(
        "v002_ccm_m31",
        2,
        31,
        "verified_on_disk",
        conflict_group="ccm_block",
        note="jp_v113_ccm_m31f_wf100c_17star_20259_VERIFIED.m64 (V002/V004/V006 sel -21f + V002 play -10f; WF:100c RNG 0xd103)",
    ),
    SlackItem(
        "v060_jrb_hub_m5",
        60,
        5,
        "verified_on_disk",
        conflict_group="v060_hub",
        note="jp_jrb72_hub_minus5f_83325.m64 (V060 JRB:S6 castle hub -5f; stacks on truecf4_m16 -> -21f@76*)",
    ),
    SlackItem(
        "v023_bbh_m1",
        23,
        1,
        "verified_on_disk",
        conflict_group="v023_bbh",
        note="jp_v136_astra_bbh_s1_minus1_27star_31303_PREFIX.m64 (V023 BBH:S1 -1f)",
    ),
    # --- Pure selector trims (not already inside m16 / ccm_m31 / sl_s1_m13) ---
    SlackItem(
        "sel_v002_m9",
        2,
        9,
        "selector_trim",
        conflict_group="ccm_block",
        note="V002 CCM:100c selector 53->44 (-9f)",
    ),
    SlackItem(
        "sel_v004_m4",
        4,
        4,
        "selector_trim",
        conflict_group="ccm_block",
        note="V004 CCM:S4 selector 48->44 (-4f)",
    ),
    SlackItem(
        "sel_v006_m8",
        6,
        8,
        "selector_trim",
        conflict_group="ccm_block",
        note="V006 CCM:S6 selector 52->44 (-8f)",
    ),
    SlackItem(
        "sel_v029_m1",
        29,
        1,
        "selector_trim",
        conflict_group="sel_v029",
        note="V029 DDD:100c selector 45->44 (-1f; verified through 44* on m16f, shifts CotMC RNG)",
    ),
    SlackItem(
        "sel_v037_rem2",
        37,
        2,
        "selector_trim",
        conflict_group="sel_v037_rem",
        note="V037 HMC:100c remaining selector after m16 (-2f of 9f)",
    ),
    SlackItem(
        "sel_v053_m1",
        53,
        1,
        "selector_trim",
        conflict_group="sel_v053",
        note="V053 SSL:S2 selector 45->44 (-1f)",
    ),
    SlackItem(
        "sel_v064_m1",
        64,
        1,
        "selector_trim",
        conflict_group="sel_v064",
        note="V064 TTM:100c selector 45->44 (-1f)",
    ),
    # --- Playable search targets (after subtracting verified JP ROM dialog/dance floors) ---
    SlackItem(
        "v037_hmc_hub_post_m2",
        37,
        2,
        "search_target",
        conflict_group="v037_extra",
        note="V037 HMC hub +1f + post-100c double-jump +1f = 2f playable (+11f is JP 100c dance floor)",
    ),
    SlackItem(
        "v039_hmc_lll_cf4_m9",
        39,
        9,
        "search_target",
        conflict_group="hmc_lll_pause",
        note="HMC->LLL Lakitu pause removal (-5f HMC + -4f LLL = -9f; 0f-padded version already in truecf4_m16)",
    ),
    SlackItem(
        "v048_lll_extra_m10",
        48,
        10,
        "search_target",
        conflict_group="v048_extra10",
        note="V048 LLL:100c remaining Area 1 slack beyond lll_v62b (+3f pre-70c + +4f 76->77c + +3f 90c->Area2)",
    ),
    SlackItem(
        "v019_bob_m9",
        19,
        9,
        "search_target",
        conflict_group="v019_bob",
        note="V019 BoB:100c playable slack (+7f Koopa anim-9 decel cycle + +2f post-dance; +13f is JP ROM floor)",
    ),
    SlackItem(
        "v002_003_ccm_extra_m32",
        2,
        32,
        "search_target",
        conflict_group="ccm_extra",
        note="Remaining CCM playable slack beyond ccm_m31 (V002 +16f + V003 +16f; V005 +33f is ROM floor)",
    ),
    SlackItem(
        "v068_thi_hub_m7",
        68,
        7,
        "search_target",
        conflict_group="v068_hub",
        note="V068 Castle S2 + THI S2 hub approach (+7f vs US)",
    ),
    SlackItem(
        "v023_bbh_s1_m32",
        23,
        32,
        "search_target",
        conflict_group="v023_bbh",
        note="Conservative half of V023 BBH:S1 playable slack (+64f raw = 39f pre-hit + 25f post-camera)",
    ),
    SlackItem(
        "v071_thi_100c_m64",
        71,
        64,
        "search_target",
        conflict_group="v071_thi",
        note="V071 THI:100c (+110f pre-100c playable; single-visit -64f = self-contained 0 mod 64!)",
    ),
)


def evaluate_gates(
    chosen: Sequence[SlackItem],
    thi_absorbable: bool = True,
    check_ssl_window: bool = True,
    check_hmc_window: bool = True,
    pad_frames: int = 0,
    pad_visit: int = 74,
) -> Dict[str, object]:
    """Check cumulative savings at every empirically measured pre-SL JP phase gate."""
    def cum_before(visit_idx: int) -> int:
        val = sum(it.frames for it in chosen if it.visit < visit_idx)
        if pad_frames and pad_visit < visit_idx:
            val -= pad_frames
        return val

    # V037 HMC:100c sees upstream savings + V037 selector trims (not post-100c play).
    d_v037 = sum(
        it.frames
        for it in chosen
        if it.visit < 37 or (it.visit == 37 and it.item_id in ("m16_ddd_hmc", "v037_sel_m8", "sel_v037_rem2"))
    )
    if pad_frames and pad_visit <= 37:
        d_v037 -= pad_frames
    d_v043 = cum_before(43)
    d_v048 = cum_before(48)
    d_v052 = cum_before(52)
    d_v056 = cum_before(56)
    d_v064 = cum_before(64)
    d_v071 = cum_before(71)
    d_v078 = cum_before(78)

    gates = {
        "HMC64_V037": ((not check_hmc_window) or hmc_phase_ok(d_v037), d_v037),
        "LLL8_V043": (d_v043 % 8 == 0, d_v043),
        "LLL8_V048": (d_v048 % 8 == 0, d_v048),
        "SSL32_V052": ((not check_ssl_window) or ssl_phase_ok(d_v052), d_v052),
        "JRB1_V056": (True, d_v056),
        "TTM2_V064": (d_v064 % 2 == 0, d_v064),
        "THI4_V071": (thi_absorbable or (d_v071 % 4 == 0), d_v071),
        "SL64_V078": (d_v078 % 64 == 0 and d_v078 > 0, d_v078),
    }
    return {
        "all_ok": all(ok for ok, _ in gates.values()),
        "total_saved": d_v078,
        "gates": {k: {"ok": ok, "saved_before": val} for k, (ok, val) in gates.items()},
    }


def find_mod64_bundles(
    items: Sequence[SlackItem] = JP_PRESL_ITEMS,
    target: int = 64,
    allowed_statuses: Optional[Iterable[str]] = None,
    thi_absorbable: bool = True,
    check_ssl_window: bool = True,
    check_hmc_window: bool = True,
    max_items: int = 7,
    max_pad: int = 0,
) -> List[Dict[str, object]]:
    """Enumerate all conflict-free subsets achieving `target` (mod 64) with pad <= `max_pad`."""
    allowed = set(allowed_statuses) if allowed_statuses is not None else None
    pool = [it for it in items if allowed is None or it.status in allowed]
    results: List[Dict[str, object]] = []
    seen_keys = set()

    def backtrack(idx: int, chosen: List[SlackItem], used_groups: set, total: int) -> None:
        if target <= total <= target + max_pad:
            key = tuple(it.item_id for it in chosen)
            if key not in seen_keys:
                pad = total - target
                for pad_visit in ((74,) if pad == 0 else (74, 37)):
                    ev = evaluate_gates(
                        chosen,
                        thi_absorbable=thi_absorbable,
                        check_ssl_window=check_ssl_window,
                        check_hmc_window=check_hmc_window,
                        pad_frames=pad,
                        pad_visit=pad_visit,
                    )
                    if ev["all_ok"]:
                        seen_keys.add(key)
                        n_search = sum(1 for it in chosen if it.status == "search_target")
                        n_disk = sum(1 for it in chosen if it.status == "verified_on_disk")
                        disk_frames = sum(it.frames for it in chosen if it.status == "verified_on_disk")
                        results.append(
                            {
                                "total_saved": target,
                                "raw_saved": total,
                                "pad_frames": pad,
                                "pad_visit": pad_visit if pad else None,
                                "disk_frames": disk_frames,
                                "search_items": n_search,
                                "disk_items": n_disk,
                                "items": [it.item_id for it in chosen],
                                "breakdown": [(it.item_id, it.visit, it.frames, it.status) for it in chosen],
                                "gates": ev["gates"],
                            }
                        )
                        break
        if total >= target + max_pad or len(chosen) >= max_items or idx >= len(pool):
            return
        rem = sum(it.frames for it in pool[idx:])
        if total + rem < target:
            return

        it = pool[idx]
        if it.conflict_group is None or it.conflict_group not in used_groups:
            prereq_ok = True
            ids = {c.item_id for c in chosen}
            if it.item_id == "v048_lll_extra_m10" and "v048_lll_v62b" not in ids:
                prereq_ok = False
            if it.item_id == "v002_003_ccm_extra_m32" and "v002_ccm_m31" not in ids:
                prereq_ok = False
            if it.item_id == "sel_v037_rem2" and "m16_ddd_hmc" not in ids:
                prereq_ok = False
            if prereq_ok:
                if it.conflict_group is not None:
                    used_groups.add(it.conflict_group)
                chosen.append(it)
                backtrack(idx + 1, chosen, used_groups, total + it.frames)
                chosen.pop()
                if it.conflict_group is not None:
                    used_groups.remove(it.conflict_group)

        backtrack(idx + 1, chosen, used_groups, total)

    backtrack(0, [], set(), 0)
    results.sort(key=lambda r: (r["search_items"], r["pad_frames"], -r["disk_frames"], len(r["items"]), r["items"]))
    return results


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=int, default=64, help="Target frame reduction (default: 64)")
    parser.add_argument("--max-pad", type=int, default=0, help="Allow up to N frames of selector/hub pad")
    parser.add_argument("--strict-thi", action="store_true", help="Require D == 0 (mod 4) at V071 THI:100c")
    parser.add_argument("--disk-only", action="store_true", help="Only verified_on_disk + selector_trim items")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    args = parser.parse_args(argv)

    statuses = ("verified_on_disk", "selector_trim") if args.disk_only else None
    bundles = find_mod64_bundles(
        target=args.target,
        allowed_statuses=statuses,
        thi_absorbable=not args.strict_thi,
        max_pad=args.max_pad,
    )
    if args.json:
        print(json.dumps(bundles, indent=2))
        return 0
    print(
        f"Found {len(bundles)} gate-valid -{args.target}f bundles "
        f"(max_pad={args.max_pad}, strict_thi={args.strict_thi}, disk_only={args.disk_only}):"
    )
    for i, b in enumerate(bundles[:25], 1):
        parts = " + ".join(f"{iid}(-{fr})" for iid, _, fr, _ in b["breakdown"])
        if b["pad_frames"]:
            parts += f" + pad(+{b['pad_frames']}@V{b['pad_visit']:03d})"
        g_v37 = b["gates"]["HMC64_V037"]["saved_before"]
        g_v43 = b["gates"]["LLL8_V043"]["saved_before"]
        g_v52 = b["gates"]["SSL32_V052"]["saved_before"]
        g_v71 = b["gates"]["THI4_V071"]["saved_before"]
        print(
            f"  {i:2d}. disk={b['disk_frames']:2d}f search={b['search_items']} pad={b['pad_frames']}f | "
            f"V037=-{g_v37:2d} V043=-{g_v43:2d} V052=-{g_v52:2d} V071=-{g_v71:2d} V078=-{b['total_saved']:2d} | {parts}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

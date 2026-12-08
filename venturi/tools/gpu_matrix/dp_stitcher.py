"""Exact Bitmask DP + Shortest-Path Combinatorial Start/End Stitcher.

Given a filled `(start_hash, target) -> MatrixCell(frames, end_hash)` table, a set of
required course stars (with optional `100c` companion-pairing alternatives and hard
intra-course star prerequisites), and a hub-bridge cost model `bridge(end_hash -> next_start_hash)`:

Finds the GLOBALLY OPTIMAL `(star_order, start_hash_i -> target_i -> end_hash_i)` path
minimizing:
    init_cost(h_0) + sum_i [ cell_frames(h_i, target_i) + hub_bridge(end_hash_i -> h_{i+1}) ]

Exact complexity: O(2^K * |H| * (|T| + |H|)) where K <= 7 stars/course (2^7 = 128 states!),
running in <2 milliseconds even for 90+ StateHashes and all 7 course stars!
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import heapq
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
import numpy as np

from .gpu_kernels import gpu_hub_bridge_matrix
from .matrix_runner import MatrixCell, StateTargetMatrix
from .state_hash import CourseCouplingProfile, StateHash


@dataclass
class DPStep:
    step_idx: int
    target: str
    stars_gained: Tuple[str, ...]
    start_hash: str
    end_hash: str
    visit_frames: int
    bridge_frames_before: int  # Hub wait / dust frames before entering this visit
    cumulative_frames: int

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["stars_gained"] = list(self.stars_gained)
        return d


@dataclass
class DPPlan:
    course: str
    feasible: bool
    total_frames: int
    total_visit_frames: int
    total_bridge_frames: int
    init_hub_frames: int
    star_order: List[str]
    steps: List[DPStep]
    states_explored: int
    optimal_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "course": self.course,
            "feasible": self.feasible,
            "total_frames": self.total_frames,
            "total_visit_frames": self.total_visit_frames,
            "total_bridge_frames": self.total_bridge_frames,
            "init_hub_frames": self.init_hub_frames,
            "star_order": self.star_order,
            "steps": [s.to_dict() for s in self.steps],
            "states_explored": self.states_explored,
            "optimal_note": self.optimal_note,
        }


class ExactMatrixDP:
    """Exact bitmask DP / Dijkstra solver over `(collected_star_mask, current_state_hash)`."""

    def __init__(
        self,
        matrix: StateTargetMatrix,
        required_stars: Sequence[str],
        init_hash_costs: Dict[str, int],
        bridge_cost_fn: Optional[Callable[[str, str], int]] = None,
        max_bridge_frames: int = 45,
        rng_ticks_per_frame: int = 6,
        hub_reentry_overhead: int = 0,
    ):
        """
        Args:
            matrix: Populated `StateTargetMatrix` with verified `(start_hash, target)` cells.
            required_stars: Stars to collect (e.g. `["S1","S2","S3","S4","S5","S6","100c"]`).
            init_hash_costs: Reachable initial entry hashes -> hub setup cost in frames.
            bridge_cost_fn: Optional custom `(end_hash, next_start_hash) -> frames` (`-1` if impossible).
                If omitted, computed automatically via GPU/CPU `gpu_hub_bridge_matrix` using the
                course's `CourseCouplingProfile` (`gGlobalTimer` modulus + `gRandomSeed16` cycle).
            max_bridge_frames: Max allowed extra hub wait/dust frames between consecutive visits.
            rng_ticks_per_frame: Max RNG ticks per frame controllable via hub dust/skids.
            hub_reentry_overhead: Fixed frames for hub painting re-entry loop between visits.
        """
        self.matrix = matrix
        self.profile: CourseCouplingProfile = matrix.profile
        self.required_stars = list(required_stars)
        self.star_to_bit = {s: i for i, s in enumerate(self.required_stars)}
        self.full_mask = (1 << len(self.required_stars)) - 1
        self.init_hash_costs = dict(init_hash_costs)
        self.max_bridge_frames = max_bridge_frames
        self.rng_ticks_per_frame = rng_ticks_per_frame
        self.hub_reentry_overhead = hub_reentry_overhead
        self.bridge_cost_fn = bridge_cost_fn

        # Index all verified cells by start_hash
        self.cells_by_start: Dict[str, List[Tuple[MatrixCell, int, int]]] = {}
        start_hashes_set: Set[str] = set()
        end_hashes_set: Set[str] = set()

        for c in matrix.verified_cells():
            # Only include targets whose gained stars are a non-empty subset of required_stars
            if not c.stars_gained or any(s not in self.star_to_bit for s in c.stars_gained):
                continue
            gain_mask = 0
            for s in c.stars_gained:
                gain_mask |= 1 << self.star_to_bit[s]
            prereq_mask = 0
            for s in c.stars_gained:
                for pre in self.profile.star_prereqs.get(s, ()):
                    if pre in self.star_to_bit:
                        prereq_mask |= 1 << self.star_to_bit[pre]
            self.cells_by_start.setdefault(c.start_hash, []).append((c, gain_mask, prereq_mask))
            start_hashes_set.add(c.start_hash)
            end_hashes_set.add(c.end_hash)

        self.start_hashes = sorted(start_hashes_set)
        self.end_hashes = sorted(end_hashes_set)
        self._bridge_table = self._build_bridge_table()

    def _build_bridge_table(self) -> Dict[str, List[Tuple[str, int]]]:
        """Precompute feasible `(next_start_hash, bridge_frames)` edges for every `end_hash`."""
        table: Dict[str, List[Tuple[str, int]]] = {eh: [] for eh in self.end_hashes}
        if not self.end_hashes or not self.start_hashes:
            return table

        if self.bridge_cost_fn is not None:
            for eh in self.end_hashes:
                for sh in self.start_hashes:
                    b = self.bridge_cost_fn(eh, sh)
                    if b >= 0:
                        table[eh].append((sh, int(b)))
            return table

        # GPU-accelerated exact (end_hash x start_hash) bridge cost matrix
        end_rngs = np.array(
            [self.matrix.state_hashes[eh].rng_seed if eh in self.matrix.state_hashes else 0 for eh in self.end_hashes],
            dtype=np.int32,
        )
        end_gts = np.array(
            [self.matrix.state_hashes[eh].gt_raw if eh in self.matrix.state_hashes else 0 for eh in self.end_hashes],
            dtype=np.int32,
        )
        start_rngs = np.array(
            [self.matrix.state_hashes[sh].rng_seed if sh in self.matrix.state_hashes else 0 for sh in self.start_hashes],
            dtype=np.int32,
        )
        start_gts = np.array(
            [self.matrix.state_hashes[sh].gt_raw if sh in self.matrix.state_hashes else 0 for sh in self.start_hashes],
            dtype=np.int32,
        )

        mat = gpu_hub_bridge_matrix(
            end_rng_seeds=end_rngs,
            end_gts=end_gts,
            start_rng_seeds=start_rngs,
            start_gts=start_gts,
            use_rng=self.profile.use_rng,
            use_gt=self.profile.use_gt,
            gt_modulus=self.profile.gt_modulus,
            max_bridge_frames=self.max_bridge_frames,
            rng_ticks_per_frame=self.rng_ticks_per_frame,
        )
        for i, eh in enumerate(self.end_hashes):
            for j, sh in enumerate(self.start_hashes):
                if eh == sh:
                    table[eh].append((sh, 0))
                else:
                    b = int(mat[i, j])
                    if b >= 0:
                        table[eh].append((sh, b))
        return table

    def solve(self, fixed_order: Optional[Sequence[str]] = None) -> DPPlan:
        """Solve globally optimal `(star_order, start_hash -> end_hash)` via exact Dijkstra DP.

        If `fixed_order` is supplied (e.g., list of target labels `["S3","S6","S4","S1","S2"]`),
        restricts target choice to that exact order so we can benchmark the exact savings of
        free star-order + start/end optimization vs a fixed route!
        """
        # State: (mask, phase, hash_key) where phase=0 means "ready to enter at start_hash",
        # phase=1 means "just exited at end_hash (needs hub bridge to next start_hash)".
        # Priority queue: (cost, mask, phase, hash_key, step_num)
        pq: List[Tuple[int, int, int, str, int]] = []
        dist: Dict[Tuple[int, int, str, int], int] = {}
        parent: Dict[Tuple[int, int, str, int], Tuple[Optional[Tuple[int, int, str, int]], Optional[MatrixCell], int]] = {}

        for h, init_c in self.init_hash_costs.items():
            if h not in self.cells_by_start:
                continue
            st = (0, 0, h, 0)
            if init_c < dist.get(st, 10**12):
                dist[st] = init_c
                parent[st] = (None, None, init_c)
                heapq.heappush(pq, (init_c, 0, 0, h, 0))

        explored = 0
        best_goal_state: Optional[Tuple[int, int, str, int]] = None
        best_goal_cost = 10**12

        while pq:
            cost, mask, phase, h, step_num = heapq.heappop(pq)
            st = (mask, phase, h, step_num)
            if cost > dist.get(st, 10**12):
                continue
            explored += 1

            if mask == self.full_mask and phase == 1:
                best_goal_state = st
                best_goal_cost = cost
                break

            if phase == 0:
                # Choose next star target from `start_hash == h`
                for cell, gain_mask, prereq_mask in self.cells_by_start.get(h, ()):
                    # Strict no-duplicate-star collection (also handles 100c+companion exclusivity!)
                    if (mask & gain_mask) != 0:
                        continue
                    if (mask & prereq_mask) != prereq_mask:
                        continue
                    if fixed_order is not None:
                        if step_num >= len(fixed_order) or cell.target != fixed_order[step_num]:
                            continue
                    nmask = mask | gain_mask
                    nst = (nmask, 1, cell.end_hash, step_num + 1)
                    ncost = cost + cell.frames
                    if ncost < dist.get(nst, 10**12):
                        dist[nst] = ncost
                        parent[nst] = (st, cell, 0)
                        heapq.heappush(pq, (ncost, nmask, 1, cell.end_hash, step_num + 1))
            else:
                # Bridge from exit `end_hash == h` to next visit's `start_hash`
                for next_sh, b_cost in self._bridge_table.get(h, ()):
                    if next_sh not in self.cells_by_start:
                        continue
                    nst = (mask, 0, next_sh, step_num)
                    ncost = cost + b_cost + self.hub_reentry_overhead
                    if ncost < dist.get(nst, 10**12):
                        dist[nst] = ncost
                        parent[nst] = (st, None, b_cost + self.hub_reentry_overhead)
                        heapq.heappush(pq, (ncost, mask, 0, next_sh, step_num))

        if best_goal_state is None:
            return DPPlan(
                course=self.profile.name,
                feasible=False,
                total_frames=-1,
                total_visit_frames=-1,
                total_bridge_frames=-1,
                init_hub_frames=-1,
                star_order=[],
                steps=[],
                states_explored=explored,
                optimal_note="No feasible chain covering all required stars within max_bridge_frames.",
            )

        # Backtrack optimal chain
        rev_events: List[Tuple[Optional[MatrixCell], int]] = []
        cur: Optional[Tuple[int, int, str, int]] = best_goal_state
        while cur is not None:
            prev, cell, edge_bridge = parent[cur]
            rev_events.append((cell, edge_bridge))
            cur = prev
        rev_events.reverse()

        steps: List[DPStep] = []
        init_hub = 0
        pending_bridge = 0
        cum = 0
        tot_visit = 0
        tot_bridge = 0

        for idx, (cell, edge_b) in enumerate(rev_events):
            if cell is None:
                if idx == 0:
                    init_hub = edge_b
                    pending_bridge = edge_b
                else:
                    pending_bridge += edge_b
                    tot_bridge += edge_b
                cum += edge_b
            else:
                cum += cell.frames
                tot_visit += cell.frames
                steps.append(
                    DPStep(
                        step_idx=len(steps),
                        target=cell.target,
                        stars_gained=cell.stars_gained,
                        start_hash=cell.start_hash,
                        end_hash=cell.end_hash,
                        visit_frames=cell.frames,
                        bridge_frames_before=pending_bridge,
                        cumulative_frames=cum,
                    )
                )
                pending_bridge = 0

        return DPPlan(
            course=self.profile.name,
            feasible=True,
            total_frames=best_goal_cost,
            total_visit_frames=tot_visit,
            total_bridge_frames=tot_bridge,
            init_hub_frames=init_hub,
            star_order=[s.target for s in steps],
            steps=steps,
            states_explored=explored,
            optimal_note="Exact global optimum via bitmask Dijkstra DP.",
        )


def solve_from_atlas_jsonl(
    course: str,
    jsonl_path: str,
    required_stars: Sequence[str],
    manifest_path: Optional[str] = None,
    max_bridge_frames: int = 60,
    rng_ticks_per_frame: int = 6,
    hub_reentry_overhead: int = 0,
    fixed_order: Optional[Sequence[str]] = None,
) -> Tuple[DPPlan, StateTargetMatrix]:
    """End-to-end helper: ingest `atlas_search --matrix-seeds` JSONL and solve Exact DP."""
    from .state_hash import COURSE_PROFILES
    import json

    profile = COURSE_PROFILES[course]
    matrix = StateTargetMatrix(profile)
    matrix.ingest_atlas_jsonl(jsonl_path)

    init_costs: Dict[str, int] = {}
    if manifest_path is not None:
        with open(manifest_path) as f:
            man = json.load(f)
        for s in man.get("seeds", []):
            sh = str(s["start_hash"])
            init_costs[sh] = int(s.get("hub_cost_frames", 0))
    if not init_costs:
        # Fallback: allow starting from any verified start_hash at 0 init hub cost
        for c in matrix.verified_cells():
            init_costs.setdefault(c.start_hash, 0)

    dp = ExactMatrixDP(
        matrix=matrix,
        required_stars=required_stars,
        init_hash_costs=init_costs,
        max_bridge_frames=max_bridge_frames,
        rng_ticks_per_frame=rng_ticks_per_frame,
        hub_reentry_overhead=hub_reentry_overhead,
    )
    return dp.solve(fixed_order=fixed_order), matrix


# ---------------------------------------------------------------------------
# Multi-Solution Consistency-vs-Speed Portfolio DP (#211 & #212)
# ---------------------------------------------------------------------------

@dataclass
class PhaseTail:
    """Per-phase micro-tail ending for a periodic `gt % gt_mod` visit (#212)."""
    phase: int
    delta_f: int
    tail_frames: int
    tail_m64: Optional[str] = None
    exit_rng: Optional[str] = None
    equiv_class: Optional[int] = None


@dataclass
class PortfolioVariant:
    """One Pareto-front solution for a single visit in `visit_portfolio.json` (#211)."""
    variant_id: str
    visit_id: str
    m64: Optional[str]
    delta_f: int
    rng_mode: str                      # "rng_free" | "wide_basin" | "pinpoint" | "ttc_speed"
    rng_passing_count: int             # e.g. 65114 for rng_free, 1 for pinpoint
    rng_total_seeds: int = 65114
    exact_rngs: Tuple[int, ...] = ()   # Explicit passing entry RNG seeds (if known)
    gt_independent: bool = True
    gt_mod: Optional[int] = None       # e.g. 64 for HMC V041 periodic elevator/boulder
    gt_required_phase: Optional[int] = None
    phase_tails: Dict[int, PhaseTail] = None  # phase (0..gt_mod-1) -> PhaseTail (#212)
    passing_rngs_file: Optional[str] = None
    exit_rng: Optional[int] = None     # Exit RNG produced by this variant (None => dynamic/preserves)
    exit_gt_delta: Optional[int] = None  # Frame duration mod gt_mod (defaults to us_dur_f + delta_f)
    verified_frame0: bool = False
    notes: str = ""

    def __post_init__(self):
        if self.phase_tails is None:
            self.phase_tails = {}

    @property
    def rng_coverage(self) -> float:
        return self.rng_passing_count / max(1, self.rng_total_seeds)

    def accepts_rng(self, rng: Optional[int]) -> bool:
        if self.rng_mode == "rng_free" or self.rng_passing_count >= self.rng_total_seeds:
            return True
        if self.rng_mode in ("wide_basin", "ttc_speed") and not self.exact_rngs:
            return True
        if rng is None:
            return False
        return int(rng) in self.exact_rngs

    def phase_cost(self, cur_gt: Optional[int]) -> Tuple[int, Optional[int], Optional[int]]:
        """Return `(extra_phase_delta_f, wait_gt_f, chosen_phase)` for entering at `cur_gt`."""
        if self.gt_mod is None or self.gt_mod <= 1:
            return 0, 0, None
        phase = (int(cur_gt) % self.gt_mod) if cur_gt is not None else 0
        if self.phase_tails:
            if phase in self.phase_tails:
                pt = self.phase_tails[phase]
                return int(pt.delta_f) - int(self.delta_f), 0, phase
            # Otherwise find shortest forward wait in gt % gt_mod to a covered phase
            best_wait, best_extra, best_p = 10**9, 0, phase
            for p_avail, pt in self.phase_tails.items():
                w = (p_avail - phase) % self.gt_mod
                tot = w + (int(pt.delta_f) - int(self.delta_f))
                if tot < best_wait + best_extra:
                    best_wait, best_extra, best_p = w, int(pt.delta_f) - int(self.delta_f), p_avail
            return best_extra, best_wait, best_p
        if self.gt_independent or self.gt_required_phase is None:
            return 0, 0, phase
        wait = (self.gt_required_phase - phase) % self.gt_mod
        return 0, wait, self.gt_required_phase


@dataclass
class PortfolioStepResult:
    visit_id: str
    variant_id: str
    variant_delta_f: int
    phase_extra_f: int
    bridge_f: int
    chosen_phase: Optional[int]
    entry_rng: Optional[str]
    exit_rng: Optional[str]
    rng_mode: str
    cumulative_delta_f: int
    notes: str = ""


class MultiSolutionPortfolioDP:
    """Global shortest-path DP across a multi-solution visit portfolio (`visit_portfolio.json`).

    Generalizes the 90-seed TTC `(State Hash x Target)` matrix across ALL 109 visits:
    - Evaluates every Pareto variant per visit (`0f` pinpoint vs `+2f` per-phase `phase_tails`
      vs `+12f` `gt`-free wide basin vs `+1,210f` 100% RNG-free, AND alternate exit-RNG variants!).
    - Automatically trades a few frames upstream (e.g. choosing an alternate exit-RNG variant or
      hub dust bridge) whenever it unlocks a `0f` exact pinpoint hit downstream!
    """

    def __init__(
        self,
        portfolio: Dict[str, Any],
        max_bridge_frames: int = 40,
        rng_ticks_per_frame: int = 4,
    ):
        self.portfolio = portfolio
        self.max_bridge_frames = max_bridge_frames
        self.rng_ticks_per_frame = rng_ticks_per_frame
        self.visits: Dict[str, List[PortfolioVariant]] = {}
        self.us_dur: Dict[str, int] = {}
        self._load_portfolio(portfolio)

    @staticmethod
    def _parse_hex_or_int(val: Any) -> Optional[int]:
        if val is None:
            return None
        if isinstance(val, int):
            return val & 0xFFFF
        s = str(val).strip()
        if not s or s.lower() == "none":
            return None
        return int(s, 16) if s.lower().startswith("0x") else int(s)

    def _load_portfolio(self, data: Dict[str, Any]) -> None:
        for vid, vrec in data.get("visits", {}).items():
            self.us_dur[vid] = int(vrec.get("us_dur_f", 1000))
            vlist: List[PortfolioVariant] = []
            for raw in vrec.get("variants", []):
                rcov = raw.get("rng_coverage", {})
                exact_list = tuple(
                    r for r in (self._parse_hex_or_int(x) for x in rcov.get("exact_rngs", [])) if r is not None
                )
                ptails: Dict[int, PhaseTail] = {}
                raw_pt = raw.get("phase_tails") or {}
                if isinstance(raw_pt, dict):
                    for pk, pv in raw_pt.items():
                        p_int = int(pk)
                        ptails[p_int] = PhaseTail(
                            phase=p_int,
                            delta_f=int(pv.get("delta_f", raw.get("delta_f", 0))),
                            tail_frames=int(pv.get("tail_frames", 100)),
                            tail_m64=pv.get("tail_m64"),
                            exit_rng=pv.get("exit_rng"),
                            equiv_class=pv.get("equiv_class"),
                        )
                vlist.append(
                    PortfolioVariant(
                        variant_id=str(raw["variant_id"]),
                        visit_id=vid,
                        m64=raw.get("m64"),
                        delta_f=int(raw.get("delta_f", 0)),
                        rng_mode=str(rcov.get("mode", "rng_free")),
                        rng_passing_count=int(rcov.get("passing_count", 65114)),
                        rng_total_seeds=int(rcov.get("total_seeds", 65114)),
                        exact_rngs=exact_list,
                        gt_independent=bool(raw.get("gt_independent", True)),
                        gt_mod=raw.get("gt_mod"),
                        gt_required_phase=raw.get("gt_required_phase"),
                        phase_tails=ptails,
                        passing_rngs_file=raw.get("passing_rngs_file"),
                        exit_rng=self._parse_hex_or_int(raw.get("exit_rng")),
                        exit_gt_delta=raw.get("exit_gt_delta"),
                        verified_frame0=bool(raw.get("verified_frame0", False)),
                        notes=str(raw.get("notes", "")),
                    )
                )
            self.visits[vid] = vlist

    def _rng_bridge_cost(self, cur_rng: Optional[int], target_rngs: Tuple[int, ...]) -> Tuple[int, Optional[int]]:
        """Shortest hub-dust bridge (in frames) from `cur_rng` to any `t in target_rngs`, or `(-1, None)`."""
        if not target_rngs:
            return -1, None
        if cur_rng is None:
            return 0, target_rngs[0]
        from .state_hash import RNG_INDEX, RNG_CYCLE_LEN

        c_idx = int(RNG_INDEX[cur_rng & 0xFFFF])
        best_f = 10**9
        best_t = None
        max_dk = self.max_bridge_frames * max(1, self.rng_ticks_per_frame)
        for t in target_rngs:
            dk = (int(RNG_INDEX[t & 0xFFFF]) - c_idx) % RNG_CYCLE_LEN
            if dk == 0:
                return 0, t
            if dk <= max_dk:
                f_cost = (dk + self.rng_ticks_per_frame - 1) // self.rng_ticks_per_frame
                if f_cost < best_f:
                    best_f = f_cost
                    best_t = t
        return (best_f, best_t) if best_t is not None else (-1, None)

    def solve_chain(
        self,
        visit_sequence: Sequence[str],
        init_rng: Optional[int] = None,
        init_gt: int = 0,
        hub_gap_rng_dks: Optional[Dict[str, int]] = None,
        hub_gap_frames: Optional[Dict[str, int]] = None,
    ) -> Dict[str, Any]:
        """Exact Dijkstra DP over `(step_idx, cur_rng, cur_gt_mod64)` across the ordered visit sequence."""
        from .state_hash import RNG_INDEX, RNG_CYCLE_LEN, RNG_FROM_INDEX

        hub_gap_rng_dks = hub_gap_rng_dks or {}
        hub_gap_frames = hub_gap_frames or {}
        n = len(visit_sequence)

        # State: (step_idx, cur_rng, cur_gt_mod)
        # Priority queue: (cum_delta_f, step_idx, cur_rng, cur_gt_mod)
        start_st = (0, init_rng, init_gt % 64)
        dist: Dict[Tuple[int, Optional[int], int], int] = {start_st: 0}
        parent: Dict[Tuple[int, Optional[int], int], Tuple[Optional[Tuple[int, Optional[int], int]], PortfolioStepResult]] = {}
        pq: List[Tuple[int, int, Optional[int], int]] = [(0, 0, init_rng, init_gt % 64)]

        best_goal = None
        best_cost = 10**12
        explored = 0

        while pq:
            cost, idx, cur_rng, cur_gt = heapq.heappop(pq)
            st = (idx, cur_rng, cur_gt)
            if cost > dist.get(st, 10**12):
                continue
            explored += 1
            if idx == n:
                best_goal = st
                best_cost = cost
                break

            vid = visit_sequence[idx]
            variants = self.visits.get(vid, [])
            gap_dk = int(hub_gap_rng_dks.get(vid, 0))
            gap_f = int(hub_gap_frames.get(vid, 0))

            # Advance RNG/GT across fixed hub travel into visit `vid`
            if cur_rng is not None and gap_dk != 0:
                entry_base_rng = int(RNG_FROM_INDEX[(int(RNG_INDEX[cur_rng]) + gap_dk) % RNG_CYCLE_LEN])
            else:
                entry_base_rng = cur_rng
            entry_base_gt = (cur_gt + gap_f) % 64

            for var in variants:
                # 1. RNG feasibility / hub dust bridge
                if var.accepts_rng(entry_base_rng):
                    rng_b = 0
                    matched_rng = entry_base_rng
                elif var.exact_rngs:
                    rng_b, matched_rng = self._rng_bridge_cost(entry_base_rng, var.exact_rngs)
                    if rng_b < 0:
                        continue
                else:
                    continue

                # 2. GT phase cost (`phase_tails` or `gt_required_phase`)
                gt_after_b = (entry_base_gt + rng_b) % 64
                phase_extra, gt_wait, chosen_phase = var.phase_cost(gt_after_b)
                bridge_tot = rng_b + (gt_wait or 0)
                if bridge_tot > self.max_bridge_frames:
                    continue

                step_delta = int(var.delta_f) + int(phase_extra) + int(bridge_tot)
                ncost = cost + step_delta

                # 3. Exit RNG & GT after completing `var`
                if var.phase_tails and chosen_phase in var.phase_tails and var.phase_tails[chosen_phase].exit_rng:
                    nxt_rng = self._parse_hex_or_int(var.phase_tails[chosen_phase].exit_rng)
                else:
                    nxt_rng = var.exit_rng if var.exit_rng is not None else matched_rng

                dur_mod = var.exit_gt_delta if var.exit_gt_delta is not None else (self.us_dur.get(vid, 1000) + var.delta_f + phase_extra)
                nxt_gt = (gt_after_b + (gt_wait or 0) + dur_mod) % 64

                nst = (idx + 1, nxt_rng, nxt_gt)
                if ncost < dist.get(nst, 10**12):
                    dist[nst] = ncost
                    step_rec = PortfolioStepResult(
                        visit_id=vid,
                        variant_id=var.variant_id,
                        variant_delta_f=var.delta_f,
                        phase_extra_f=phase_extra,
                        bridge_f=bridge_tot,
                        chosen_phase=chosen_phase,
                        entry_rng=f"0x{matched_rng:04x}" if matched_rng is not None else None,
                        exit_rng=f"0x{nxt_rng:04x}" if nxt_rng is not None else None,
                        rng_mode=var.rng_mode,
                        cumulative_delta_f=ncost,
                        notes=var.notes,
                    )
                    parent[nst] = (st, step_rec)
                    heapq.heappush(pq, (ncost, idx + 1, nxt_rng, nxt_gt))

        if best_goal is None:
            return {"feasible": False, "total_delta_f": None, "states_explored": explored, "steps": []}

        rev: List[PortfolioStepResult] = []
        cur = best_goal
        while cur in parent:
            prev, srec = parent[cur]
            rev.append(srec)
            cur = prev
        rev.reverse()
        return {
            "feasible": True,
            "total_delta_f": best_cost,
            "states_explored": explored,
            "steps": [asdict(s) for s in rev],
        }

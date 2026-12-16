//! Search settings in one place. Search PARAMETERS come from typed CLI flags
//! (`run::Args` -> `run::config_from_args`), never from `OSS_*` env vars: env
//! vars silently swallow typos, leak across shells and hide from `--help`.
//! Only host/container settings stay env ([`ENV_KEEP`], plus `RAYON_NUM_THREADS`,
//! `VENTURI_ALLOW_STALE`, `SM64_ROM`); [`env_warnings`] flags everything else.
//! obrrt2's own GA knobs (`OBRRT_GA_SCALE`, `OBRRT_GA_NEW`, `OBRRT_PINK`,
//! `OBRRT_GA_BUDGET`) are still read as the sibling crates read them.

use crate::archive::Entry;
use obrrt_search::ga::{Fitness, GaParams};
use obrrt_core::noise::Variant;

/// Exact arrival filter attached to any `--trial-goal` with `&rng=` and/or
/// `&gt64=` suffixes (e.g. `zone:4.2&rng=0xba8d`, `stars:30@4.2&rng=0xba8d,0x3f3e`,
/// `entry:10.2&rng=0x3f3e&gt64=41`, `stars:92@10.2&gt64=41,43`; suffixes compose
/// in either order).
///
/// * `&rng=`: hex `u16` seeds (the `0x` prefix is optional), up to
///   [`RngReqs::CAP`] distinct ones (v103: 16, enough for every odd-parity
///   census lane in one run). An EMPTY seed list allows every seed.
/// * `&gt64=`: decimal `gGlobalTimer % 64` residues (`0..=63`), stored as a
///   `u64` bitmask (bit `r` = residue `r` allowed). Mask `0` = unfiltered.
///
/// Goals without suffixes behave exactly as before.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct RngReqs {
    vals: [u16; Self::CAP],
    len: u8,
    gt64: u64,
}

impl RngReqs {
    /// Maximum distinct seeds one `&rng=` suffix may list.
    pub const CAP: usize = 16;
    pub const NONE: RngReqs = RngReqs { vals: [0; Self::CAP], len: 0, gt64: 0 };

    /// True when no `&rng=` SEED is listed (the `&gt64=` mask is separate:
    /// see [`RngReqs::gt64_mask`]).
    pub fn is_empty(&self) -> bool {
        self.len == 0
    }

    /// `gGlobalTimer % 64` residue bitmask from `&gt64=` (`0`: unfiltered).
    pub fn gt64_mask(&self) -> u64 {
        self.gt64
    }

    /// The `&gt64=` predicate on a `gGlobalTimer & 63` phase (mask `0` allows all).
    pub fn allows_gt(&self, gt_mod64: u8) -> bool {
        self.gt64 == 0 || (self.gt64 >> (gt_mod64 & 63)) & 1 == 1
    }

    /// Full arrival predicate: the `&rng=` seed AND the `&gt64=` phase.
    pub fn allows_arrival(&self, rng: u16, gt_mod64: u8) -> bool {
        self.allows(rng) && self.allows_gt(gt_mod64)
    }

    /// `41` or `41,43` (decimal residues `0..=63`, duplicates collapsed) -> bitmask.
    fn parse_gt64(s: &str) -> anyhow::Result<u64> {
        let mut mask = 0u64;
        for part in s.split(',') {
            let p = part.trim();
            anyhow::ensure!(!p.is_empty(), "--trial-goal &gt64=: empty residue in {s:?}");
            let r: u8 = p
                .parse()
                .map_err(|_| anyhow::anyhow!("--trial-goal &gt64=: invalid residue {p:?} (expected 0..=63)"))?;
            anyhow::ensure!(r < 64, "--trial-goal &gt64=: residue {r} out of range 0..=63");
            mask |= 1u64 << r;
        }
        Ok(mask)
    }

    /// Strict membership: false for an empty filter.
    pub fn contains(&self, rng: u16) -> bool {
        self.vals[..self.len as usize].contains(&rng)
    }

    /// The goal predicate: an empty filter allows every seed.
    pub fn allows(&self, rng: u16) -> bool {
        self.is_empty() || self.contains(rng)
    }

    pub fn values(&self) -> &[u16] {
        &self.vals[..self.len as usize]
    }

    /// `0xba8d` or `0xba8d,0x3f3e` (hex, `0x` optional, duplicates collapsed).
    fn parse(s: &str) -> anyhow::Result<RngReqs> {
        let mut out = RngReqs::NONE;
        for part in s.split(',') {
            let p = part.trim();
            anyhow::ensure!(!p.is_empty(), "--trial-goal &rng=: empty seed in {s:?}");
            let digits = p.strip_prefix("0x").or_else(|| p.strip_prefix("0X")).unwrap_or(p);
            let v = u16::from_str_radix(digits, 16)
                .map_err(|_| anyhow::anyhow!("--trial-goal &rng=: invalid u16 hex seed {p:?}"))?;
            if out.contains(v) {
                continue;
            }
            anyhow::ensure!(
                (out.len as usize) < RngReqs::CAP,
                "--trial-goal &rng=: at most {} seeds, got {s:?}",
                RngReqs::CAP
            );
            out.vals[out.len as usize] = v;
            out.len += 1;
        }
        Ok(out)
    }
}

/// Optional Branch-and-Bound time-trial goal (`--trial-goal`):
/// once any rollout hits this goal at frame `F`, `trial_cap` tightens to `F`
/// and every subsequent rollout is pruned at `frames >= trial_cap` while all
/// workers hammer `[trial_from .. trial_cap)` to drive `F` as low as possible!
///
/// Every goal also carries an optional exact-RNG filter (`rng`, from an
/// `&rng=0x....` suffix): when non-empty the goal is only met on a frame whose
/// `st.rng_seed` is one of the listed seeds.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrialGoal {
    Stars { n: i16, zone: Option<(u16, u8)>, req_stars: [u8; 26], rng: RngReqs },
    Keys { n: u8, zone: Option<(u16, u8)>, rng: RngReqs },
    /// `coins:N[..M][@L.A][+box:x0,y0,z0,x1,y1,z1][+keep:SLOT[:0xBHV]]`:
    /// the in-level coin counter (`st.coins`) reaches `N` (and with `..M` is
    /// at most `M`: `coins:95..95` is exactly 95, so a count that overshoots
    /// the one a later pickup needs is not a goal; optionally while in
    /// zone `L.A` and not busy, inside the inclusive order-free box, and without
    /// consuming/despawning object pool slot `SLOT` [with optional low-24-bit
    /// behavior pointer `BHV`] at or after `--trial-from`).
    Coins { n: i16, max: i16, zone: Option<(u16, u8)>, bbox: Option<[i16; 6]>, keep_obj: Option<(u16, Option<u32>)>, rng: RngReqs },
    /// `dialog[@L.A][+coins:LO..HI][+box:x0,y0,z0,x1,y1,z1][+keep:SLOT[:0xBHV]][+near:SLOT:R]`:
    /// Mario enters `ACT_READING_NPC_DIALOG` (`0x2000_1306`, even though busy)
    /// in optional zone `L.A`, with `st.coins` in `[min_coins..=max_coins]`,
    /// optional bounding box, optional live object guard (`+keep:`), and
    /// optional 3D distance check (`dist(Mario, obj[SLOT]) <= R`) at dialog entry.
    Dialog {
        zone: Option<(u16, u8)>,
        min_coins: i16,
        max_coins: i16,
        bbox: Option<[i16; 6]>,
        keep_obj: Option<(u16, Option<u32>)>,
        near_obj: Option<(u16, u16)>,
        rng: RngReqs,
    },
    Zone { level: u16, area: u8, rng: RngReqs },
    /// `entry:L.A[&rng=0xXXXX]`: the FIRST frame Mario is in zone `L.A`
    /// (after `--trial-from`), regardless of the busy/controllable flag.  This
    /// is the arrival-aware course-entry goal: it matches the exact warp/paint
    /// entry frame (e.g. L4A2 cage fade, L10A2 SL warp) whose RNG is frozen at
    /// the course-entry seed, whereas `zone:L.A` deliberately waits for a
    /// controllable frame inside `L.A`.
    Entry { level: u16, area: u8, rng: RngReqs },
    DddSub { rng: RngReqs },
    GrandStar { rng: RngReqs },
    Ending { rng: RngReqs },
    Credits { rng: RngReqs },
}

fn parse_course_idx(s: &str) -> anyhow::Result<usize> {
    match s.to_ascii_uppercase().as_str() {
        "BOB" => Ok(0),
        "WF" => Ok(1),
        "JRB" => Ok(2),
        "CCM" => Ok(3),
        "BBH" => Ok(4),
        "HMC" => Ok(5),
        "LLL" => Ok(6),
        "SSL" => Ok(7),
        "DDD" => Ok(8),
        "SL" => Ok(9),
        "WDW" => Ok(10),
        "TTM" => Ok(11),
        "THI" => Ok(12),
        "TTC" => Ok(13),
        "RR" => Ok(14),
        "BITDW" => Ok(15),
        "BITFS" => Ok(16),
        "BITS" => Ok(17),
        "PSS" => Ok(18),
        "COTMC" => Ok(19),
        "TOTWC" => Ok(20),
        "VCUTM" => Ok(21),
        "WMOTR" => Ok(22),
        "SA" => Ok(23),
        "CAKE" => Ok(24),
        "CASTLE" => Ok(25),
        _ => {
            // Numeric course IDs follow SM64's gCurrCourseNum convention:
            // 0 = CASTLE secret stars (index 25), 1..=25 = 1-based courses (1=BOB, ..., 14=TTC, ..., 19=PSS -> course_stars[18], 25=CAKE -> course_stars[24]).
            let course: usize = s.parse().map_err(|_| anyhow::anyhow!("unknown course '{s}'"))?;
            anyhow::ensure!(course <= 25, "course number {course} out of range 0..=25");
            Ok(if course == 0 { 25 } else { course - 1 })
        }
    }
}

fn parse_star_mask(s: &str) -> anyhow::Result<u8> {
    if let Some(hex) = s.strip_prefix("0x").or_else(|| s.strip_prefix("0X")) {
        let mask = u8::from_str_radix(hex, 16)
            .map_err(|_| anyhow::anyhow!("invalid hex star mask '{s}'"))?;
        anyhow::ensure!(mask != 0, "hex star mask '{s}' must be non-zero");
        Ok(mask)
    } else {
        let star: u8 = s.parse().map_err(|_| anyhow::anyhow!("invalid star number '{s}'"))?;
        anyhow::ensure!((1..=7).contains(&star), "star number must be 1..=7, got {star}");
        Ok(1u8 << (star - 1))
    }
}

impl TrialGoal {
    pub fn parse(s: &str) -> anyhow::Result<TrialGoal> {
        let parse_zone = |z: &str| -> anyhow::Result<(u16, u8)> {
            let (l, a) = z.split_once('.').ok_or_else(|| anyhow::anyhow!("zone needs L.A, got {z}"))?;
            Ok((l.parse()?, a.parse()?))
        };
        // Optional exact arrival filter suffixes on ANY goal, in either order:
        // `...&rng=0xba8d[,0x3f3e]` and/or `...&gt64=41[,43]`.
        let (s, rng) = match s.split_once('&') {
            Some((base, filters)) => {
                let mut rng = RngReqs::NONE;
                let (mut seen_rng, mut seen_gt) = (false, false);
                for f in filters.split('&') {
                    if let Some(list) = f.strip_prefix("rng=") {
                        anyhow::ensure!(!seen_rng, "--trial-goal: duplicate &rng= in {s:?}");
                        seen_rng = true;
                        let parsed = RngReqs::parse(list)?;
                        rng.vals = parsed.vals;
                        rng.len = parsed.len;
                    } else if let Some(list) = f.strip_prefix("gt64=") {
                        anyhow::ensure!(!seen_gt, "--trial-goal: duplicate &gt64= in {s:?}");
                        seen_gt = true;
                        rng.gt64 = RngReqs::parse_gt64(list)?;
                    } else {
                        anyhow::bail!("--trial-goal: unknown filter &{f} in {s:?} (expected &rng=0xXXXX[,..] or &gt64=NN[,..])");
                    }
                }
                (base, rng)
            }
            None => (s, RngReqs::NONE),
        };
        if s == "ddd" {
            return Ok(TrialGoal::DddSub { rng });
        }
        if s == "grandstar" || s == "grand-star" {
            return Ok(TrialGoal::GrandStar { rng });
        }
        if s == "ending" {
            return Ok(TrialGoal::Ending { rng });
        }
        if s == "credits" {
            return Ok(TrialGoal::Credits { rng });
        }
        if let Some(rest) = s.strip_prefix("stars:") {
            let mut parts = rest.split('+');
            let head = parts.next().unwrap_or("");
            let (n, zone) = match head.split_once('@') {
                Some((ns, zs)) => (ns.parse()?, Some(parse_zone(zs)?)),
                None => (head.parse()?, None),
            };
            let mut req_stars = [0u8; 26];
            for spec in parts {
                let (course_s, bit_s) = spec.split_once(':').ok_or_else(|| {
                    anyhow::anyhow!("star filter needs COURSE:BIT, got '{spec}'")
                })?;
                let ci = parse_course_idx(course_s)?;
                let mask = parse_star_mask(bit_s)?;
                req_stars[ci] |= mask;
            }
            return Ok(TrialGoal::Stars { n, zone, req_stars, rng });
        }
        if let Some(rest) = s.strip_prefix("keys:") {
            let (n, zone) = match rest.split_once('@') {
                Some((ns, zs)) => (ns.parse()?, Some(parse_zone(zs)?)),
                None => (rest.parse()?, None),
            };
            return Ok(TrialGoal::Keys { n, zone, rng });
        }
        if let Some(rest) = s.strip_prefix("coins:") {
            let mut parts = rest.split('+');
            let head = parts.next().unwrap_or("");
            let mut bbox = None;
            let mut keep_obj = None;
            for mod_spec in parts {
                if let Some(b) = mod_spec.strip_prefix("box:") {
                    let v: Vec<i16> = b.split(',').map(|x| x.trim().parse::<i16>()).collect::<Result<_, _>>()?;
                    anyhow::ensure!(v.len() == 6, "coins goal +box: needs x0,y0,z0,x1,y1,z1, got '{b}'");
                    bbox = Some([v[0].min(v[3]), v[1].min(v[4]), v[2].min(v[5]), v[0].max(v[3]), v[1].max(v[4]), v[2].max(v[5])]);
                } else if let Some(k) = mod_spec.strip_prefix("keep:") {
                    let (slot_s, bhv) = match k.split_once(':') {
                        Some((ss, bs)) => {
                            let hex = bs.strip_prefix("0x").or_else(|| bs.strip_prefix("0X"))
                                .ok_or_else(|| anyhow::anyhow!("coins goal +keep: behavior must be 0x... hex, got '{bs}'"))?;
                            let b = u32::from_str_radix(hex, 16)
                                .map_err(|_| anyhow::anyhow!("coins goal +keep: invalid hex behavior '{bs}'"))?;
                            (ss, Some(b))
                        }
                        None => (k, None),
                    };
                    let slot: u16 = slot_s.parse()
                        .map_err(|_| anyhow::anyhow!("coins goal +keep: invalid object slot '{slot_s}'"))?;
                    anyhow::ensure!(
                        (slot as u32) < obrrt_core::layout::OBJECT_POOL_CAPACITY,
                        "coins goal +keep: object slot {slot} out of range 0..{}",
                        obrrt_core::layout::OBJECT_POOL_CAPACITY
                    );
                    keep_obj = Some((slot, bhv));
                } else {
                    anyhow::bail!("coins goal: unknown modifier '+{mod_spec}' (expected +box:... or +keep:SLOT[:0xBHV])");
                }
            }
            let (count, zone) = match head.split_once('@') {
                Some((ns, zs)) => (ns, Some(parse_zone(zs)?)),
                None => (head, None),
            };
            let (n, max): (i16, i16) = match count.split_once("..") {
                Some((lo, hi)) => (lo.parse()?, hi.parse()?),
                None => (count.parse()?, i16::MAX),
            };
            anyhow::ensure!(n <= max, "coins goal: empty range {n}..{max}");
            return Ok(TrialGoal::Coins { n, max, zone, bbox, keep_obj, rng });
        }
        if let Some(rest) = s.strip_prefix("dialog") {
            let mut parts = rest.split('+');
            let head = parts.next().unwrap_or("");
            let zone = if head.is_empty() {
                None
            } else if let Some(zs) = head.strip_prefix('@') {
                Some(parse_zone(zs)?)
            } else {
                anyhow::bail!("dialog goal: expected dialog[@L.A][+coins:LO..HI][+box:...][+keep:...], got '{s}'");
            };
            let mut min_coins = 0i16;
            let mut max_coins = i16::MAX;
            let mut bbox = None;
            let mut keep_obj = None;
            let mut near_obj = None;
            for mod_spec in parts {
                if let Some(cs) = mod_spec.strip_prefix("coins:") {
                    if let Some((lo_s, hi_s)) = cs.split_once("..") {
                        min_coins = lo_s.parse()?;
                        max_coins = hi_s.parse()?;
                    } else {
                        min_coins = cs.parse()?;
                    }
                    anyhow::ensure!(min_coins <= max_coins, "dialog goal +coins: min > max in '{cs}'");
                } else if let Some(b) = mod_spec.strip_prefix("box:") {
                    let v: Vec<i16> = b.split(',').map(|x| x.trim().parse::<i16>()).collect::<Result<_, _>>()?;
                    anyhow::ensure!(v.len() == 6, "dialog goal +box: needs x0,y0,z0,x1,y1,z1, got '{b}'");
                    bbox = Some([v[0].min(v[3]), v[1].min(v[4]), v[2].min(v[5]), v[0].max(v[3]), v[1].max(v[4]), v[2].max(v[5])]);
                } else if let Some(k) = mod_spec.strip_prefix("keep:") {
                    let (slot_s, bhv) = match k.split_once(':') {
                        Some((ss, bs)) => {
                            let hex = bs.strip_prefix("0x").or_else(|| bs.strip_prefix("0X"))
                                .ok_or_else(|| anyhow::anyhow!("dialog goal +keep: behavior must be 0x... hex, got '{bs}'"))?;
                            let b = u32::from_str_radix(hex, 16)
                                .map_err(|_| anyhow::anyhow!("dialog goal +keep: invalid hex behavior '{bs}'"))?;
                            (ss, Some(b))
                        }
                        None => (k, None),
                    };
                    let slot: u16 = slot_s.parse()
                        .map_err(|_| anyhow::anyhow!("dialog goal +keep: invalid object slot '{slot_s}'"))?;
                    anyhow::ensure!(
                        (slot as u32) < obrrt_core::layout::OBJECT_POOL_CAPACITY,
                        "dialog goal +keep: object slot {slot} out of range 0..{}",
                        obrrt_core::layout::OBJECT_POOL_CAPACITY
                    );
                    keep_obj = Some((slot, bhv));
                } else if let Some(ns) = mod_spec.strip_prefix("near:") {
                    let (slot_s, r_s) = ns.split_once(':')
                        .ok_or_else(|| anyhow::anyhow!("dialog goal +near: needs SLOT:RADIUS, got '{ns}'"))?;
                    let slot: u16 = slot_s.parse()
                        .map_err(|_| anyhow::anyhow!("dialog goal +near: invalid object slot '{slot_s}'"))?;
                    let radius: u16 = r_s.parse()
                        .map_err(|_| anyhow::anyhow!("dialog goal +near: invalid radius '{r_s}'"))?;
                    anyhow::ensure!(
                        (slot as u32) < obrrt_core::layout::OBJECT_POOL_CAPACITY,
                        "dialog goal +near: object slot {slot} out of range 0..{}",
                        obrrt_core::layout::OBJECT_POOL_CAPACITY
                    );
                    anyhow::ensure!(radius > 0, "dialog goal +near: radius must be > 0");
                    near_obj = Some((slot, radius));
                } else {
                    anyhow::bail!("dialog goal: unknown modifier '+{mod_spec}'");
                }
            }
            return Ok(TrialGoal::Dialog { zone, min_coins, max_coins, bbox, keep_obj, near_obj, rng });
        }
        if let Some(rest) = s.strip_prefix("entry:") {
            let (level, area) = parse_zone(rest)?;
            return Ok(TrialGoal::Entry { level, area, rng });
        }
        if let Some(rest) = s.strip_prefix("zone:") {
            let (level, area) = parse_zone(rest)?;
            return Ok(TrialGoal::Zone { level, area, rng });
        }
        anyhow::bail!("--trial-goal: expected stars:N[@L.A][+COURSE:BIT] | keys:K[@L.A] | coins:N[..M][@L.A][+box:...][+keep:SLOT[:0xBHV]] | dialog[@L.A][+coins:LO..HI][+box:...][+keep:SLOT[:0xBHV]][+near:SLOT:R] | zone:L.A | entry:L.A | ddd | grandstar | ending | credits, each optionally suffixed with &rng=0xXXXX[,0xYYYY] and/or &gt64=NN[,MM], got {s}")
    }

    /// Object pool slot (and optional behavior pointer) that must remain active
    /// on every frame at or after `--trial-from`.
    pub fn keep_obj(self) -> Option<(u16, Option<u32>)> {
        match self {
            TrialGoal::Coins { keep_obj, .. } | TrialGoal::Dialog { keep_obj, .. } => keep_obj,
            _ => None,
        }
    }

    /// Optional `(slot, max_radius)` proximity check required on dialog entry.
    pub fn near_obj(self) -> Option<(u16, u16)> {
        match self {
            TrialGoal::Dialog { near_obj, .. } => near_obj,
            _ => None,
        }
    }

    /// The exact-RNG filter attached by an `&rng=` suffix (empty: no filter).
    pub fn req_rngs(self) -> RngReqs {
        match self {
            TrialGoal::Stars { rng, .. }
            | TrialGoal::Keys { rng, .. }
            | TrialGoal::Coins { rng, .. }
            | TrialGoal::Dialog { rng, .. }
            | TrialGoal::Zone { rng, .. }
            | TrialGoal::Entry { rng, .. }
            | TrialGoal::DddSub { rng }
            | TrialGoal::GrandStar { rng }
            | TrialGoal::Ending { rng }
            | TrialGoal::Credits { rng } => rng,
        }
    }

    /// The search endpoint. Zoned goals ordinarily wait for a non-busy cell.
    /// The CLI also reports the first arrival before that gate.
    /// `rng` is the state's `rng_seed`: with a non-empty `&rng=` filter the goal
    /// is only met on a listed seed. `gt_mod64` is the cell's `gGlobalTimer & 63`
    /// (`Cell::gt_mod64`): with a non-zero `&gt64=` mask the goal is only met on
    /// a listed phase.
    #[allow(clippy::too_many_arguments)]
    pub fn met_cell(self, key: &[Entry], busy: bool, pos: [i16; 3], star_bits: &[u8; 26], coins: i16, rng: u16, gt_mod64: u8) -> bool {
        if !self.req_rngs().allows_arrival(rng, gt_mod64) {
            return false;
        }
        let (mut la, mut keys, mut stars, mut ddd) = (0i32, 0i32, 0i32, 0i32);
        for &(o, f, v) in key {
            if o == 0 {
                match f {
                    0 => la = v,
                    1 => keys = v,
                    2 => stars = v,
                    6 => ddd = v,
                    _ => {}
                }
            }
        }
        let (lv, ar) = ((la >> 8) as u16, (la & 0xFF) as u8);
        let is_peach_ending = crate::speed::is_peach_ending(lv, ar, busy, pos);
        let is_credits = lv == 25;
        match self {
            TrialGoal::Stars { n, zone, req_stars, .. } => {
                stars >= n as i32
                    && zone.is_none_or(|(zl, za)| {
                        lv == zl && ar == za && (!busy || (n >= 16 && is_peach_ending))
                    })
                    && req_stars.iter().enumerate().all(|(i, &req)| req == 0 || (star_bits[i] & req) == req)
            }
            TrialGoal::Keys { n, zone, .. } => {
                keys >= n as i32 && zone.is_none_or(|(zl, za)| lv == zl && ar == za && !busy)
            }
            TrialGoal::Coins { n, max, zone, bbox, .. } => {
                coins >= n
                    && coins <= max
                    && zone.is_none_or(|(zl, za)| lv == zl && ar == za && !busy)
                    && bbox.is_none_or(|b| (0..3).all(|i| pos[i] >= b[i] && pos[i] <= b[i + 3]))
            }
            TrialGoal::Dialog { zone, min_coins, max_coins, bbox, .. } => {
                key.contains(&(0, 250, 1))
                    && coins >= min_coins
                    && coins <= max_coins
                    && zone.is_none_or(|(zl, za)| lv == zl && ar == za)
                    && bbox.is_none_or(|b| (0..3).all(|i| pos[i] >= b[i] && pos[i] <= b[i + 3]))
            }
            TrialGoal::Zone { level, area, .. } => lv == level && ar == area && !busy,
            // Entry is arrival-aware: the exact course-entry frame (busy warp/fade
            // or the first controllable frame) where the entry RNG is visible.
            TrialGoal::Entry { level, area, .. } => lv == level && ar == area,
            TrialGoal::DddSub { .. } => ddd >= 1 && lv == 6 && ar == 3 && !busy,
            TrialGoal::GrandStar { .. } => {
                use objective_scattershot::objectives::progress::ROOT_GRAND_STAR;
                stars >= 120 && lv == 34 && ar == 1 && key.contains(&(0, ROOT_GRAND_STAR, 1))
            }
            TrialGoal::Ending { .. } => keys >= 1 && stars >= 16 && (is_peach_ending || is_credits),
            TrialGoal::Credits { .. } => keys >= 1 && stars >= 16 && is_credits,
        }
    }

    /// Direct live-state check used by unlimited freewheeling rollouts so they
    /// stop the exact frame `trial_goal` is satisfied instead of continuing
    /// past a short segment goal.
    pub fn met_state(self, st: &obrrt_core::St, busy: bool) -> bool {
        if !self.req_rngs().allows_arrival(st.rng_seed, (st.global_timer & 63) as u8) {
            return false;
        }
        let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
        let is_peach_ending = crate::speed::is_peach_ending(st.level, st.area, busy, pos);
        let is_credits = st.level == 25;
        match self {
            TrialGoal::Stars { n, zone, req_stars, .. } => {
                st.stars >= n
                    && zone.is_none_or(|(zl, za)| {
                        st.level == zl && st.area == za && (!busy || (n >= 16 && is_peach_ending))
                    })
                    && req_stars_satisfied(&req_stars, &st.collected())
            }
            TrialGoal::Keys { n, zone, .. } => {
                st.keys >= n && zone.is_none_or(|(zl, za)| st.level == zl && st.area == za && !busy)
            }
            TrialGoal::Coins { n, max, zone, bbox, .. } => {
                (st.coins as i16) >= n
                    && (st.coins as i16) <= max
                    && zone.is_none_or(|(zl, za)| st.level == zl && st.area == za && !busy)
                    && bbox.is_none_or(|b| (0..3).all(|i| pos[i] >= b[i] && pos[i] <= b[i + 3]))
            }
            TrialGoal::Dialog { zone, min_coins, max_coins, bbox, .. } => {
                st.action == obrrt_core::layout::ACT_READING_NPC_DIALOG
                    && (st.coins as i16) >= min_coins
                    && (st.coins as i16) <= max_coins
                    && zone.is_none_or(|(zl, za)| st.level == zl && st.area == za)
                    && bbox.is_none_or(|b| (0..3).all(|i| pos[i] >= b[i] && pos[i] <= b[i + 3]))
            }
            TrialGoal::Zone { level, area, .. } => st.level == level && st.area == area && !busy,
            // Entry is arrival-aware: the exact course-entry frame (busy warp/fade
            // or the first controllable frame) where the entry RNG is visible.
            TrialGoal::Entry { level, area, .. } => st.level == level && st.area == area,
            TrialGoal::DddSub { .. } => (st.course_stars[8] & 1) != 0 && st.level == 6 && st.area == 3 && !busy,
            TrialGoal::GrandStar { .. } => {
                st.stars >= 120
                    && st.level == 34
                    && st.area == 1
                    && st.action == obrrt_core::ACT_JUMBO_STAR_CUTSCENE
            }
            TrialGoal::Ending { .. } => st.keys >= 1 && st.stars >= 16 && (is_peach_ending || is_credits),
            TrialGoal::Credits { .. } => st.keys >= 1 && st.stars >= 16 && is_credits,
        }
    }

    /// Returns `Some(req_stars)` when this goal constrains specific course star bitmasks.
    pub fn required_star_bits(self) -> Option<[u8; 26]> {
        match self {
            TrialGoal::Stars { req_stars, .. } if req_stars.iter().any(|&b| b != 0) => Some(req_stars),
            _ => None,
        }
    }
}

/// v98: `--trial-goal stars:N+COURSE:7` hard prune. True iff the goal requires the
/// 100-coin star (bit `0x40`) of some main course `c` that `cur` still lacks AND
/// the branch has thrown that visit away, either by:
/// - collecting a NEW non-100c star of `c` (vs `start`) while `c:7` is unset
///   (e.g. touching `SL:S5` before `SL:100c` -> star-dance exit to the hub), or
/// - exiting course `c` (rollout started inside `c`, now in another course / the
///   castle hub `course == 0`) while `c:7` is unset.
///
/// 2-star visits stay legal: once `c:7` is set (`BOB:7` first) the later regular
/// star (`BOB:2`) is never pruned. Courses whose required mask lacks `0x40`
/// (`stars:61+JRB:1`) skip this 100c-specific check.
///
/// v99: only rollouts that both START and are observed inside the trial window
/// (`start.frame >= trial_from && cur.frame >= trial_from`) are pruned. A
/// `--load-m64`/`--speed-from` replay from the hub (or any prefix) legitimately
/// collects EARLIER regular stars of `c` (JP master: SL S1..S4 at f101.8k-104.0k
/// before `SL:100c` at f105.1k) before `trial_from`; gating on `cur` alone is not
/// enough because those bits would still read as "gained since a hub `start`".
///
/// v104 (`premature_course_exit`): also prunes leaving ANY course `c` the rollout
/// started in while a required REGULAR star bit of `c` is still missing and the
/// goal has no slack star left (`cur.stars + missing_required >= n`).
pub fn premature_course_exit(
    trial_goal: Option<TrialGoal>,
    trial_from: u32,
    start: &obrrt_core::St,
    cur: &obrrt_core::St,
) -> bool {
    if start.frame < trial_from || cur.frame < trial_from {
        return false;
    }
    // During a warp the castle level can already be live while the course
    // number still names the previous visit. Never archive that as in-course.
    let course = |st: &obrrt_core::St| if obrrt_core::is_hub_level(st.level) { 0 } else { st.course };
    let c = course(start);
    let e = course(cur);
    if let Some(TrialGoal::Coins { zone: Some((level, _)), .. }) = trial_goal {
        // A coin target belongs to one visit. Allow area changes within it,
        // and travel from the hub or a different course to the target.
        return c != e && c > 0 && c == obrrt_core::course_of_level(level.into());
    }
    let Some(TrialGoal::Stars { n, req_stars, .. }) = trial_goal else {
        return false;
    };
    let needs_100c = |c: i16| (1..=15).contains(&c) && req_stars[c as usize - 1] & 0x40 != 0 && !cur.has_star(c, 6);
    // 1. A new regular star of a course whose 100c is required and still missing.
    let star_course = [e, c].into_iter().find(|&c| needs_100c(c));
    if let Some(c) = star_course {
        let ci = c as usize - 1;
        let gained = cur.course_stars[ci] & !start.course_stars[ci] & 0x3F;
        if gained != 0 {
            return true;
        }
    }
    // 2. Left the required-100c course it started in (not a death: handled elsewhere).
    if needs_100c(c) && e != c {
        return true;
    }
    // 3. v104: left a course `c` it started in while ANY required regular star of
    //    `c` is still missing, and the goal has no star slack left to come back
    //    later (`cur.stars + missing_required >= n`: every remaining star must be a
    //    required one). Kills the `stars:95@6.2+SL:5+SL:7` leak where half the
    //    frontier pause-exited SL at 94* (SL:7 held, SL:5 missing) into WDW/TTM.
    //    The slack test keeps multi-visit courses legal (`stars:23+BOB:2+BOB:7`
    //    from an earlier BoB visit with 10+ stars still to collect elsewhere).
    if (1..=25).contains(&c) && e != c {
        let ci = c as usize - 1;
        let missing = req_stars[ci] & !cur.course_stars[ci];
        if missing != 0 {
            // Two pinned regular stars require separate visits even at zero
            // slack. Preserve the forced dance exit after the first one,
            // including a PressThrough that starts mid-dance. The no-exit
            // 100c star alone never grants this exception.
            let banked = req_stars[ci] & cur.course_stars[ci] & 0x3f;
            let forced_exit = banked & !start.course_stars[ci] != 0
                || (banked != 0 && matches!(start.action,
                    obrrt_core::layout::ACT_STAR_DANCE_EXIT | obrrt_core::layout::ACT_STAR_DANCE_WATER));
            if !forced_exit {
                let missing_total: i16 = (0..25)
                    .map(|i| (req_stars[i] & !cur.course_stars[i]).count_ones() as i16)
                    .sum();
                if cur.stars + missing_total >= n {
                    return true;
                }
            }
        }
    }
    // 4. v107: ENTERED a main course `c'` (1..=15) that holds none of the still
    //    missing required stars while the goal has no star slack left. With zero
    //    slack every remaining star must be a required one, so the detour is pure
    //    waste. Kills the `stars:94+SL:7` leak where hub-started rollouts exited SL
    //    (no `SL:7`) and freewheeled upstairs into TTC (`TTCLowerRng` 13,595 cells /
    //    0 hits, REPORT_v106_jp_m71f_native_sl100c_wr). Secret/Bowser courses
    //    (16..=25: cap switches, keys) are never pruned here.
    if (1..=15).contains(&e) && e != c {
        let missing_total: i16 = (0..25).map(|i| (req_stars[i] & !cur.course_stars[i]).count_ones() as i16).sum();
        let missing_here = req_stars[e as usize - 1] & !cur.course_stars[e as usize - 1];
        if missing_total > 0 && missing_here == 0 && cur.stars + missing_total >= n {
            return true;
        }
    }
    false
}

/// Pre-v104 name of [`premature_course_exit`] (kept for out-of-tree callers).
#[inline]
pub fn premature_100c_exit(
    trial_goal: Option<TrialGoal>,
    trial_from: u32,
    start: &obrrt_core::St,
    cur: &obrrt_core::St,
) -> bool {
    premature_course_exit(trial_goal, trial_from, start, cur)
}

/// True iff every non-zero bitmask in `req_stars` is set in `star_bits`.
#[inline]
pub fn req_stars_satisfied(req_stars: &[u8; 26], star_bits: &[u8; 26]) -> bool {
    req_stars.iter().enumerate().all(|(i, &req)| req == 0 || (star_bits[i] & req) == req)
}

/// Which states of a GA expansion are offered to the archive.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Harvest {
    /// Every state along the winner's committed inputs (what obrrt2 keeps as
    /// the attempt's segment, cut at its fitness maximum, plus the automatic
    /// tail through cutscenes).
    Winner,
    /// Those, and the end state of every rollout of the GA's last generation.
    Ends,
    /// Those, and every state along every last-generation rollout.
    All,
}

impl Harvest {
    pub fn name(self) -> &'static str {
        match self {
            Harvest::Winner => "winner",
            Harvest::Ends => "ends",
            Harvest::All => "all",
        }
    }

    pub fn parse(s: &str) -> anyhow::Result<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "winner" => Ok(Harvest::Winner),
            "ends" => Ok(Harvest::Ends),
            "all" => Ok(Harvest::All),
            other => anyhow::bail!("--harvest expects winner|ends|all, got {other:?}"),
        }
    }
}

/// The GA expansion's settings.
#[derive(Clone, Copy, Debug)]
pub struct GaConfig {
    /// GA share (0; `atlas_search`: 0.95): the share of expansions made by the GA; the rest are
    /// pellets as in objective-scattershot. Decided per batch (all of a
    /// batch's expansions are GA or none are), so the threads stay balanced: a
    /// GA expansion plays ~200x a pellet's frames.
    pub share: f64,
    /// by frames: `share` is the share of emulated frames instead
    /// (a GA batch whenever GA frames so far < share x all frames).
    pub by_frames: bool,
    /// winner|ends|all (winner).
    pub harvest: Harvest,
    /// (always on): weight objectives by `obj_weight` x their
    /// kind's success rate in this run, (successes + 1) / (expansions + 2),
    /// a success being an expansion that added or improved another cell.
    pub learn: bool,
    /// The GA's own parameters, as obrrt2 uses them.
    pub params: GaParams,
}

#[derive(Clone, Copy)]
pub struct Config {
    /// How the random inputs of a rollout correlate over time (pink by default).
    pub variant: Variant,
    /// A state gets a full save only when rebuilding it would replay more than
    /// this many frames from its nearest saved ancestor; the others are rebuilt
    /// by replaying inputs (the game is deterministic). Measured flat from 64 to
    /// 128; 128 uses half the memory of 64.
    pub replay_max: u32,
    /// Share of rollouts whose noise is fitted to the inputs that led to the
    /// source cell; the rest start fresh.
    pub fit_prob: f64,
    /// Frames of earlier inputs the noise is fitted to.
    pub fit_frames: usize,
    /// Candidates drawn per Thompson selection.
    pub candidates: usize,
    /// Two-level selection: a stage group first, then a cell in it.
    pub grouped: bool,
    /// frontier bias (0.0; `atlas_search`: 0.98): probability of biasing Stage & Bucket selection
    /// toward the leading frontier (highest `(keys, stars, stage_rank)` buckets)
    /// so long multi-star campaigns push forward instead of farming early levels.
    pub frontier_bias: f64,
    /// Rollout length range, in frames.
    pub min_len: usize,
    pub max_len: usize,
    pub ga: GaConfig,
    /// Speed mode's switches (`--corridor`, `--select route`, `--ga-target`,
    /// `--prop`, `--speed-from/-to`, `--speed-explore`; see `speed`).
    pub speed: crate::speed::SpeedConfig,
    /// `--trial-from <frame>`: only sample cells with `frames >= trial_from`.
    pub trial_from: u32,
    /// `--trial-goal <spec>`: Branch-and-Bound time-trial target.
    pub trial_goal: Option<TrialGoal>,
    /// A3C-style asynchronous worker streaming (no per-batch straggler
    /// barrier; coordinator merges & re-feeds each worker immediately).
    pub async_workers: bool,
    /// `--save-budget-mb <MB>`: save-state RAM cap (0 = unbounded).
    pub save_budget_mb: usize,
    /// `--forbid-buttons` / `--hold-buttons`: hard button constraints applied to every
    /// search-generated input (`noise`, `fitted`, `press_through`, `ga`, `Inverse::*`).
    pub buttons: obrrt_core::ButtonConstraints,
    /// Require both analog axes to be neutral on generated frames.
    pub forbid_stick: bool,
}

fn env<T: std::str::FromStr>(name: &str) -> Option<T> {
    obrrt_core::flags::var(name).ok().and_then(|s| s.parse().ok())
}

/// obrrt2's GA parameters: `Config::default` in search/src/engine.rs with
/// run/src/main.rs's environment switches (as run/src/goalbench.rs reads them).
pub fn obrrt2_ga_params() -> GaParams {
    let get = |k: &str| obrrt_core::flags::var(k).ok();
    GaParams {
        scale: env("OBRRT_GA_SCALE").unwrap_or(3.0),
        fitness: Fitness::Steps,
        new_ops: get("OBRRT_GA_NEW").is_none_or(|v| v == "1"),
        pink: env("OBRRT_PINK").unwrap_or(0.0),
        per_objective_budget: get("OBRRT_GA_BUDGET").is_some_and(|v| v == "1"),
    }
}

impl Config {
    #[inline]
    pub fn constrain(&self, mut pad: obrrt_core::GamePad) -> obrrt_core::GamePad {
        if self.forbid_stick {
            pad.stick_x = 0;
            pad.stick_y = 0;
        }
        self.buttons.apply(pad)
    }

    pub fn new(variant: Variant) -> Config {
        Config {
            variant,
            replay_max: 128,
            fit_prob: 0.75,
            fit_frames: 256,
            candidates: 256,
            grouped: true,
            frontier_bias: 0.0,
            min_len: 60,
            max_len: 200,
            ga: GaConfig { share: 0.0, by_frames: false, harvest: Harvest::Winner, learn: true, params: obrrt2_ga_params() },
            speed: crate::speed::SpeedConfig { ga_seed: true, ..Default::default() },
            trial_from: 0,
            trial_goal: None,
            async_workers: false,
            save_budget_mb: crate::archive::DEFAULT_SAVE_BUDGET_MB,
            buttons: obrrt_core::ButtonConstraints::default(),
            forbid_stick: false,
        }
    }

    /// `atlas_search`'s unified adaptive defaults (formerly forced through
    /// `OSS_GA=0.95 OSS_GA_BY=frames OSS_GA_HARVEST=winner OSS_FRONTIER=0.98
    /// OSS_ASYNC=1 OSS_CORRIDOR=0` env defaults). Search parameters are then
    /// overridden by typed CLI flags (see `run::config_from_args`), never by env.
    pub fn unified(variant: Variant) -> Config {
        let mut c = Config::new(variant);
        c.frontier_bias = 0.98;
        c.ga.share = 0.95;
        c.ga.by_frames = true;
        c.ga.harvest = Harvest::Ends;
        c.async_workers = true;
        c
    }
}

/// `--select route|registry|flat`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Select {
    /// Speedup samples along the loaded route.
    Route,
    /// The normal grouped Thompson selection (explicitly, so regime changes keep it).
    Registry,
    /// Ungrouped (flat) cell selection.
    Flat,
}

impl Select {
    pub fn parse(s: &str) -> anyhow::Result<Select> {
        match s {
            "route" => Ok(Select::Route),
            "registry" => Ok(Select::Registry),
            "flat" => Ok(Select::Flat),
            _ => anyhow::bail!("--select: route, registry or flat, not {s:?}"),
        }
    }
}

/// `--ga-target route|hybrid|registry`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GaTarget {
    Route,
    Hybrid,
    Registry,
}

impl GaTarget {
    pub fn parse(s: &str) -> anyhow::Result<GaTarget> {
        match s {
            "route" => Ok(GaTarget::Route),
            "hybrid" => Ok(GaTarget::Hybrid),
            "registry" => Ok(GaTarget::Registry),
            _ => anyhow::bail!("--ga-target: route, hybrid or registry, not {s:?}"),
        }
    }
}

/// Strict boolean: `1/true/yes/on` or `0/false/no/off` (case-insensitive);
/// anything else is an error (no more `v != "0"` turning `false` into true).
pub fn parse_bool(name: &str, v: &str) -> anyhow::Result<bool> {
    match v.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Ok(true),
        "0" | "false" | "no" | "off" => Ok(false),
        _ => anyhow::bail!("{name}: expected 1/true/yes/on or 0/false/no/off, not {v:?}"),
    }
}

/// Strict numeric/env read: `Ok(None)` when unset or empty, an error (never a
/// silent default) when set to something that does not parse.
pub fn env_parse<T: std::str::FromStr>(name: &str) -> anyhow::Result<Option<T>>
where
    T::Err: std::fmt::Display,
{
    match obrrt_core::flags::var(name) {
        Ok(v) if !v.trim().is_empty() => {
            v.trim().parse().map(Some).map_err(|e| anyhow::anyhow!("{name}={v:?}: {e}"))
        }
        _ => Ok(None),
    }
}

/// Strict boolean env read (see [`parse_bool`]); `Ok(None)` when unset or empty.
pub fn env_bool(name: &str) -> anyhow::Result<Option<bool>> {
    match obrrt_core::flags::var(name) {
        Ok(v) if !v.trim().is_empty() => parse_bool(name, &v).map(Some),
        _ => Ok(None),
    }
}

/// Environment variables `atlas_search` still honours (host/container settings).
pub const ENV_KEEP: &[&str] = &[
    "OSS_ROM",
    "OSS_GPU_SIDECAR",
    "OSS_GPU_N_TRAJ",
    "OSS_GPU_HORIZON",
    "OSS_GPU_TOP_K",
    "OSS_MATRIX_SECS_PER_CELL",
    "OSS_INSPECT_STRIDE",
    "OSS_ROOT",
    "OSS_RARE",
];

/// Deprecated parameter env vars still read for ONE cycle with a loud warning
/// (a CLI flag always wins): `(env, flag)`.
pub const ENV_DEPRECATED: &[(&str, &str)] = &[
    ("OSS_TRIAL_FROM", "--trial-from"),
    ("OSS_TRIAL_GOAL", "--trial-goal"),
    ("OSS_SPEED_FROM", "--speed-from"),
    ("OSS_SAVE_BUDGET_MB", "--save-budget-mb"),
];

/// Former parameter env vars that are now IGNORED (promoted to flags): `(env, flag)`.
pub const ENV_RETIRED: &[(&str, &str)] = &[
    ("OSS_SPEED_TO", "--speed-to"),
    ("OSS_CORRIDOR", "--corridor"),
    ("OSS_PROP", "--prop"),
    ("OSS_SPEED_EXPLORE", "--speed-explore"),
    ("OSS_SELECT", "--select"),
    ("OSS_GA_TARGET", "--ga-target"),
    ("OSS_ONLY_KINDS", "--only-kinds"),
    ("OSS_AUTO_SPEED", "--no-auto-speed"),
    ("OSS_MAX_SAVE_MB", "--max-save-mb"),
    ("OSS_GRID_ADD", "--grid-add"),
    ("OSS_PARAMS", "--params"),
    ("OSS_POLICY_SEED", "--policy-seed"),
    ("OBRRT_RNG_TARGETS", "--rng-targets"),
    ("OBRRT_SPEC", "--directives"),
];

/// Warnings for every `OSS_*` variable (plus the retired `OBRRT_*` ones above)
/// in `vars` that `atlas_search` will not use as the caller probably expects:
/// retired (ignored, use the flag) or unknown (a typo like `OSS_TRIAL_GOALS`, or a deleted knob). Pure, for tests.
pub fn env_warnings<I: IntoIterator<Item = (String, String)>>(vars: I) -> Vec<String> {
    let mut out = Vec::new();
    let mut keys: Vec<(String, String)> = vars.into_iter().collect();
    keys.sort();
    for (k, v) in keys {
        if ENV_DEPRECATED.iter().any(|(e, _)| *e == k) {
            // Reported (with whether it was used) by `run::config_from_args`.
            continue;
        } else if let Some((_, flag)) = ENV_RETIRED.iter().find(|(e, _)| *e == k) {
            out.push(format!("WARNING: {k}={v} is IGNORED (no longer read); pass {flag} instead"));
        } else if k.starts_with("OSS_") && !ENV_KEEP.contains(&k.as_str()) {
            out.push(format!(
                "WARNING: unknown env var {k}={v} is IGNORED (typo or removed knob). Search parameters are CLI flags: see atlas_search --help"
            ));
        }
    }
    out
}

#[cfg(test)]
mod v98_tests {
    use super::*;
    use obrrt_core::St;

    const SL: i16 = 10;

    fn at(course: i16, sl_bits: u8, stars: i16) -> St {
        let mut s = St { course, stars, ..Default::default() };
        s.course_stars[SL as usize - 1] = sl_bits;
        s
    }

    /// v98 Fix 2: `stars:94+SL:7` prunes a regular SL star (S5) or a course exit
    /// while SL:100c is unset, but allows SL:7 first then SL:5.
    #[test]
    fn premature_100c_exit_prunes_regular_star_before_100c() {
        let tg = Some(TrialGoal::parse("stars:94+SL:7").unwrap());
        let start = at(SL, 0x0F, 93); // SL S1..S4 held, no S5, no 100c
        // Collecting SL:5 (bit 0x10) while SL:7 (0x40) is unset: prune.
        assert!(premature_100c_exit(tg, 0, &start, &at(SL, 0x1F, 94)));
        // Exiting SL to the castle hub (course 0) without 100c: prune.
        assert!(premature_100c_exit(tg, 0, &start, &at(0, 0x0F, 93)));
        // Still in SL, just walking/collecting coins: fine.
        assert!(!premature_100c_exit(tg, 0, &start, &at(SL, 0x0F, 93)));
        // SL:7 first: fine, and SL:5 afterwards is fine too (2-star visit).
        assert!(!premature_100c_exit(tg, 0, &start, &at(SL, 0x4F, 94)));
        assert!(!premature_100c_exit(tg, 0, &start, &at(SL, 0x5F, 95)));
        assert!(!premature_100c_exit(tg, 0, &start, &at(0, 0x5F, 95)));
        // Rollout starting in the hub, entering SL later: a premature S5 still prunes.
        let hub = at(0, 0x0F, 93);
        assert!(premature_100c_exit(tg, 0, &hub, &at(SL, 0x1F, 94)));
        assert!(!premature_100c_exit(tg, 0, &hub, &at(SL, 0x0F, 93)));
        // Goals that don't require a 100c star never prune.
        let s5 = Some(TrialGoal::parse("stars:94+SL:5").unwrap());
        assert!(!premature_100c_exit(s5, 0, &start, &at(SL, 0x1F, 94)));
        assert!(!premature_100c_exit(s5, 0, &start, &at(0, 0x1F, 94)));
        assert!(!premature_100c_exit(Some(TrialGoal::parse("stars:94").unwrap()), 0, &start, &at(0, 0x1F, 94)));
        assert!(!premature_100c_exit(None, 0, &start, &at(0, 0x1F, 94)));
    }

    /// v107 case 4: a hub-started `stars:94+SL:7` rollout that wanders into TTC
    /// (or any main course without a missing required star) with zero slack is
    /// pruned; entering SL itself, secret courses, or detours with slack are not.
    #[test]
    fn v107_premature_exit_prunes_zero_slack_detour_into_other_course() {
        const TTC: i16 = 14;
        let tg = Some(TrialGoal::parse("stars:94+SL:7").unwrap());
        let hub = at(0, 0x0F, 93);
        assert!(premature_course_exit(tg, 0, &hub, &at(TTC, 0x0F, 93)), "TTC detour must prune");
        assert!(!premature_course_exit(tg, 0, &hub, &at(SL, 0x0F, 93)), "entering SL is the visit");
        assert!(!premature_course_exit(tg, 0, &hub, &at(0, 0x0F, 93)), "the hub is never pruned");
        assert!(!premature_course_exit(tg, 0, &hub, &at(20, 0x0F, 93)), "secret courses (cap switches) stay legal");
        // Slack left (stars:96 needs 2 more besides SL:7): detours stay legal.
        let slack = Some(TrialGoal::parse("stars:96+SL:7").unwrap());
        assert!(!premature_course_exit(slack, 0, &hub, &at(TTC, 0x0F, 93)));
        // Already inside TTC when the rollout started: case 4 only judges entries.
        assert!(!premature_course_exit(tg, 0, &at(TTC, 0x0F, 93), &at(TTC, 0x0F, 93)));
        // Before trial_from nothing is pruned.
        assert!(!premature_course_exit(tg, 1_000, &hub, &at(TTC, 0x0F, 93)));
        // Goal already met (SL:7 held): nothing missing, never pruned.
        assert!(!premature_course_exit(tg, 0, &at(0, 0x4F, 94), &at(TTC, 0x4F, 94)));
    }

    /// `stars:23+BOB:2+BOB:7`: BOB:7 then BOB:2 is legal, BOB:2 first is pruned.
    #[test]
    fn premature_100c_exit_two_star_visit() {
        let tg = Some(TrialGoal::parse("stars:23+BOB:2+BOB:7").unwrap());
        let mk = |course: i16, bits: u8| {
            let mut s = St { course, ..Default::default() };
            s.course_stars[0] = bits;
            s
        };
        let start = mk(1, 0x01);
        assert!(premature_100c_exit(tg, 0, &start, &mk(1, 0x03)));
        assert!(!premature_100c_exit(tg, 0, &start, &mk(1, 0x41)));
        assert!(!premature_100c_exit(tg, 0, &start, &mk(1, 0x43)));
        assert!(!premature_100c_exit(tg, 0, &start, &mk(0, 0x43)));
        // Another course's star is someone else's business.
        let mut other = mk(1, 0x01);
        other.course_stars[1] = 0x01;
        assert!(!premature_100c_exit(tg, 0, &start, &other));
    }

    /// v99 Fix 1: a `--load-m64` replay starting in the hub at f1579 that collects
    /// earlier regular SL stars (S1..S4) BEFORE `trial_from` must NOT be pruned;
    /// a regular star / exit at or after `trial_from` (rollout started inside the
    /// window) with `SL:7` unset still is.
    #[test]
    fn premature_100c_exit_gated_on_trial_from() {
        let tg = Some(TrialGoal::parse("stars:94+SL:7").unwrap());
        let trial_from = 104_084;
        let mk = |course: i16, sl_bits: u8, stars: i16, frame: u32| {
            let mut s = at(course, sl_bits, stars);
            s.frame = frame;
            s
        };
        // Replay prefix: hub start (89 stars, no SL bits) -> SL S1 at f101,800.
        let hub = mk(0, 0x00, 89, 1_579);
        assert!(!premature_100c_exit(tg, trial_from, &hub, &mk(SL, 0x01, 90, 101_800)));
        // ...S4 at f104,000 (still before trial_from): allowed.
        assert!(!premature_100c_exit(tg, trial_from, &hub, &mk(SL, 0x0F, 93, 104_000)));
        // Same hub-start replay continuing past trial_from: start is outside the
        // window, so the earlier S1..S4 bits must not read as "gained": allowed.
        assert!(!premature_100c_exit(tg, trial_from, &hub, &mk(SL, 0x0F, 93, 104_100)));
        // Rollout started at trial_from inside SL with S1..S4 held.
        let start = mk(SL, 0x0F, 93, trial_from);
        // S5 at/after trial_from with SL:7 unset: pruned.
        assert!(premature_100c_exit(tg, trial_from, &start, &mk(SL, 0x1F, 94, trial_from)));
        assert!(premature_100c_exit(tg, trial_from, &start, &mk(SL, 0x1F, 94, 104_500)));
        // Exit to the hub after trial_from without 100c: pruned.
        assert!(premature_100c_exit(tg, trial_from, &start, &mk(0, 0x0F, 93, 104_600)));
        // 100c first, then S5: fine.
        assert!(!premature_100c_exit(tg, trial_from, &start, &mk(SL, 0x4F, 94, 105_119)));
        assert!(!premature_100c_exit(tg, trial_from, &start, &mk(SL, 0x5F, 95, 105_400)));
        // Plain walking in SL past trial_from: fine.
        assert!(!premature_100c_exit(tg, trial_from, &start, &mk(SL, 0x0F, 93, 104_700)));
    }
}

#[cfg(test)]
mod v100_rng_goal_tests {
    use super::*;

    fn rngs(g: TrialGoal) -> Vec<u16> {
        g.req_rngs().values().to_vec()
    }

    #[test]
    fn rng_suffix_parses_on_any_goal_and_keeps_old_goals_identical() {
        // No suffix: empty filter (100% identical behaviour).
        assert!(TrialGoal::parse("zone:4.2").unwrap().req_rngs().is_empty());
        assert!(TrialGoal::parse("stars:30@4.2").unwrap().req_rngs().is_empty());
        assert!(TrialGoal::parse("grandstar").unwrap().req_rngs().is_empty());
        assert!(!TrialGoal::parse("zone:4.2").unwrap().req_rngs().contains(0xba8d));

        // Single hex seed.
        assert_eq!(rngs(TrialGoal::parse("zone:4.2&rng=0xba8d").unwrap()), vec![0xba8d]);
        // Multiple hex seeds, `0x` optional, duplicates collapsed.
        assert_eq!(
            rngs(TrialGoal::parse("stars:30@4.2&rng=0xba8d,0x3f3e").unwrap()),
            vec![0xba8d, 0x3f3e]
        );
        assert_eq!(rngs(TrialGoal::parse("zone:10.1&rng=ba8d,BA8D,0x3f3e").unwrap()), vec![0xba8d, 0x3f3e]);
        // Stars goal with a course bitmask keeps the mask and gains the filter.
        let g = TrialGoal::parse("stars:30@4.2+BBH:5&rng=0xba8d").unwrap();
        assert_eq!(rngs(g), vec![0xba8d]);
        assert_eq!(g.required_star_bits().unwrap()[4], 0x10);
        // Unit goals accept it too.
        assert_eq!(rngs(TrialGoal::parse("grandstar&rng=0x0001").unwrap()), vec![1]);

        // Malformed: empty list / empty seed / non-hex / too many seeds (17 > CAP 16).
        for bad in ["zone:4.2&rng=", "zone:4.2&rng=0x", "zone:4.2&rng=zz", "zone:4.2&rng=0x1,0x2,0x3,0x4,0x5,0x6,0x7,0x8,0x9,0xa,0xb,0xc,0xd,0xe,0xf,0x10,0x11"] {
            assert!(TrialGoal::parse(bad).is_err(), "{bad} should fail");
        }
    }

    #[test]
    fn rng_suffix_gates_met_cell_and_met_state() {
        let key: [(u16, u8, i32); 1] = [(0, 0, ((4u16 << 8) | 2) as i32)];
        let g = TrialGoal::parse("zone:4.2&rng=0xba8d,0x3f3e").unwrap();
        let z = [0u8; 26];
        // Wrong seed: the zone condition alone would hold, the filter rejects it.
        assert!(!g.met_cell(&key, false, [0; 3], &z, 0, 0x1f67, 0));
        // Both listed seeds pass.
        assert!(g.met_cell(&key, false, [0; 3], &z, 0, 0xba8d, 0));
        assert!(g.met_cell(&key, false, [0; 3], &z, 0, 0x3f3e, 0));
        // Without the suffix every seed passes.
        let plain = TrialGoal::parse("zone:4.2").unwrap();
        assert!(plain.met_cell(&key, false, [0; 3], &z, 0, 0x1f67, 0));

        // met_state reads st.rng_seed.
        let mut st = obrrt_core::St { level: 4, area: 2, rng_seed: 0x1f67, ..Default::default() };
        assert!(!g.met_state(&st, false));
        st.rng_seed = 0xba8d;
        assert!(g.met_state(&st, false));
        assert!(plain.met_state(&st, false));
        // rng filter does not bypass the ordinary zone check.
        st.level = 5;
        assert!(!g.met_state(&st, false));
    }
}

#[cfg(test)]
mod v101_entry_goal_tests {
    use super::*;

    fn rngs(g: TrialGoal) -> Vec<u16> {
        g.req_rngs().values().to_vec()
    }

    #[test]
    fn entry_goal_parses_and_carries_rng() {
        let g = TrialGoal::parse("entry:4.2&rng=0xba8d").unwrap();
        assert_eq!(rngs(g), vec![0xba8d]);
        assert!(matches!(g, TrialGoal::Entry { level: 4, area: 2, .. }));
        // No suffix: empty filter.
        let plain = TrialGoal::parse("entry:10.1").unwrap();
        assert!(plain.req_rngs().is_empty());
        assert!(matches!(plain, TrialGoal::Entry { level: 10, area: 1, .. }));
        // Malformed still rejected.
        for bad in ["entry:4.2&rng=", "entry:4.2&rng=zzzz", "entry:4.2&rng=0x1,0x2,0x3,0x4,0x5,0x6,0x7,0x8,0x9,0xa,0xb,0xc,0xd,0xe,0xf,0x10,0x11"] {
            assert!(TrialGoal::parse(bad).is_err(), "{bad} should fail");
        }
    }

    #[test]
    fn entry_goal_matches_busy_course_entry_frame_and_gates_rng() {
        // BBH cage entry: first L4A2 frame is a busy warp transition (play_mode 4),
        // RNG frozen at the entry seed. `zone:4.2` must NOT match while busy;
        // `entry:4.2` MUST match (arrival-aware), and &rng= must gate the seed.
        let key: [(u16, u8, i32); 1] = [(0, 0, ((4u16 << 8) | 2) as i32)];
        let z = [0u8; 26];
        let entry = TrialGoal::parse("entry:4.2&rng=0xba8d").unwrap();
        let zone = TrialGoal::parse("zone:4.2&rng=0xba8d").unwrap();

        // Busy entry frame, wrong seed (0x1f67 is the incumbent, not the target).
        assert!(!entry.met_cell(&key, true, [0; 3], &z, 0, 0x1f67, 0));
        assert!(!zone.met_cell(&key, true, [0; 3], &z, 0, 0x1f67, 0));
        // Busy entry frame, target seed: entry matches, zone still waits for control.
        assert!(entry.met_cell(&key, true, [0; 3], &z, 0, 0xba8d, 0));
        assert!(!zone.met_cell(&key, true, [0; 3], &z, 0, 0xba8d, 0));
        // Once controllable, both match.
        assert!(entry.met_cell(&key, false, [0; 3], &z, 0, 0xba8d, 0));
        assert!(zone.met_cell(&key, false, [0; 3], &z, 0, 0xba8d, 0));

        // met_state mirrors met_cell on a live St.
        let mut st = obrrt_core::St { level: 4, area: 2, rng_seed: 0x1f67, ..Default::default() };
        assert!(!entry.met_state(&st, true));
        st.rng_seed = 0xba8d;
        assert!(entry.met_state(&st, true));
        assert!(!zone.met_state(&st, true)); // still busy
        assert!(zone.met_state(&st, false));

        // Wrong zone never matches.
        st.level = 4;
        st.area = 1;
        assert!(!entry.met_state(&st, true));
    }
}

#[cfg(test)]
mod v103_gt64_goal_tests {
    use super::*;

    fn bit(r: u8) -> u64 {
        1u64 << r
    }

    #[test]
    fn rng_reqs_cap_is_16_accepts_16_rejects_17() {
        assert_eq!(RngReqs::CAP, 16);
        let sixteen: Vec<String> = (1..=16).map(|i| format!("0x{i:x}")).collect();
        let g = TrialGoal::parse(&format!("entry:26.1&rng={}", sixteen.join(","))).unwrap();
        assert_eq!(g.req_rngs().values(), (1..=16u16).collect::<Vec<_>>().as_slice());
        let seventeen: Vec<String> = (1..=17).map(|i| format!("0x{i:x}")).collect();
        assert!(TrialGoal::parse(&format!("entry:26.1&rng={}", seventeen.join(","))).is_err());
        // Duplicates collapse before the cap is checked: 16 distinct + 1 repeat is fine.
        let with_dup = format!("entry:26.1&rng={},0x1", sixteen.join(","));
        assert_eq!(TrialGoal::parse(&with_dup).unwrap().req_rngs().values().len(), 16);
    }

    #[test]
    fn gt64_parses_on_any_goal_in_either_order() {
        // No suffix: unfiltered.
        assert_eq!(TrialGoal::parse("entry:10.2").unwrap().req_rngs().gt64_mask(), 0);
        assert_eq!(TrialGoal::parse("entry:10.2&rng=0x3f3e").unwrap().req_rngs().gt64_mask(), 0);

        let a = TrialGoal::parse("entry:10.2&rng=0x3f3e&gt64=41").unwrap();
        let b = TrialGoal::parse("entry:10.2&gt64=41&rng=0x3f3e").unwrap();
        assert_eq!(a, b);
        assert_eq!(a.req_rngs().values(), &[0x3f3e]);
        assert_eq!(a.req_rngs().gt64_mask(), bit(41));
        assert!(matches!(a, TrialGoal::Entry { level: 10, area: 2, .. }));

        let s = TrialGoal::parse("stars:92@10.2&gt64=41").unwrap();
        assert!(s.req_rngs().is_empty());
        assert_eq!(s.req_rngs().gt64_mask(), bit(41));
        assert!(matches!(s, TrialGoal::Stars { n: 92, zone: Some((10, 2)), .. }));

        // Multiple residues, edges 0 and 63, duplicates collapse.
        let m = TrialGoal::parse("stars:92@10.2+SL:7&gt64=0,63,41,41").unwrap();
        assert_eq!(m.req_rngs().gt64_mask(), bit(0) | bit(41) | bit(63));
        assert_eq!(m.required_star_bits().unwrap()[9], 0x40);

        // Unit goals accept it too.
        assert_eq!(TrialGoal::parse("grandstar&gt64=7").unwrap().req_rngs().gt64_mask(), bit(7));

        for bad in [
            "entry:10.2&gt64=",
            "entry:10.2&gt64=64",
            "entry:10.2&gt64=-1",
            "entry:10.2&gt64=0x29",
            "entry:10.2&gt64=41,",
            "entry:10.2&gt64=41&gt64=43",
            "entry:10.2&rng=0x1&rng=0x2",
            "entry:10.2&foo=1",
            "entry:10.2&",
        ] {
            assert!(TrialGoal::parse(bad).is_err(), "{bad} should fail");
        }
    }

    #[test]
    fn gt64_gates_met_cell_and_met_state() {
        let key: [(u16, u8, i32); 1] = [(0, 0, ((10u16 << 8) | 2) as i32)];
        let z = [0u8; 26];
        let g = TrialGoal::parse("entry:10.2&rng=0x3f3e&gt64=41,43").unwrap();
        // Right seed, wrong phase.
        assert!(!g.met_cell(&key, true, [0; 3], &z, 0, 0x3f3e, 40));
        // Right seed, both listed phases.
        assert!(g.met_cell(&key, true, [0; 3], &z, 0, 0x3f3e, 41));
        assert!(g.met_cell(&key, true, [0; 3], &z, 0, 0x3f3e, 43));
        // Right phase, wrong seed.
        assert!(!g.met_cell(&key, true, [0; 3], &z, 0, 0x7167, 41));
        // gt64 alone (no seed list) allows every seed on the right phase.
        let only_gt = TrialGoal::parse("entry:10.2&gt64=41").unwrap();
        assert!(only_gt.met_cell(&key, true, [0; 3], &z, 0, 0x7167, 41));
        assert!(!only_gt.met_cell(&key, true, [0; 3], &z, 0, 0x7167, 42));
        // No suffix: every phase.
        let plain = TrialGoal::parse("entry:10.2").unwrap();
        assert!((0..64).all(|p| plain.met_cell(&key, true, [0; 3], &z, 0, 0x7167, p)));

        // met_state reads `st.global_timer & 63` (full u32 timer, not just the residue).
        let mut st = obrrt_core::St { level: 10, area: 2, rng_seed: 0x3f3e, global_timer: 64 * 500 + 40, ..Default::default() };
        assert!(!g.met_state(&st, true));
        st.global_timer = 64 * 500 + 41;
        assert!(g.met_state(&st, true));
        st.global_timer = 64 * 900 + 43;
        assert!(g.met_state(&st, true));
        st.rng_seed = 0x7167;
        assert!(!g.met_state(&st, true));
        assert!(!only_gt.met_state(&st, true)); // phase 43, mask {41}
        st.global_timer = 64 * 7 + 41;
        assert!(only_gt.met_state(&st, true)); // any seed on phase 41
        // Filter never bypasses the ordinary zone check.
        st.level = 26;
        assert!(!only_gt.met_state(&st, true));
    }
}

#[cfg(test)]
mod v104_course_exit_tests {
    use super::*;
    use obrrt_core::St;

    const SL: i16 = 10;
    const TRIAL_FROM: u32 = 105_012;

    fn at(course: i16, sl_bits: u8, stars: i16, frame: u32) -> St {
        let mut s = St { course, stars, frame, ..Default::default() };
        s.course_stars[SL as usize - 1] = sl_bits;
        s
    }

    #[test]
    fn ttc_trial_exit_requires_the_pinned_star_even_during_warp() {
        let from = 124_024;
        let mut ttc = St { frame: from, level: 14, area: 1, course: 14, stars: 117, ..Default::default() };
        ttc.course_stars[13] = 0x6f;
        let hub = St { frame: from + 50, level: 6, area: 2, course: 0, ..ttc.clone() };
        for goal in ["stars:118+TTC:5", "stars:118@6.2+TTC:5"] {
            let tg = Some(TrialGoal::parse(goal).unwrap());
            assert!(premature_course_exit(tg, from, &ttc, &hub));
            assert!(premature_course_exit(tg, from, &ttc, &St { course: 14, ..hub.clone() }));
            let mut exit = St { stars: 118, ..hub.clone() };
            assert!(premature_course_exit(tg, from, &ttc, &exit));
            exit.course_stars[13] |= 0x10;
            assert!(!premature_course_exit(tg, from, &ttc, &exit));
            assert!(tg.unwrap().met_state(&exit, false));
            let entry = St { frame: from + 100, ..ttc.clone() };
            assert!(!premature_course_exit(tg, from, &hub, &entry));
        }
        for goal in ["stars:119+TTC:5", "stars:118+RR:1", "zone:6.2"] {
            assert!(!premature_course_exit(Some(TrialGoal::parse(goal).unwrap()), from, &ttc, &hub));
        }
    }

    #[test]
    fn two_regular_stars_allow_the_forced_exit_between_visits() {
        let tg = Some(TrialGoal::parse("stars:118+TTC:2+TTC:5").unwrap());
        let first = St { level: 14, course: 14, stars: 116, ..Default::default() };
        let mut second = St { stars: 117, ..first.clone() };
        second.course_stars[13] = 2;
        let hub = St { level: 6, course: 0, ..second.clone() };
        assert!(!premature_course_exit(tg, 0, &first, &hub));
        assert!(premature_course_exit(tg, 0, &second, &hub));
        second.action = obrrt_core::layout::ACT_STAR_DANCE_EXIT;
        assert!(!premature_course_exit(tg, 0, &second, &hub));
    }

    #[test]
    fn zoned_coins_preserve_the_visit_but_allow_other_areas_and_hub_entry() {
        let thi = St { level: 13, area: 1, course: 13, coins: 40, frame: 100, ..Default::default() };
        let cave = St { area: 3, frame: 110, ..thi.clone() };
        let hub = St { level: 6, area: 2, frame: 120, ..Default::default() };
        let tg = Some(TrialGoal::parse("coins:90@13.3").unwrap());
        assert!(premature_course_exit(tg, 100, &thi, &hub));
        assert!(!premature_course_exit(tg, 100, &thi, &cave));
        assert!(!premature_course_exit(tg, 100, &St { frame: 100, ..hub.clone() }, &cave));
        assert!(!premature_course_exit(tg, 101, &thi, &hub));
        assert!(!premature_course_exit(Some(TrialGoal::parse("coins:90").unwrap()), 100, &thi, &hub));
    }

    /// v104 Fix 1: `stars:95@6.2+SL:5+SL:7` from the 98c cell (93*, SL S1..S4).
    /// SL:7 then pause-exit to the hub/WDW without SL:5 is PRUNED; SL:7 then SL:5
    /// then the star-dance exit to L6A2 is ALLOWED.
    #[test]
    fn v104_sl7_then_exit_without_sl5_is_pruned() {
        let tg = Some(TrialGoal::parse("stars:95@6.2+SL:5+SL:7").unwrap());
        let start = at(SL, 0x0F, 93, TRIAL_FROM);
        // 100c collected (94*), still in SL: fine.
        assert!(!premature_course_exit(tg, TRIAL_FROM, &start, &at(SL, 0x4F, 94, 105_119)));
        // ...then pause-exit to the castle hub (course 0) without SL:5: pruned.
        assert!(premature_course_exit(tg, TRIAL_FROM, &start, &at(0, 0x4F, 94, 105_300)));
        // ...or straight into WDW (course 11): pruned.
        assert!(premature_course_exit(tg, TRIAL_FROM, &start, &at(11, 0x4F, 94, 105_400)));
        // SL:7 then SL:5 (95*) in SL: fine; then the exit to L6A2: fine.
        assert!(!premature_course_exit(tg, TRIAL_FROM, &start, &at(SL, 0x5F, 95, 105_358)));
        assert!(!premature_course_exit(tg, TRIAL_FROM, &start, &at(0, 0x5F, 95, 105_472)));
        // SL:5 before SL:7 is still the v98 prune.
        assert!(premature_course_exit(tg, TRIAL_FROM, &start, &at(SL, 0x1F, 94, 105_200)));
        // Before trial_from nothing is pruned.
        let early = at(SL, 0x0F, 93, 104_000);
        assert!(!premature_course_exit(tg, TRIAL_FROM, &early, &at(0, 0x4F, 94, 105_300)));
    }

    /// Regular-only requirement (`stars:95@6.2+SL:5`, the 100c already banked):
    /// leaving SL without SL:5 is pruned, leaving with it is not.
    #[test]
    fn v104_regular_star_exit_prune() {
        let tg = Some(TrialGoal::parse("stars:95@6.2+SL:5").unwrap());
        let start = at(SL, 0x4F, 94, TRIAL_FROM);
        assert!(premature_course_exit(tg, TRIAL_FROM, &start, &at(0, 0x4F, 94, 105_300)));
        assert!(!premature_course_exit(tg, TRIAL_FROM, &start, &at(SL, 0x4F, 94, 105_300)));
        assert!(!premature_course_exit(tg, TRIAL_FROM, &start, &at(0, 0x5F, 95, 105_472)));
        // A rollout starting in the hub never trips the EXIT rule (case 3) and is
        // fine while it stays in the hub or enters SL.
        let hub = at(0, 0x4F, 94, TRIAL_FROM);
        assert!(!premature_course_exit(tg, TRIAL_FROM, &hub, &at(0, 0x4F, 94, 105_300)));
        assert!(!premature_course_exit(tg, TRIAL_FROM, &hub, &at(SL, 0x4F, 94, 105_300)));
        // v107 case 4: but with zero slack (94* + SL:5 missing = 95) a detour INTO
        // WDW (course 11) can never satisfy the goal, so it is pruned now.
        assert!(premature_course_exit(tg, TRIAL_FROM, &hub, &at(11, 0x4F, 94, 105_300)));
        // Goals without course bits never prune.
        assert!(!premature_course_exit(Some(TrialGoal::parse("stars:95").unwrap()), TRIAL_FROM, &start, &at(0, 0x4F, 94, 105_300)));
        assert!(!premature_course_exit(None, TRIAL_FROM, &start, &at(0, 0x4F, 94, 105_300)));
    }

    /// Slack guard: an earlier visit of a multi-visit course with plenty of other
    /// stars still to collect may leave without the required bit.
    #[test]
    fn v104_exit_with_star_slack_is_allowed() {
        let tg = Some(TrialGoal::parse("stars:23+BOB:2").unwrap());
        let mk = |course: i16, bob: u8, stars: i16| {
            let mut s = St { course, stars, ..Default::default() };
            s.course_stars[0] = bob;
            s
        };
        // First BoB visit at 1* (BOB:1), leaves for WF: 1 + 1 < 23, allowed.
        assert!(!premature_course_exit(tg, 0, &mk(1, 0x00, 0), &mk(2, 0x01, 1)));
        // Last star budget (22* + BOB:2 missing = 23): leaving is pruned.
        assert!(premature_course_exit(tg, 0, &mk(1, 0x01, 22), &mk(0, 0x01, 22)));
        assert!(!premature_course_exit(tg, 0, &mk(1, 0x01, 22), &mk(0, 0x03, 23)));
    }
}

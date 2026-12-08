//! Macro coin cluster partitioning (`supply_sig: u16`, `K = 6..=10` clusters
//! per main course), multi-area monotonic depletion tracking, and dynamic
//! 100-coin feasibility pruning (`COIN_ROUTING_ARCHITECTURE.md` §3.2–3.3).

use obrrt_core::layout::*;
use obrrt_core::{Obj, St, dist};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ClusterKind {
    BlueSwitch,
    RedCoins,
    EnemyPack,
    Spatial,
    RepeatableDupe,
}

#[derive(Clone, Copy, Debug)]
pub struct CoinCluster {
    pub bit: u8,
    pub area: u8,
    pub center: [f32; 3],
    pub radius: f32,
    pub max_coins: i16,
    pub repeatable: bool,
    pub kind: ClusterKind,
}

const fn cc(bit: u8, area: u8, center: [f32; 3], radius: f32, max_coins: i16, kind: ClusterKind) -> CoinCluster {
    CoinCluster {
        bit,
        area,
        center,
        radius,
        max_coins,
        repeatable: matches!(kind, ClusterKind::RepeatableDupe),
        kind,
    }
}

/// Static macro coin clusters (`K = 6..=10`) for all 15 main courses (`1..=15`).
/// Used for `supply_sig: u16`, cross-area reachable supply, and `speed.rs`
/// `suffix_cluster_coins` / `overlap_loss`.
pub fn clusters_for_course(course: i16) -> &'static [CoinCluster] {
    use ClusterKind::*;
    const C1: &[CoinCluster] = &[
        cc(0, 1, [-5500.0, 200.0, 5800.0], 2200.0, 22, Spatial),       // Spawn / bridge / meadow
        cc(1, 1, [1400.0, 800.0, 500.0], 2000.0, 18, Spatial),         // Chain Chomp / gate / cork box area
        cc(2, 1, [-3000.0, 900.0, -3000.0], 2400.0, 20, Spatial),      // Slope / island base / boulders
        cc(3, 1, [1600.0, 3800.0, -4500.0], 2400.0, 22, Spatial),      // Mountain spiral & summit
        cc(4, 1, [1000.0, 3600.0, 1250.0], 3500.0, 50, Spatial),       // 5 sky rings + floating island
        cc(5, 1, [0.0, 1000.0, 0.0], 12000.0, 16, RedCoins),           // 8 red coins
        cc(6, 1, [1450.0, 770.0, 1000.0], 1800.0, 9, RepeatableDupe),  // Cork boxes
    ];
    const C2: &[CoinCluster] = &[
        cc(0, 1, [2400.0, 300.0, 4800.0], 2200.0, 18, Spatial),        // Spawn / Piranha 1
        cc(1, 1, [300.0, 1600.0, 3200.0], 2400.0, 24, Spatial),        // Main ramp / rotating wall / thwomp
        cc(2, 1, [300.0, 2600.0, 0.0], 2200.0, 25, Spatial),           // Upper fortress / top
        cc(3, 1, [-1500.0, 2600.0, 3000.0], 1800.0, 15, Spatial),      // Floating island / bridge
        cc(4, 1, [1500.0, 256.0, 2200.0], 2400.0, 20, BlueSwitch),     // Blue coin switch + 4hb
        cc(5, 1, [0.0, 1500.0, 0.0], 12000.0, 16, RedCoins),           // 8 red coins
        cc(6, 1, [2000.0, 300.0, 4200.0], 2400.0, 10, EnemyPack),      // Piranha plants
        cc(7, 1, [2600.0, 256.0, 5000.0], 1600.0, 6, RepeatableDupe),  // Cork boxes
    ];
    const C3: &[CoinCluster] = &[
        cc(0, 1, [-5000.0, 1000.0, 1000.0], 2600.0, 18, Spatial),      // Spawn / dock / slope
        cc(1, 1, [0.0, -500.0, 0.0], 3000.0, 22, Spatial),             // Bay / sunken ship exterior
        cc(2, 1, [2200.0, 1200.0, 2200.0], 2400.0, 14, Spatial),       // Pillars / spire / ledge
        cc(3, 1, [-2000.0, 900.0, -2500.0], 2400.0, 30, BlueSwitch),   // Mandatory 30hb blue switch
        cc(4, 1, [0.0, 0.0, 0.0], 12000.0, 16, RedCoins),              // 8 red coins (ship + bay)
        cc(5, 2, [0.0, 0.0, 0.0], 8000.0, 10, Spatial),                // Ship interior
    ];
    const C4: &[CoinCluster] = &[
        cc(0, 1, [-1500.0, 2500.0, 1500.0], 3000.0, 25, Spatial),      // Summit / cabin / snowman bridge
        cc(1, 1, [2500.0, -3500.0, 4000.0], 3200.0, 32, Spatial),      // Lower ice / mother penguin
        cc(2, 1, [-3000.0, -1500.0, 5000.0], 2600.0, 10, BlueSwitch),  // Blue coin switch
        cc(3, 1, [0.0, 0.0, 0.0], 12000.0, 16, RedCoins),              // 8 red coins (A1)
        cc(4, 2, [-5000.0, 4000.0, -5000.0], 5000.0, 38, Spatial),     // Slide upper half
        cc(5, 2, [5000.0, -4000.0, 5000.0], 6000.0, 39, Spatial),      // Slide lower half
    ];
    const C5: &[CoinCluster] = &[
        cc(0, 1, [0.0, 0.0, 2200.0], 2200.0, 25, EnemyPack),           // Courtyard Boos
        cc(1, 1, [0.0, 100.0, 0.0], 1600.0, 30, EnemyPack),            // Ground-floor foyer & side rooms Boos
        cc(2, 1, [0.0, 1000.0, 0.0], 2000.0, 25, EnemyPack),           // 2F / balcony Boos
        cc(3, 1, [0.0, -1200.0, 0.0], 2600.0, 20, EnemyPack),          // Basement / merry-go-round Boos
        cc(4, 1, [1200.0, 0.0, 500.0], 1600.0, 20, BlueSwitch),        // Blue coin switch + 4hb
        cc(5, 1, [0.0, 500.0, 0.0], 12000.0, 16, RedCoins),            // 8 red coins
    ];
    const C6: &[CoinCluster] = &[
        cc(0, 1, [-4500.0, 2000.0, -2500.0], 3000.0, 20, Spatial),     // Entrance / maze / elevator top
        cc(1, 1, [2000.0, -2000.0, 3000.0], 3500.0, 24, Spatial),      // Underground lake / pit
        cc(2, 1, [1000.0, 2000.0, 5000.0], 3200.0, 16, RedCoins),      // Red-coin cavern + track
        cc(3, 1, [-2000.0, 1000.0, -6000.0], 2600.0, 35, BlueSwitch),  // 7hb blue switch in rolling rocks
        cc(4, 1, [4000.0, -4000.0, 2500.0], 2600.0, 10, EnemyPack),    // Mr. I / underground enemies
        cc(5, 1, [-6000.0, 2500.0, -5000.0], 2600.0, 15, Spatial),     // Rolling rocks / emergency exit
    ];
    const C7: &[CoinCluster] = &[
        cc(0, 1, [0.0, 100.0, 0.0], 2600.0, 24, Spatial),              // Center / bullies / puzzle
        cc(1, 1, [-3500.0, 100.0, 1500.0], 2800.0, 24, Spatial),       // West islands / rolling log
        cc(2, 1, [3500.0, 100.0, -2000.0], 2800.0, 26, Spatial),       // East shell / platforms
        cc(3, 1, [-1500.0, 100.0, -3500.0], 2600.0, 15, EnemyPack),    // Mr. I's + puzzle
        cc(4, 1, [0.0, 200.0, 0.0], 12000.0, 16, RedCoins),            // 8 red coins (puzzle)
        cc(5, 2, [0.0, 1500.0, 0.0], 6000.0, 24, Spatial),             // Volcano interior (A2)
    ];
    const C8: &[CoinCluster] = &[
        cc(0, 1, [-5000.0, 200.0, 5000.0], 3000.0, 18, Spatial),       // Spawn / oasis / toxic pond
        cc(1, 1, [2000.0, 400.0, 2000.0], 3500.0, 24, Spatial),        // Pillars / desert formations
        cc(2, 1, [-2000.0, 400.0, -2000.0], 3500.0, 20, EnemyPack),    // 4 Pokeys (20hb)
        cc(3, 1, [-3800.0, 100.0, 5200.0], 1800.0, 9, RepeatableDupe), // Oasis cork boxes
        cc(4, 2, [0.0, 1000.0, 0.0], 4500.0, 28, Spatial),             // Pyramid yellow coins + 15hb
        cc(5, 2, [0.0, 1500.0, 0.0], 4500.0, 15, BlueSwitch),          // Pyramid blue coin switch
        cc(6, 2, [0.0, 2000.0, 0.0], 8000.0, 16, RedCoins),            // Pyramid red coins
    ];
    const C9: &[CoinCluster] = &[
        cc(0, 1, [-3000.0, 0.0, 0.0], 3500.0, 22, Spatial),            // Manta / whirlpool A1
        cc(1, 1, [0.0, 0.0, 0.0], 3500.0, 20, Spatial),                // Tunnel / rings A1
        cc(2, 2, [0.0, -500.0, 0.0], 4000.0, 18, Spatial),             // Sub dock / rings A2
        cc(3, 2, [3000.0, 100.0, -3200.0], 2200.0, 30, BlueSwitch),    // Mandatory 30hb blue switch
        cc(4, 2, [0.0, 400.0, 0.0], 8000.0, 16, RedCoins),             // 8 red coins over poles
    ];
    const C10: &[CoinCluster] = &[
        cc(0, 1, [0.0, 1000.0, 0.0], 3500.0, 35, Spatial),             // Main mountain & pond
        cc(1, 1, [-2550.0, 1150.0, -3900.0], 1500.0, 100, RepeatableDupe), // Rapid Moneybag Duplication
        cc(2, 1, [2000.0, 1200.0, 2500.0], 3000.0, 25, Spatial),       // Snowman / bully ice
        cc(3, 1, [0.0, 1000.0, 0.0], 12000.0, 16, RedCoins),           // 8 red coins
        cc(4, 2, [0.0, 0.0, 0.0], 5000.0, 38, Spatial),                // Igloo (A2)
    ];
    const C11: &[CoinCluster] = &[
        cc(0, 1, [0.0, 500.0, 0.0], 3500.0, 55, Spatial),              // Main lower / boxes
        cc(1, 1, [0.0, 2500.0, 0.0], 3500.0, 35, Spatial),             // High walkways / top
        cc(2, 1, [0.0, 1500.0, 0.0], 4000.0, 20, BlueSwitch),          // A1 blue coin switch
        cc(3, 2, [0.0, 0.0, 0.0], 4000.0, 30, BlueSwitch),             // Downtown 30hb switch
        cc(4, 2, [0.0, 0.0, 0.0], 5000.0, 20, Spatial),                // Downtown yellow/boxes
        cc(5, 2, [0.0, 0.0, 0.0], 8000.0, 16, RedCoins),               // Downtown 8 red coins
    ];
    const C12: &[CoinCluster] = &[
        cc(0, 1, [0.0, -1500.0, 0.0], 3200.0, 30, Spatial),            // Base / mushroom / canyon
        cc(1, 1, [0.0, 1500.0, 0.0], 3200.0, 20, Spatial),             // Upper spiral / summit
        cc(2, 1, [0.0, 0.0, 0.0], 12000.0, 16, RedCoins),              // 8 red coins
        cc(3, 2, [0.0, 0.0, 0.0], 8000.0, 12, Spatial),                // Slide A2
        cc(4, 3, [0.0, 0.0, 0.0], 8000.0, 37, Spatial),                // Slide A3
        cc(5, 4, [0.0, 0.0, 0.0], 8000.0, 13, Spatial),                // Slide A4
    ];
    const C13: &[CoinCluster] = &[
        cc(0, 1, [-2000.0, 0.0, 2000.0], 3500.0, 35, EnemyPack),       // Huge Piranhas / Big Goombas
        cc(1, 1, [2000.0, 1000.0, -2000.0], 3500.0, 31, Spatial),      // Huge Island path
        cc(2, 2, [0.0, 0.0, 0.0], 6000.0, 29, Spatial),                // Tiny Island (A2)
        cc(3, 3, [0.0, 0.0, 0.0], 5000.0, 20, Spatial),                // Wiggler Cave yellow (A3)
        cc(4, 3, [0.0, 0.0, 0.0], 5000.0, 10, BlueSwitch),             // Wiggler Cave blue switch
        cc(5, 3, [0.0, 0.0, 0.0], 8000.0, 16, RedCoins),               // Wiggler Cave 8 red coins
    ];
    const C14: &[CoinCluster] = &[
        cc(0, 1, [0.0, -3800.0, 0.0], 2600.0, 20, Spatial),            // Lower shaft (cork/pit/pendulum)
        cc(1, 1, [0.0, -100.0, -1500.0], 2200.0, 35, BlueSwitch),      // 35hb Blue Coin Switch
        cc(2, 1, [0.0, 500.0, 0.0], 2800.0, 20, Spatial),              // Mid shaft (spinner/hands)
        cc(3, 1, [0.0, 4800.0, 0.0], 3000.0, 37, Spatial),             // Upper shaft (y=3856..6338)
        cc(4, 1, [0.0, 0.0, 0.0], 12000.0, 16, RedCoins),              // 8 red coins
    ];
    const C15: &[CoinCluster] = &[
        cc(0, 1, [4500.0, -1800.0, 2000.0], 2600.0, 24, Spatial),      // Carpet start / four-way split
        cc(1, 1, [-3000.0, 2000.0, -1000.0], 3000.0, 30, BlueSwitch),  // 30hb Blue Coin Switch
        cc(2, 1, [5000.0, 3600.0, 3800.0], 2600.0, 26, Spatial),       // Cruiser / Big House
        cc(3, 1, [-4500.0, 3800.0, -2500.0], 2800.0, 24, Spatial),     // Pyramid / swing / pole
        cc(4, 1, [0.0, 0.0, 0.0], 12000.0, 16, RedCoins),              // 8 red coins
    ];
    match course {
        1 => C1,
        2 => C2,
        3 => C3,
        4 => C4,
        5 => C5,
        6 => C6,
        7 => C7,
        8 => C8,
        9 => C9,
        10 => C10,
        11 => C11,
        12 => C12,
        13 => C13,
        14 => C14,
        15 => C15,
        _ => &[],
    }
}

fn is_enemy_coin_source(o: &Obj) -> bool {
    if o.health < 0 {
        return false;
    }
    if o.loot_coins > 0 {
        return true;
    }
    matches!(
        o.bhv_name(),
        "bhvPokey" | "bhvBoo" | "bhvGhostHuntBoo" | "bhvBalconyBigBoo" | "bhvMerryGoRoundBigBoo"
            | "bhvPiranhaPlant" | "bhvFirePiranhaPlant" | "bhvMrI" | "bhvMoneybag" | "bhvMoneybagHidden"
            | "bhvGoomba"
    )
}

fn obj_coins(o: &Obj) -> i16 {
    match o.bhv_name() {
        "bhvCoinFormation" => if o.action == 0 { o.value.max(0) as i16 } else { 0 },
        "bhvHiddenBlueCoin" => if o.action <= 2 { 5 } else { 0 },
        "bhvPokey" => if o.action <= 1 { 5 } else { 0 },
        "bhvPokeyBodyPart" => 0,
        "bhvExclamationBox" => {
            let t = (o.beh_params >> 16) & 0xFF;
            if o.action <= 2 {
                match t {
                    4 => 1,
                    5 => 3,
                    6 => 10,
                    _ => 0,
                }
            } else {
                0
            }
        }
        "bhvJumpingBox" => 5,
        "bhvBreakableBoxSmall" => 3,
        "bhvBoo" | "bhvGhostHuntBoo" | "bhvBalconyBigBoo" | "bhvMerryGoRoundBigBoo" => {
            if o.health >= 0 { o.loot_coins.max(5) as i16 } else { 0 }
        }
        "bhvPiranhaPlant" | "bhvFirePiranhaPlant" | "bhvMrI" | "bhvMoneybag" | "bhvMoneybagHidden" => {
            if o.health >= 0 { o.loot_coins.max(5) as i16 } else { 0 }
        }
        "bhvGoomba" => {
            if o.health < 0 {
                0
            } else if o.loot_coins > 0 {
                o.loot_coins as i16
            } else if (o.beh_params & 0xFF) == 1 {
                5
            } else {
                1
            }
        }
        "bhvGoombaTripletSpawner" => {
            if o.action == 0 {
                if (o.beh_params & 0xFF) == 1 { 15 } else { 3 }
            } else {
                0
            }
        }
        _ if o.interact_type == INTERACT_COIN => o.value.max(1) as i16,
        _ if o.loot_coins > 0 && o.health >= 0 => o.loot_coins as i16,
        _ => 0,
    }
}

fn cluster_has_live_source(c: &CoinCluster, st: &St, objs: &[Obj]) -> bool {
    if c.area != st.area {
        return false;
    }
    match c.kind {
        ClusterKind::BlueSwitch => objs.iter().any(|o| {
            (o.bhv_name() == "bhvBlueCoinSwitch" && o.action <= 1)
                || (o.bhv_name() == "bhvHiddenBlueCoin" && o.action == 2)
        }),
        ClusterKind::RedCoins => objs.iter().any(|o| o.bhv_name() == "bhvRedCoin"),
        ClusterKind::RepeatableDupe => objs.iter().any(|o| {
            dist(o.pos, c.center) <= c.radius
                && matches!(o.bhv_name(), "bhvMoneybag" | "bhvMoneybagHidden" | "bhvBreakableBoxSmall")
                && o.health >= 0
        }),
        ClusterKind::EnemyPack => objs.iter().any(|o| {
            dist(o.pos, c.center) <= c.radius && is_enemy_coin_source(o)
        }),
        ClusterKind::Spatial => objs.iter().any(|o| {
            dist(o.pos, c.center) <= c.radius && obj_coins(o) > 0
        }),
    }
}

/// Current-area cluster depletion signature (`bit k = 1` iff cluster `k` in
/// `st`'s `(course, area)` is non-repeatable and has zero live coin sources left).
pub fn area_supply_sig(st: &St) -> u16 {
    if !st.controllable() || st.act_select || st.transition != 0 {
        return 0;
    }
    let Some(objs) = st.objects.as_deref().filter(|o| !o.is_empty()) else {
        return 0;
    };
    let clusters = clusters_for_course(st.course);
    let mut sig = 0u16;
    for c in clusters {
        if c.area == st.area && !c.repeatable && c.bit < 16 && !cluster_has_live_source(c, st, objs) {
            sig |= 1u16 << c.bit;
        }
    }
    sig
}

/// Monotonic multi-area update of `(coin_sig, area_mask)` from parent node.
pub fn merge_coin_sig(prev_level: u16, prev_sig: u16, prev_area_mask: u8, st: &St) -> (u16, u8) {
    let area_bit = 1u8 << (st.area.min(7));
    let cur = area_supply_sig(st);
    if prev_level == st.level {
        (prev_sig | cur, prev_area_mask | area_bit)
    } else {
        (cur, area_bit)
    }
}

/// Sum of live coin sources visible in `st.objects()`.
pub fn live_area_supply(st: &St) -> i16 {
    let Some(objs) = st.objects.as_deref() else {
        return 0;
    };
    let has_switch = objs.iter().any(|o| o.bhv_name() == "bhvBlueCoinSwitch" && o.action <= 1);
    let mut sum = 0i32;
    for o in objs {
        if o.bhv_name() == "bhvHiddenBlueCoin" {
            if o.action == 2 || (o.action < 2 && has_switch) {
                sum += 5;
            }
        } else {
            sum += obj_coins(o) as i32;
        }
    }
    sum.min(i16::MAX as i32) as i16
}

/// Coins still available in reachable other areas of `st.course`, respecting
/// one-way splits (SSL Pyramid A2 cannot return to A1; CCM Slide A2 cannot return to A1).
pub fn reachable_other_areas_supply(st: &St, coin_sig: u16) -> i16 {
    let level = st.level as u32;
    // One-way sub-areas: once inside SSL Pyramid (A2) or CCM Slide (A2), cannot return to A1.
    if (level == LEVEL_SSL || level == LEVEL_CCM) && st.area == 2 {
        return 0;
    }
    let mut sum = 0i32;
    for c in clusters_for_course(st.course) {
        if c.area != st.area && (coin_sig & (1u16 << c.bit)) == 0 {
            sum += c.max_coins as i32;
        }
    }
    sum.min(i16::MAX as i32) as i16
}

/// `+100` whenever any `repeatable: true` coin-dupe cluster is alive in `st`
/// (SL Moneybags or CorkBox dupe sites).
pub fn dupe_slack(st: &St) -> i16 {
    let Some(objs) = st.objects.as_deref() else {
        return 0;
    };
    let clusters = clusters_for_course(st.course);
    for c in clusters {
        if c.repeatable && c.area == st.area && cluster_has_live_source(c, st, objs) {
            return 100;
        }
    }
    // Also check if SL Moneybag cluster in A1 is reachable from A2 (Igloo -> outside isn't possible,
    // wait: SL Igloo has no exit back to A1 except warp/death, so area==1 check above is exact!).
    0
}

/// Dynamic 100-coin feasibility check (`COIN_ROUTING_ARCHITECTURE.md` §3.2):
/// returns `false` (prune!) when `st.coins + live_area_supply + reachable_other_areas + dupe_slack < 100`.
pub fn is_coin_feasible(st: &St, coin_sig: u16) -> bool {
    if !(1..=15).contains(&st.course)
        || st.has_star(st.course, 6)
        || !st.controllable()
        || st.act_select
        || st.transition != 0
        || st.objects.as_deref().is_none_or(|o| o.is_empty())
    {
        return true;
    }
    let total = st.coins as i32
        + live_area_supply(st) as i32
        + reachable_other_areas_supply(st, coin_sig) as i32
        + dupe_slack(st) as i32;
    total >= 100
}

/// Nearest macro cluster bit in `(course, area)` to `pos` (for attributing
/// coin gains in `Route::new` -> `suffix_cluster_coins`).
pub fn nearest_cluster_bit(course: i16, area: u8, pos: [f32; 3]) -> Option<usize> {
    clusters_for_course(course)
        .iter()
        .filter(|c| c.area == area && !c.repeatable)
        .min_by(|a, b| dist(a.center, pos).total_cmp(&dist(b.center, pos)))
        .map(|c| c.bit as usize)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::testutil::{obj, st, with_objects};

    #[test]
    fn supply_sig_and_feasibility_respect_one_way_splits_and_dupes() {
        // JRB (course 3, level 12): 0 coins, only 30 coins left in pool -> infeasible!
        let mut coin_obj = obj("bhvYellowCoin", 1, [0.0, 0.0, 0.0]);
        coin_obj.interact_type = INTERACT_COIN;
        coin_obj.value = 30;
        let mut s_jrb = with_objects(st([0.0; 3], 0.0, 12, 1, 0), vec![coin_obj]);
        s_jrb.course = 3;
        s_jrb.coins = 50;
        // live=30, other area (A2)=10 -> 50 + 30 + 10 = 90 < 100 => infeasible!
        assert!(!is_coin_feasible(&s_jrb, 0));
        s_jrb.coins = 65;
        assert!(is_coin_feasible(&s_jrb, 0));

        // SSL Pyramid A2 (course 8, level 8, area 2): one-way split, area 1 unreachable!
        let mut s_ssl_a2 = with_objects(
            st([0.0; 3], 0.0, 8, 2, 0),
            vec![obj("bhvYellowCoin", 1, [0.0, 0.0, 0.0])],
        );
        s_ssl_a2.course = 8;
        s_ssl_a2.coins = 80;
        assert_eq!(reachable_other_areas_supply(&s_ssl_a2, 0), 0);
        assert!(!is_coin_feasible(&s_ssl_a2, 0));

        // Act Select / transition fade-in / non-controllable / empty object pool must NEVER prune as infeasible or set depleted sig!
        let mut s_act_sel = with_objects(st([0.0; 3], 0.0, 8, 2, 0), vec![]);
        s_act_sel.course = 8;
        s_act_sel.act_select = true;
        assert_eq!(area_supply_sig(&s_act_sel), 0);
        assert!(is_coin_feasible(&s_act_sel, 0));
        let mut s_fade = with_objects(
            st([0.0; 3], 0.0, 8, 2, 0),
            vec![obj("bhvYellowCoin", 1, [0.0, 0.0, 0.0])],
        );
        s_fade.course = 8;
        s_fade.transition = 12;
        assert_eq!(area_supply_sig(&s_fade), 0);
        assert!(is_coin_feasible(&s_fade, 0));
        let mut s_unloaded = with_objects(
            st([0.0; 3], 0.0, 8, 2, 0),
            vec![obj("bhvYellowCoin", 1, [0.0, 0.0, 0.0])],
        );
        s_unloaded.course = 8;
        s_unloaded.action = 0; // !controllable
        assert_eq!(area_supply_sig(&s_unloaded), 0);
        assert!(is_coin_feasible(&s_unloaded, 0));

        // Receding Blue Coin Switch (action == 1) still counts pending hidden blue coins (action < 2).
        let mut sw = obj("bhvBlueCoinSwitch", 10, [-2000.0, 900.0, -2500.0]);
        sw.action = 1; // BLUE_COIN_SWITCH_ACT_RECEDING
        let mut blue_objs = vec![sw];
        for i in 0..6 {
            let mut bc = obj("bhvHiddenBlueCoin", 11 + i, [-2000.0, 900.0, -2500.0]);
            bc.action = 1; // waiting on switch
            blue_objs.push(bc);
        }
        let mut s_jrb_sw = with_objects(st([-2000.0, 900.0, -2500.0], 0.0, 12, 1, 0), blue_objs);
        s_jrb_sw.course = 3;
        s_jrb_sw.coins = 65; // + 30hb + 10 A2 = 105 >= 100
        assert_eq!(live_area_supply(&s_jrb_sw), 30);
        assert_eq!(area_supply_sig(&s_jrb_sw) & (1 << 3), 0);
        assert!(is_coin_feasible(&s_jrb_sw, 0));

        // SL A1 (course 10, level 10, area 1) with Moneybag alive: repeatable bit stays 0, dupe_slack = +100!
        let mb = obj("bhvMoneybag", 2, [-2550.0, 1150.0, -3900.0]);
        let mut s_sl = with_objects(st([-2550.0, 1150.0, -3900.0], 0.0, 10, 1, 0), vec![mb]);
        s_sl.course = 10;
        s_sl.coins = 10;
        let sig = area_supply_sig(&s_sl);
        assert_eq!(sig & (1 << 1), 0, "repeatable Moneybag cluster bit must stay 0 while alive");
        assert_eq!(dupe_slack(&s_sl), 100);
        assert!(is_coin_feasible(&s_sl, sig));
    }
}

//! The objective kinds a schema can use, by name.

pub mod generic;
pub mod stars;
pub mod interact;
pub mod enemies;
pub mod bosses;
pub mod npcs;
pub mod warps;
pub mod tech_blj;
pub mod tech_kick;
pub mod tech_misc;
pub mod boss;
pub mod busy;
pub mod coin_clusters;
pub mod facets120;
pub mod lens;
pub mod progress;
pub mod util;

use anyhow::{Result, bail};
use serde_json::Value;

use crate::objective::Objective;

pub fn build(kind: &str, params: &Value) -> Result<Box<dyn Objective>> {
    let p = if params.is_null() { Value::Object(Default::default()) } else { params.clone() };
    Ok(match kind {
        "Root" => Box::new(serde_json::from_value::<progress::Root>(p)?),
        "Stage" => Box::new(serde_json::from_value::<progress::Stage>(p)?),
        "Lens" => Box::new(serde_json::from_value::<lens::Lens>(p)?),
        "PhaseLens" => Box::new(lens::Lens::from(serde_json::from_value::<lens::PhaseLens>(p)?)),
        "RngLens" => Box::new(serde_json::from_value::<lens::RngLens>(p)?),
        "HolpLens" => Box::new(lens::HolpLens::checked(serde_json::from_value(p)?)?),
        "Side" => Box::new(serde_json::from_value::<lens::Side>(p)?),
        "Busy" => Box::new(serde_json::from_value::<busy::Busy>(p)?),
        "Boss" => Box::new(serde_json::from_value::<boss::Boss>(p)?),
        "ClockHand" => Box::new(serde_json::from_value::<facets120::ClockHand>(p)?),
        "CapState" => Box::new(serde_json::from_value::<facets120::CapState>(p)?),
        "ObjectCount" => Box::new(serde_json::from_value::<facets120::ObjectCount>(p)?),
        "LooseCoin" => Box::new(serde_json::from_value::<facets120::LooseCoin>(p)?),
        "BlueSwitchFacet" => Box::new(serde_json::from_value::<facets120::BlueSwitchFacet>(p)?),
        "MoneybagDupeFacet" => Box::new(serde_json::from_value::<facets120::MoneybagDupeFacet>(p)?),
        "CorkBoxDupeFacet" => Box::new(serde_json::from_value::<facets120::CorkBoxDupeFacet>(p)?),
        "CloneHoldFacet" => Box::new(serde_json::from_value::<facets120::CloneHoldFacet>(p)?),
        "SquishState" | "SquishCancel" => Box::new(serde_json::from_value::<facets120::SquishState>(p)?),
        "BooDialogMerge" => Box::new(serde_json::from_value::<facets120::BooDialogMerge>(p)?),
        "KoopaRace" => Box::new(serde_json::from_value::<facets120::KoopaRace>(p)?),
        "BigBooHitPos" => Box::new(serde_json::from_value::<facets120::BigBooHitPos>(p)?),
        "DelayedWarp" => Box::new(serde_json::from_value::<facets120::DelayedWarp>(p)?),
        _ => {
            // The ported families, each with its own kinds.
            let families: [fn(&str, &Value) -> Option<Result<Box<dyn Objective>>>; 10] = [
                generic::build, stars::build, interact::build, enemies::build, bosses::build,
                npcs::build, warps::build, tech_blj::build, tech_kick::build, tech_misc::build,
            ];
            for build in families {
                if let Some(obj) = build(kind, &p) {
                    return obj;
                }
            }
            bail!("unknown objective kind {kind}")
        }
    })
}

//! The objective kinds a schema can use, by name.

mod abc;
mod bitfs;
pub mod gate;
pub mod dyn_platform;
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
pub mod lenses120;
pub mod lens;
pub mod progress;
pub mod ram_equiv;
pub mod util;

use anyhow::{Result, bail};
use serde_json::Value;

use crate::objective::Objective;

pub fn build(kind: &str, params: &Value) -> Result<Box<dyn Objective>> {
    let mut p = if params.is_null() { Value::Object(Default::default()) } else { params.clone() };
    // v105: kind-agnostic lens gates (`silent_if_star`, `gate_*_stars`, `gate_near_*`).
    let gate = gate::LensGate::take(&mut p)?;
    let inner = build_kind(kind, p)?;
    Ok(match gate {
        Some(gate) => Box::new(gate::Gated { inner, gate }),
        None => inner,
    })
}

fn build_kind(kind: &str, p: Value) -> Result<Box<dyn Objective>> {
    Ok(match kind {
        "Root" => Box::new(serde_json::from_value::<progress::Root>(p)?),
        "Stage" => Box::new(serde_json::from_value::<progress::Stage>(p)?),
        "AscentLens" => Box::new(serde_json::from_value::<abc::AscentLens>(p)?),
        "Lens" => Box::new(serde_json::from_value::<lens::Lens>(p)?),
        "PauseGtLens" => Box::new(serde_json::from_value::<lens::PauseGtLens>(p)?),
        "HolpFreezeLens" => Box::new(serde_json::from_value::<lens::HolpFreezeLens>(p)?),
        "DynPlatformRide" => Box::new(serde_json::from_value::<dyn_platform::DynPlatformRide>(p)?.checked()?),
        "PhaseLens" => Box::new(lens::Lens::from(serde_json::from_value::<lens::PhaseLens>(p)?)),
        "RngLens" => Box::new(serde_json::from_value::<lens::RngLens>(p)?),
        "RamEquiv" => Box::new(serde_json::from_value::<ram_equiv::RamEquiv>(p)?.checked()?),
        "HolpLens" => Box::new(lens::HolpLens::checked(serde_json::from_value(p)?)?),
        "Side" => Box::new(serde_json::from_value::<lens::Side>(p)?),
        "Busy" => Box::new(serde_json::from_value::<busy::Busy>(p)?),
        "Boss" => Box::new(serde_json::from_value::<boss::Boss>(p)?),
        "ClockHand" => Box::new(serde_json::from_value::<lenses120::ClockHand>(p)?),
        "CapState" => Box::new(serde_json::from_value::<lenses120::CapState>(p)?),
        "ObjectCount" => Box::new(serde_json::from_value::<lenses120::ObjectCount>(p)?),
        "LooseCoin" => Box::new(serde_json::from_value::<lenses120::LooseCoin>(p)?),
        "BlueSwitchLens" => Box::new(serde_json::from_value::<lenses120::BlueSwitchLens>(p)?),
        "MoneybagDupeLens" => Box::new(serde_json::from_value::<lenses120::MoneybagDupeLens>(p)?),
        "CorkBoxDupeLens" => Box::new(serde_json::from_value::<lenses120::CorkBoxDupeLens>(p)?),
        "CloneHoldLens" => Box::new(serde_json::from_value::<lenses120::CloneHoldLens>(p)?),
        "SquishState" | "SquishCancel" => Box::new(serde_json::from_value::<lenses120::SquishState>(p)?),
        "BooDialogMerge" => Box::new(serde_json::from_value::<lenses120::BooDialogMerge>(p)?),
        "KoopaRace" => Box::new(serde_json::from_value::<lenses120::KoopaRace>(p)?),
        "BigBooHitPos" => Box::new(serde_json::from_value::<lenses120::BigBooHitPos>(p)?),
        "SLMeadowHarvest" => Box::new(serde_json::from_value::<lenses120::SLMeadowHarvest>(p)?),
        "SLMeadowRed6Exit" => Box::new(serde_json::from_value::<lenses120::SLMeadowRed6Exit>(p)?),
        "SLMeadowLastCoin" => Box::new(serde_json::from_value::<lenses120::SLMeadowLastCoin>(p)?),
        "SLPost100cStarApproach" => Box::new(serde_json::from_value::<lenses120::SLPost100cStarApproach>(p)?),
        "SSLPokeyBlueCoinImmune" => Box::new(serde_json::from_value::<lenses120::SSLPokeyBlueCoinImmune>(p)?),
        "BOnlyStateLane" => Box::new(serde_json::from_value::<lenses120::BOnlyStateLane>(p)?),
        "TTMCoinOrder" => Box::new(serde_json::from_value::<lenses120::TTMCoinOrder>(p)?),
        "DeathWarp" => Box::new(serde_json::from_value::<lenses120::DeathWarp>(p)?),
        "DelayedWarp" => Box::new(serde_json::from_value::<lenses120::DelayedWarp>(p)?),
        "ObjSlotLens" => Box::new(serde_json::from_value::<lenses120::ObjSlotLens>(p)?),
        "BitFSBullySpeedTier" => Box::new(serde_json::from_value::<bitfs::BitFSBullySpeedTier>(p)?),
        "BitFSSquishSite" => Box::new(serde_json::from_value::<bitfs::BitFSSquishSite>(p)?),
        "BitFSDryTiltExit" => Box::new(serde_json::from_value::<bitfs::BitFSDryTiltExit>(p)?),
        "BitFSPyramidTilt" => Box::new(serde_json::from_value::<lenses120::BitFSPyramidTilt>(p)?),
        "BitFSSeesaw" => Box::new(serde_json::from_value::<lenses120::BitFSSeesaw>(p)?),
        "BitFSTrackTransfer" => Box::new(serde_json::from_value::<lenses120::BitFSTrackTransfer>(p)?),
        "TTCPendulumAccel" => Box::new(serde_json::from_value::<lenses120::TTCPendulumAccel>(p)?),
        "TTCAscentCog" => Box::new(serde_json::from_value::<lenses120::TTCAscentCog>(p)?),
        "HubDustLane" | "RngPhaseLane" => Box::new(serde_json::from_value::<lenses120::HubDustLane>(p)?.checked()?),
        "BBHStairAndBalcony" => Box::new(serde_json::from_value::<lenses120::BBHStairAndBalcony>(p)?),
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

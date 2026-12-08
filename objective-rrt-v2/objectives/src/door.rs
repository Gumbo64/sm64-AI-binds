//! `Door::Enter(id)`: go through a door. Warp doors (`INTERACT_WARP_DOOR`,
//! e.g. the castle's front doors) change level or area; ordinary doors
//! (`INTERACT_DOOR`) put Mario in a door action.

use obrrt_core::layout::*;
use obrrt_core::{Eta, Mem, Obj, ObjId, Objective, St, frames_for};

fn in_door(s: &St) -> bool {
    matches!(
        s.action,
        ACT_PULLING_DOOR | ACT_PUSHING_DOOR | ACT_ENTERING_STAR_DOOR | ACT_UNLOCKING_STAR_DOOR | ACT_UNLOCKING_KEY_DOOR
    )
}

pub struct Enter {
    id: ObjId,
    pos: [f32; 3],
    zone: (u16, u8),
    /// Stars and keys the door needs.
    needs: i16,
    keys: u8,
}

impl Enter {
    pub fn new(b: &St, o: &Obj) -> Enter {
        // Castle doors (bhvDoor, bhvStarDoor) need the stars in their first
        // behaviour byte (interaction.c interact_door / interact_star_door).
        let needs = if b.level as u32 == obrrt_core::layout::LEVEL_CASTLE && matches!(o.bhv_name(), "bhvDoor" | "bhvStarDoor") {
            (o.beh_params >> 24) as i16
        } else {
            0
        };
        // Castle key doors (INTERACT_WARP_DOOR, interaction.c
        // interact_warp_door): door 2 (basement) needs key 1, door 1
        // (upstairs) needs key 2. Checked by specific key flag (`has_key_1` /
        // `has_key_2`) so 1-Key / Moat-Warp routes (Key 2 without Key 1) work.
        let keys = if b.level as u32 == obrrt_core::layout::LEVEL_CASTLE && o.interact_type == obrrt_core::layout::INTERACT_WARP_DOOR {
            match o.beh_params >> 24 {
                2 => 1,
                1 => 2,
                _ => 0,
            }
        } else {
            0
        };
        Enter { id: o.id, pos: o.pos, zone: b.zone(), needs, keys }
    }
}

impl Objective for Enter {
    /// Dense adds (`OBRRT_DENSE_EVERY=obj`): doors: only the end matters.
    fn dense_keep(&self) -> obrrt_core::DenseKeep {
        obrrt_core::DenseKeep::EndOnly
    }
    fn kind(&self) -> &'static str {
        "Door::Enter"
    }
    fn target_zone(&self) -> Option<(u16, u8)> {
        if self.needs > 0 {
            crate::extra::warps::star_door_target_zone(self.zone, self.needs, self.pos)
        } else {
            None
        }
    }
    fn allows_hub_target(&self, st: &St, goal_level: u16) -> bool {
        if self.needs > 0 {
            crate::extra::warps::star_door_allows_hub_target(self.zone, self.needs, self.pos, st, goal_level)
        } else {
            true
        }
    }
    fn key(&self) -> String {
        format!("Door {:?} {}", self.zone, self.id)
    }
    fn obj_weight(&self, _b: &St) -> f64 {
        8.0
    }
    fn base_criteria(&self, s: &St) -> bool {
        let key_ok = match self.keys {
            0 => true,
            1 => s.has_key_1(),
            2 => s.has_key_2(),
            _ => s.keys >= self.keys,
        };
        s.zone() == self.zone && s.stars >= self.needs && key_ok
    }
    fn eta(&self, s: &St, _start: &St, _mem: &mut Mem) -> Eta {
        // Leaving the zone is the objective (a warp door), as is a door
        // action at this door.
        if s.zone() != self.zone || (in_door(s) && s.dist(self.pos) < 300.0) {
            return Eta::Done;
        }
        Eta::Frames(frames_for(s.dist(self.pos)))
    }
    fn success_value(&self) -> f64 {
        2.0
    }
    fn ga_budget(&self) -> Option<obrrt_core::GaBudget> {
        Some(obrrt_core::GaBudget { population: 16, generations: 5, horizon: 180 })
    }
    fn arrival(&self, _s: &St) -> obrrt_core::Arrival {
        obrrt_core::Arrival::Door
    }
    fn steer_target(&self, _s: &St) -> Option<[f32; 3]> {
        Some(self.pos)
    }
}

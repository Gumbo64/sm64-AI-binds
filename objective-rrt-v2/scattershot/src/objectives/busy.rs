//! Door animations, dialogs and menus as states of their own.
//!
//! Without this a state in the middle of a door animation or with a dialog
//! open has the same key as a faster state at the same spot, and is thrown
//! away: nothing can then be expanded from it to see the animation or the
//! dialog through. `objective-rrt` handles these the same way round: a door
//! action counts as having entered the door (`door.rs`, `in_door`), and a
//! dialog or menu is "modal", where the only inputs tried are the ones that
//! press through it (`menu.rs`).

use obrrt_core::St;
use serde::Deserialize;

use super::util::ActionGroup;
use crate::objective::{Cx, Objective};

/// Writes `busy` (1 a door animation, 2 a dialog, 3 the save menu, 4 the act
/// select) and, in a dialog, which one, while Mario is in one of them;
/// nothing otherwise.
#[derive(Deserialize, Default)]
pub struct Busy {}

fn kind(st: &St) -> i32 {
    if st.in_save_menu() {
        3
    } else if st.act_select {
        4
    } else if st.in_dialog() {
        2
    } else if ActionGroup::Door.contains(st.action) {
        1
    } else if st.action == obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB {
        // Keep mid-air post-grab fall separate from grounded `ACT_STAR_DANCE_*` (5)
        // so an earlier high-altitude grab never dominates a later grounded/low-fall grab!
        6
    } else if st.action == obrrt_core::layout::ACT_IN_CANNON {
        // Keep inside-cannon in its own archive bucket (7) so an earlier walking
        // cell beside the cannon never overwrites it, while returning `busy = false`
        // so GA runs `Cannon::Fire` instead of passive `PressThrough`!
        7
    } else if !st.controllable() {
        5
    } else {
        0
    }
}

impl Objective for Busy {
    fn fields(&self) -> &[&'static str] {
        &["busy", "dialog"]
    }

    fn busy(&self, st: &St) -> bool {
        !matches!(kind(st), 0 | 7)
    }

    fn eval(&self, st: &St, cx: &mut Cx) {
        match kind(st) {
            0 => {}
            2 => {
                cx.put(0, 2);
                cx.put(1, st.dialog as i32);
            }
            k => cx.put(0, k),
        }
    }
}

#[cfg(test)]
mod tests {
    use crate::objective::Tree;
    use crate::testutil::st;

    #[test]
    fn busy_separates_star_grab_fall_from_star_dance() {
        let tree = Tree::load(r#"{"kind": "Busy", "params": {}}"#).unwrap();
        let mut fall = st([0.0; 3], 0.0, 9, 1, 0);
        fall.action = obrrt_core::layout::ACT_FALL_AFTER_STAR_GRAB;
        let mut dance = fall.clone();
        dance.action = 0x0000_1302; // ACT_STAR_DANCE_EXIT
        assert!(tree.busy(&fall));
        assert!(tree.busy(&dance));
        assert_eq!(tree.key(&fall), vec![(0, 0, 6)]);
        assert_eq!(tree.key(&dance), vec![(0, 0, 5)]);

        let mut cannon = fall.clone();
        cannon.action = obrrt_core::layout::ACT_IN_CANNON;
        assert!(!tree.busy(&cannon), "ACT_IN_CANNON must allow GA Cannon::Fire, not PressThrough");
        assert_eq!(tree.key(&cannon), vec![(0, 0, 7)], "ACT_IN_CANNON keeps its own bucket key");
    }
}

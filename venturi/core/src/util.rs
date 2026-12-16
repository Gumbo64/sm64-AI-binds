//! Small input helpers every engine needs, whatever it searches for.

use sm64_binds::{GamePad, buttons};

/// The inputs from power-on through the title and file select to Mario's first
/// frames on Castle Grounds. Don't change them: every seeded route and golden run
/// starts with exactly these 1680 frames.
pub fn skip_menu_pads() -> Vec<GamePad> {
    (0..1680)
        .map(|i| {
            let button = if i % 2 == 0 {
                buttons::A_BUTTON
            } else if (150..160).contains(&i) || (200..300).contains(&i) {
                buttons::START_BUTTON
            } else {
                0
            };
            GamePad::new(button, 0, 0)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn menu_pads_mash_a_and_press_start_on_the_title() {
        let pads = skip_menu_pads();
        assert_eq!(pads.len(), 1680);
        for (i, want) in [(0, buttons::A_BUTTON), (151, buttons::START_BUTTON), (160, buttons::A_BUTTON), (161, 0), (299, buttons::START_BUTTON), (301, 0)] {
            assert_eq!(pads[i].button, want, "frame {i}");
        }
        assert!(pads.iter().all(|p| p.stick_x == 0 && p.stick_y == 0));
    }
}

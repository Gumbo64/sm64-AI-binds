//! Game RNG transitions, including the two exceptional seeds.

pub fn random_u16(mut seed: u16) -> u16 {
    if seed == 22026 {
        seed = 0;
    }
    let temp = (seed << 8) ^ seed;
    let temp = ((temp & 255) << 1) ^ temp.swap_bytes();
    let next = (temp >> 1) ^ 0xff80;
    if temp & 1 != 0 {
        next ^ 0x8180
    } else if next == 43605 {
        0
    } else {
        next ^ 0x1ff4
    }
}

/// All seeds that reach `next` on one call to random_u16.
pub fn previous(next: u16) -> impl Iterator<Item = u16> {
    // Undo each branch, including the exceptional even-branch reset to zero.
    let inputs = [
        ((next ^ 0x1ff4) ^ 0xff80, 0),
        ((next ^ 0x8180) ^ 0xff80, 1),
        (43605 ^ 0xff80, 0),
    ];
    inputs
        .into_iter()
        .enumerate()
        .filter(move |&(branch, (half, _))| half <= 0x7fff && (branch != 2 || next == 0))
        .map(|(_, (half, parity))| {
            let mixed = (half << 1) | parity;
            let high = (mixed >> 8) as u8;
            let low = high ^ (high >> 7);
            let original_high = mixed as u8 ^ (low << 1) ^ low;
            u16::from_be_bytes([original_high, low])
        })
        .chain((random_u16(0) == next).then_some(22026))
        .filter(move |&seed| random_u16(seed) == next)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reverse_matches_every_seed_including_resets() {
        let mut forward = vec![vec![]; 65536];
        for seed in 0..=u16::MAX {
            forward[random_u16(seed) as usize].push(seed);
        }
        for (next, want) in forward.into_iter().enumerate() {
            let mut got: Vec<_> = previous(next as u16).collect();
            got.sort_unstable();
            assert_eq!(got, want, "seed {next:#06x}");
        }
    }
}

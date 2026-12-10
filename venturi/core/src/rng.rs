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

/// Period of the main `random_u16` cycle that seed `0` lies on.
pub const RNG_CYCLE_LEN: u32 = 65114;

fn cycle_table() -> &'static [u32] {
    static TABLE: std::sync::OnceLock<Vec<u32>> = std::sync::OnceLock::new();
    TABLE.get_or_init(|| {
        let mut t = vec![u32::MAX; 65536];
        let mut s = 0u16;
        let mut i = 0u32;
        while t[s as usize] == u32::MAX {
            t[s as usize] = i;
            i += 1;
            s = random_u16(s);
        }
        t
    })
}

/// Position of `seed` on the main RNG cycle (`0` = seed `0`), i.e. how many
/// `random_u16` calls separate seed `0` from `seed`. Off-cycle seeds (the
/// `22026` reset and the handful of tail seeds that only feed into the cycle)
/// return `None`.
pub fn cycle_index(seed: u16) -> Option<u32> {
    let i = cycle_table()[seed as usize];
    (i != u32::MAX).then_some(i)
}

/// Number of `random_u16` calls from `from` forward to `to` along the main
/// cycle (`0..RNG_CYCLE_LEN`), or `None` if either seed is off-cycle.
pub fn calls_between(from: u16, to: u16) -> Option<u32> {
    let (a, b) = (cycle_index(from)?, cycle_index(to)?);
    Some((b + RNG_CYCLE_LEN - a) % RNG_CYCLE_LEN)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cycle_index_counts_calls_and_wraps() {
        assert_eq!(cycle_index(0), Some(0));
        let mut s = 0u16;
        for _ in 0..37 {
            s = random_u16(s);
        }
        assert_eq!(cycle_index(s), Some(37));
        assert_eq!(calls_between(0, s), Some(37));
        assert_eq!(calls_between(s, 0), Some(RNG_CYCLE_LEN - 37));
        let on = (0..=u16::MAX).filter(|&x| cycle_index(x).is_some()).count() as u32;
        assert_eq!(on, RNG_CYCLE_LEN, "main cycle period");
    }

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

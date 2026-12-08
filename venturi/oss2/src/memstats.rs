//! Process memory diagnostics: RSS, and the glibc heap's own accounting
//! (`mallinfo2`): bytes in use by live allocations vs bytes the allocator
//! holds free (fragmentation), so `stats.json` can tell a leak from a
//! fragmented heap. `trim` hands free heap pages back to the OS
//! (`malloc_trim(0)`, which since glibc 2.8 also releases whole free pages
//! in the middle of the heap, not only its top).

/// Resident set size of this process, in bytes.
pub fn rss() -> u64 {
    std::fs::read_to_string("/proc/self/statm").ok().and_then(|t| t.split_whitespace().nth(1)?.parse::<u64>().ok()).map_or(0, |p| p * 4096)
}

/// The allocator's view of the heap, in bytes.
#[derive(Clone, Copy, Debug, Default)]
pub struct Heap {
    /// Obtained with `brk`/`sbrk` and per-thread arena heaps (not mmapped chunks).
    pub arena: usize,
    /// Held in individually mmapped chunks (large allocations).
    pub mmap: usize,
    /// In live allocations (excluding mmapped chunks).
    pub in_use: usize,
    /// Free inside the arenas (fragmentation, and the reusable top).
    pub free: usize,
}

#[cfg(all(target_os = "linux", target_env = "gnu"))]
mod sys {
    #[repr(C)]
    #[derive(Default)]
    pub struct Mallinfo2 {
        pub arena: usize,
        pub ordblks: usize,
        pub smblks: usize,
        pub hblks: usize,
        pub hblkhd: usize,
        pub usmblks: usize,
        pub fsmblks: usize,
        pub uordblks: usize,
        pub fordblks: usize,
        pub keepcost: usize,
    }
    unsafe extern "C" {
        pub fn mallinfo2() -> Mallinfo2;
        pub fn malloc_trim(pad: usize) -> i32;
    }
}

/// The heap's accounting (glibc only).
pub fn heap() -> Option<Heap> {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    {
        // SAFETY: a plain query of the allocator, no arguments.
        let m = unsafe { sys::mallinfo2() };
        Some(Heap { arena: m.arena, mmap: m.hblkhd, in_use: m.uordblks, free: m.fordblks })
    }
    #[cfg(not(all(target_os = "linux", target_env = "gnu")))]
    {
        None
    }
}

/// Returns free heap pages to the OS; true if any were (glibc only).
pub fn trim() -> bool {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    {
        // SAFETY: thread-safe allocator call; 0 keeps no padding at the top.
        unsafe { sys::malloc_trim(0) != 0 }
    }
    #[cfg(not(all(target_os = "linux", target_env = "gnu")))]
    {
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn heap_accounts_a_live_allocation_and_trim_is_safe() {
        let before = heap();
        let v: Vec<u8> = vec![1; 300_000];
        let after = heap();
        if let (Some(b), Some(a)) = (before, after) {
            // A 300 KB block is in use (in an arena or in an mmapped chunk).
            assert!(a.in_use + a.mmap >= b.in_use + b.mmap + 290_000 || a.mmap > b.mmap, "{b:?} -> {a:?}");
        }
        drop(v);
        let _ = trim();
        assert!(rss() > 0);
    }
}

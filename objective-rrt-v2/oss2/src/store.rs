//! Save states kept small: the 4 KB pages that differ from a reference state,
//! each as its index and the XOR, LZ4-compressed. Each area (level * 256 +
//! area) has its own reference, the first state saved there: a state in
//! another level differs from the castle grounds in almost every page
//! (objective-rrt's `store.rs` does the same).
//!
//! A packed save: u16 reference index, u32 uncompressed length, LZ4 data.
//!
//! The hot paths never materialise a 7.7 MB state
//! (`docs/SAVESTATE_CELL_OPTIMIZATION.md`):
//! - [`Packer::pack_game`] diffs a live game through a per-thread buffer
//!   instead of `game.save_state()` (a fresh 7.7 MB allocation per checkpoint);
//! - [`Packer::restore_into`] uses Linux 6.7+ `UFFD_FEATURE_WP_ASYNC` +
//!   `PAGEMAP_SCAN` (`DirtyWindow`) on same-zone restores to revert ONLY the
//!   ~60–120 dirty 4 KB pages (`~300 KB`) instead of copying all `7.74 MB`,
//!   falling back seamlessly to `game.load_state(&reference)` when switching
//!   zones or when `game` already owns a `userfaultfd` tracker (`EBUSY`).

use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, RwLock};

use anyhow::{Result, bail};
use sm64_binds::{SM64Game, SaveState};

const PAGE: usize = 4096;
/// `SaveState` header (sm64-binds `save_state.rs`): magic, format, build id,
/// stack length (u32 at 32), heap length (u64 at 36); then the stack, then the heap.
const HEADER: usize = 44;

static NEXT_PACKER_ID: AtomicU64 = AtomicU64::new(1);

fn dirty_restore_enabled() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    // Direct 7.74 MB memcpy + page XOR (355 µs) beats UFFD_WP_ASYNC + PAGEMAP_SCAN
    // (408–1339 µs across ~100 scattered dirty pages) on x86-64 Linux; keep
    // DirtyWindow opt-in via `OSS_DIRTY_RESTORE=1` for A/B experiments.
    *ON.get_or_init(|| std::env::var("OSS_DIRTY_RESTORE").as_deref() == Ok("1"))
}

// ---------------------------------------------------------------------------
// Linux 6.7+ Dirty-Page Window (`UFFD_FEATURE_WP_ASYNC` + `PAGEMAP_SCAN`)
// ---------------------------------------------------------------------------

#[cfg(target_os = "linux")]
mod dirty {
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};

    const SYS_USERFAULTFD: isize = 323; // x86_64 Linux
    const O_RDONLY: i32 = 0;
    const O_NONBLOCK: i32 = 0o4000;
    const O_CLOEXEC: i32 = 0o2000000;
    const MADV_NOHUGEPAGE: i32 = 15;

    const UFFD_API: u64 = 0xAA;
    const UFFD_USER_MODE_ONLY: i32 = 1;
    const UFFD_FEATURE_WP_UNPOPULATED: u64 = 1 << 13;
    const UFFD_FEATURE_WP_ASYNC: u64 = 1 << 15;
    const UFFDIO_REGISTER_MODE_WP: u64 = 1 << 1;
    const UFFDIO_WRITEPROTECT_MODE_WP: u64 = 1 << 0;

    const UFFDIO_API: usize = 0xc018_aa3f;
    const UFFDIO_REGISTER: usize = 0xc020_aa00;
    const UFFDIO_WRITEPROTECT: usize = 0xc018_aa06;
    const PAGEMAP_SCAN: usize = 0xc060_6610;

    const PAGE_IS_WRITTEN: u64 = 1 << 1;
    const PM_SCAN_WP_MATCHING: u64 = 1 << 0;
    const PM_SCAN_CHECK_WPASYNC: u64 = 1 << 1;

    #[repr(C)]
    struct UffdioApi {
        api: u64,
        features: u64,
        ioctls: u64,
    }
    #[repr(C)]
    struct UffdioRange {
        start: u64,
        len: u64,
    }
    #[repr(C)]
    struct UffdioRegister {
        range: UffdioRange,
        mode: u64,
        ioctls: u64,
    }
    #[repr(C)]
    struct UffdioWriteprotect {
        range: UffdioRange,
        mode: u64,
    }
    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct PageRegion {
        start: u64,
        end: u64,
        categories: u64,
    }
    #[repr(C)]
    struct PmScanArg {
        size: u64,
        flags: u64,
        start: u64,
        end: u64,
        walk_end: u64,
        vec: u64,
        vec_len: u64,
        max_pages: u64,
        category_inverted: u64,
        category_mask: u64,
        category_anyof_mask: u64,
        return_mask: u64,
    }

    unsafe extern "C" {
        fn syscall(num: isize, ...) -> isize;
        fn open(path: *const i8, oflag: i32, ...) -> i32;
        fn ioctl(fd: i32, request: usize, ...) -> i32;
        fn madvise(addr: *mut core::ffi::c_void, len: usize, advice: i32) -> i32;
    }

    fn do_ioctl<T>(fd: &OwnedFd, req: usize, arg: &mut T) -> Result<i32, ()> {
        let r = unsafe { ioctl(fd.as_raw_fd(), req, arg as *mut T) };
        if r < 0 { Err(()) } else { Ok(r) }
    }

    pub struct DirtyWindow {
        uffd: OwnedFd,
        pagemap: OwnedFd,
        base: usize,
        len: usize,
        regions: Vec<PageRegion>,
    }

    impl DirtyWindow {
        pub fn new(base: usize, len: usize) -> Option<Self> {
            if !cfg!(target_arch = "x86_64") || base % 4096 != 0 || len % 4096 != 0 || len == 0 {
                return None;
            }
            let fd = unsafe { syscall(SYS_USERFAULTFD, O_CLOEXEC | O_NONBLOCK | UFFD_USER_MODE_ONLY) };
            if fd < 0 {
                return None;
            }
            let uffd = unsafe { OwnedFd::from_raw_fd(fd as i32) };
            let mut api = UffdioApi {
                api: UFFD_API,
                features: UFFD_FEATURE_WP_ASYNC | UFFD_FEATURE_WP_UNPOPULATED,
                ioctls: 0,
            };
            do_ioctl(&uffd, UFFDIO_API, &mut api).ok()?;
            let pm = unsafe { open(c"/proc/self/pagemap".as_ptr(), O_RDONLY | O_CLOEXEC) };
            if pm < 0 {
                return None;
            }
            let pagemap = unsafe { OwnedFd::from_raw_fd(pm) };
            unsafe { madvise(base as *mut core::ffi::c_void, len, MADV_NOHUGEPAGE) };
            let mut reg = UffdioRegister {
                range: UffdioRange { start: base as u64, len: len as u64 },
                mode: UFFDIO_REGISTER_MODE_WP,
                ioctls: 0,
            };
            // Fails cleanly with EBUSY if sm64-binds already registered a tracker on this game.
            do_ioctl(&uffd, UFFDIO_REGISTER, &mut reg).ok()?;
            let w = Self { uffd, pagemap, base, len, regions: vec![PageRegion::default(); 256] };
            w.protect(0, len).ok()?;
            Some(w)
        }

        pub fn covers(&self, base: usize, len: usize) -> bool {
            self.base == base && self.len == len
        }

        pub fn protect(&self, start: usize, end: usize) -> Result<(), ()> {
            if end <= start {
                return Ok(());
            }
            let mut wp = UffdioWriteprotect {
                range: UffdioRange { start: (self.base + start) as u64, len: (end - start) as u64 },
                mode: UFFDIO_WRITEPROTECT_MODE_WP,
            };
            do_ioctl(&self.uffd, UFFDIO_WRITEPROTECT, &mut wp).map(|_| ())
        }

        pub fn take_written(&mut self, out: &mut Vec<(usize, usize)>) -> Result<(), ()> {
            out.clear();
            let end = (self.base + self.len) as u64;
            let mut start = self.base as u64;
            while start < end {
                let mut arg = PmScanArg {
                    size: std::mem::size_of::<PmScanArg>() as u64,
                    flags: PM_SCAN_WP_MATCHING | PM_SCAN_CHECK_WPASYNC,
                    start,
                    end,
                    walk_end: 0,
                    vec: self.regions.as_mut_ptr() as u64,
                    vec_len: self.regions.len() as u64,
                    max_pages: 0,
                    category_inverted: 0,
                    category_mask: PAGE_IS_WRITTEN,
                    category_anyof_mask: 0,
                    return_mask: PAGE_IS_WRITTEN,
                };
                let n = do_ioctl(&self.pagemap, PAGEMAP_SCAN, &mut arg)? as usize;
                for r in &self.regions[..n] {
                    out.push((r.start as usize - self.base, r.end as usize - self.base));
                }
                if arg.walk_end <= start {
                    return Err(());
                }
                start = arg.walk_end;
            }
            Ok(())
        }
    }
}

#[cfg(not(target_os = "linux"))]
mod dirty {
    pub struct DirtyWindow;
    impl DirtyWindow {
        pub fn new(_base: usize, _len: usize) -> Option<Self> {
            None
        }
        pub fn covers(&self, _base: usize, _len: usize) -> bool {
            false
        }
        pub fn protect(&self, _start: usize, _end: usize) -> Result<(), ()> {
            Ok(())
        }
        pub fn take_written(&mut self, _out: &mut Vec<(usize, usize)>) -> Result<(), ()> {
            Err(())
        }
    }
}

struct TrackedGame {
    packer_id: u64,
    ref_id: u16,
    /// `None` = failed registration (e.g., `EBUSY` on `w.ga.tmp`); never retry.
    window: Option<dirty::DirtyWindow>,
    /// Linear-memory `[start, end)` byte ranges written by the previous `restore_into`.
    last_patched: Vec<(usize, usize)>,
}

thread_local! {
    // Per-thread buffers: big short-lived allocations fragment the heap
    // (RSS was 4x the saves without them).
    static SCRATCH: RefCell<(Vec<u8>, Vec<u8>)> = Default::default();
    /// A live game's state bytes, for [`Packer::pack_game`].
    static STATE: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };
    /// Per-game dirty-page window for incremental same-zone `restore_into`.
    static WINDOWS: RefCell<HashMap<usize, TrackedGame>> = RefCell::new(HashMap::new());
    static WRITTEN_SCRATCH: RefCell<Vec<(usize, usize)>> = const { RefCell::new(Vec::new()) };
    static TOUCHED_SCRATCH: RefCell<Vec<(usize, usize)>> = const { RefCell::new(Vec::new()) };
}

pub struct Packer {
    id: u64,
    refs: RwLock<(Vec<Arc<SaveState>>, HashMap<u32, u16>)>,
}

/// The pieces of save-state bytes `[at, at + len)` in a game's linear memory:
/// `(offset into the range, memory address, length)`. The header has no
/// place in memory; the stack is at 0, the heap at the end of the read-only
/// data (`ro_end`).
fn mem_pieces(at: usize, len: usize, stack_len: usize, ro_end: usize) -> impl Iterator<Item = (usize, usize, usize)> {
    let (start, end) = (at.max(HEADER), at + len);
    let stack_end = HEADER + stack_len;
    let stack = (start < stack_end.min(end)).then(|| (start - at, start - HEADER, stack_end.min(end) - start));
    let hs = start.max(stack_end);
    let heap = (hs < end).then(|| (hs - at, ro_end + (hs - stack_end), end - hs));
    stack.into_iter().chain(heap)
}

/// Copies `[addr, addr + len)` from `refb` (save-state bytes: header + stack + heap)
/// back into `dst` (linear memory), skipping constant `.rodata` (`stack_len..ro_end`).
fn revert_mem_range(dst: &mut [u8], refb: &[u8], stack_len: usize, ro_end: usize, start: usize, end: usize) {
    let end = end.min(dst.len());
    if start < stack_len.min(end) {
        let e = stack_len.min(end);
        dst[start..e].copy_from_slice(&refb[HEADER + start..HEADER + e]);
    }
    let hs = start.max(ro_end);
    if hs < end {
        let off = HEADER + stack_len + (hs - ro_end);
        let len = (end - hs).min(refb.len().saturating_sub(off));
        if len > 0 {
            dst[hs..hs + len].copy_from_slice(&refb[off..off + len]);
        }
    }
}

impl Packer {
    /// `reference` is reference 0, used for `zone` (and for nothing else).
    pub fn new(reference: &SaveState, zone: u32) -> Packer {
        let refs = (vec![Arc::new(reference.clone())], HashMap::from([(zone, 0)]));
        Packer { id: NEXT_PACKER_ID.fetch_add(1, Ordering::Relaxed), refs: RwLock::new(refs) }
    }

    /// The reference for `zone`, made from `s` if the area has none yet.
    fn reference(&self, zone: u32, s: &[u8]) -> (u16, Arc<SaveState>) {
        {
            let r = self.refs.read().unwrap();
            if let Some(&i) = r.1.get(&zone) {
                return (i, r.0[i as usize].clone());
            }
        }
        let mut r = self.refs.write().unwrap();
        if let Some(&i) = r.1.get(&zone) {
            return (i, r.0[i as usize].clone());
        }
        let i = r.0.len() as u16;
        r.0.push(Arc::new(SaveState::from_bytes(s.to_vec()).expect("a state's own bytes")));
        r.1.insert(zone, i);
        (i, r.0[i as usize].clone())
    }

    /// Number of references held (one per area seen), and their bytes.
    pub fn references(&self) -> (usize, usize) {
        let r = self.refs.read().unwrap();
        (r.0.len(), r.0.iter().map(|b| b.as_bytes().len()).sum())
    }

    pub fn pack(&self, s: &SaveState, zone: u32) -> Box<[u8]> {
        self.pack_bytes(s.as_bytes(), zone)
    }

    /// [`Packer::pack`] of `game.save_state()`, bit for bit, without allocating
    /// the state: its bytes (reference 0's header, the stack, then the heap)
    /// are gathered into a per-thread buffer. Falls back to `save_state()`
    /// when the game's layout doesn't match that header.
    pub fn pack_game(&self, game: &SM64Game, zone: u32) -> Box<[u8]> {
        let header: [u8; HEADER] = {
            let r = self.refs.read().unwrap();
            r.0[0].as_bytes()[..HEADER].try_into().unwrap()
        };
        let ro = game.read_only_memory();
        STATE.with_borrow_mut(|buf| {
            let fits = game.with_memory(|m| {
                let (stack, heap) = (&m[..ro.start.min(m.len())], &m[ro.end.min(m.len())..]);
                let ok = u32::from_le_bytes(header[32..36].try_into().unwrap()) as usize == stack.len()
                    && u64::from_le_bytes(header[36..44].try_into().unwrap()) as usize == heap.len();
                if ok {
                    buf.clear();
                    buf.reserve(HEADER + stack.len() + heap.len());
                    buf.extend_from_slice(&header);
                    buf.extend_from_slice(stack);
                    buf.extend_from_slice(heap);
                }
                ok
            });
            if fits { self.pack_bytes(buf, zone) } else { self.pack(&game.save_state(), zone) }
        })
    }

    fn pack_bytes(&self, s: &[u8], zone: u32) -> Box<[u8]> {
        let (id, reference) = self.reference(zone, s);
        SCRATCH.with_borrow_mut(|(out, z)| {
            out.clear();
            for (i, (a, b)) in s.chunks(PAGE).zip(reference.as_bytes().chunks(PAGE)).enumerate() {
                if a != b {
                    out.extend((i as u32).to_le_bytes());
                    out.extend(a.iter().zip(b).map(|(a, b)| a ^ b));
                }
            }
            z.resize(6 + lz4_flex::block::get_maximum_output_size(out.len()), 0);
            z[..2].copy_from_slice(&id.to_le_bytes());
            z[2..6].copy_from_slice(&(out.len() as u32).to_le_bytes());
            let n = lz4_flex::block::compress_into(out, &mut z[6..]).unwrap();
            z[..6 + n].into()
        })
    }

    fn reference_of(&self, save: &[u8]) -> Result<(u16, Arc<SaveState>)> {
        let id = u16::from_le_bytes(save[..2].try_into()?);
        let r = self.refs.read().unwrap();
        let Some(b) = r.0.get(id as usize) else { bail!("save refers to reference {id}, which does not exist") };
        Ok((id, b.clone()))
    }

    /// Calls `page(at, xor)` for each page of the decompressed diff of `save`
    /// (`at` its byte offset in the state, `xor` its XOR against the reference).
    fn pages(save: &[u8], state_len: usize, mut page: impl FnMut(usize, &[u8]) -> Result<()>) -> Result<()> {
        SCRATCH.with_borrow_mut(|(x, _)| -> Result<()> {
            x.resize(u32::from_le_bytes(save[2..6].try_into()?) as usize, 0);
            lz4_flex::block::decompress_into(&save[6..], x)?;
            let mut rest = x.as_slice();
            while !rest.is_empty() {
                let idx = u32::from_le_bytes(rest[..4].try_into()?);
                let at = idx as usize * PAGE;
                if at >= state_len {
                    bail!("save page {idx} is past the end of its reference");
                }
                let len = PAGE.min(state_len - at);
                page(at, &rest[4..4 + len])?;
                rest = &rest[4 + len..];
            }
            Ok(())
        })
    }

    pub fn unpack(&self, save: &[u8]) -> Result<SaveState> {
        let (_, reference) = self.reference_of(save)?;
        let mut bytes = reference.as_bytes().to_vec();
        Self::pages(save, bytes.len(), |at, x| {
            for (b, x) in bytes[at..at + x.len()].iter_mut().zip(x) {
                *b ^= x;
            }
            Ok(())
        })?;
        SaveState::from_bytes(bytes)
    }

    /// Makes `game` the state `save` packs (as `game.load_state(&unpack(save))`,
    /// bit for bit). On same-zone restores on Linux 6.7+, uses `DirtyWindow`
    /// (`PAGEMAP_SCAN`) to revert only the ~60–120 dirty 4 KB pages instead of
    /// copying all 7.74 MB; falls back seamlessly to `game.load_state(&reference)`.
    pub fn restore_into(&self, game: &mut SM64Game, save: &[u8]) -> Result<()> {
        let (ref_id, reference) = self.reference_of(save)?;
        let refb = reference.as_bytes();
        let stack_len = u32::from_le_bytes(refb[32..36].try_into()?) as usize;
        let ro_end = game.read_only_memory().end;
        let expected_mem_len = ro_end + (refb.len() - HEADER - stack_len);

        // Fast path: incremental dirty-window restore when `game` already holds
        // this exact `(packer_id, ref_id)` and has an active `DirtyWindow`.
        if dirty_restore_enabled() {
            let mut fast_ok = false;
            {
                let (store, _, memory) = game.wasm_parts();
                let view = memory.view(store);
                // SAFETY: exclusive `&mut SM64Game` borrow, no grow inside this block.
                let mem = unsafe { view.data_unchecked_mut() };
                let base = mem.as_ptr() as usize;
                let mlen = mem.len();
                if mlen == expected_mem_len {
                    WINDOWS.with_borrow_mut(|map| -> Result<()> {
                        if let Some(tg) = map.get_mut(&base)
                            && tg.packer_id == self.id
                            && tg.ref_id == ref_id
                            && let Some(win) = tg.window.as_mut()
                            && win.covers(base, mlen)
                        {
                            let mut err = false;
                            WRITTEN_SCRATCH.with_borrow_mut(|written| {
                                if win.take_written(written).is_err() {
                                    err = true;
                                    return;
                                }
                                TOUCHED_SCRATCH.with_borrow_mut(|touched| {
                                    touched.clear();
                                    // Revert every page written since last restore OR patched by previous save.
                                    for &(s, e) in written.iter() {
                                        revert_mem_range(mem, refb, stack_len, ro_end, s, e);
                                        touched.push((s, e));
                                    }
                                    for &(s, e) in tg.last_patched.iter() {
                                        revert_mem_range(mem, refb, stack_len, ro_end, s, e);
                                        touched.push((s - (s % PAGE), e.next_multiple_of(PAGE).min(mlen)));
                                    }
                                    tg.last_patched.clear();
                                    let mut buf = [0u8; PAGE];
                                    let res = Self::pages(save, refb.len(), |at, x| {
                                        let page = &mut buf[..x.len()];
                                        for ((p, r), x) in page.iter_mut().zip(&refb[at..at + x.len()]).zip(x) {
                                            *p = r ^ x;
                                        }
                                        for (off, addr, len) in mem_pieces(at, x.len(), stack_len, ro_end) {
                                            mem[addr..addr + len].copy_from_slice(&page[off..off + len]);
                                            tg.last_patched.push((addr, addr + len));
                                            touched.push((addr - (addr % PAGE), (addr + len).next_multiple_of(PAGE).min(mlen)));
                                        }
                                        Ok(())
                                    });
                                    if res.is_err() {
                                        err = true;
                                        return;
                                    }
                                    // Merge overlapping page ranges and re-protect only touched pages.
                                    touched.sort_unstable();
                                    let mut cur: Option<(usize, usize)> = None;
                                    for &(s, e) in touched.iter() {
                                        match cur {
                                            Some((cs, ce)) if s <= ce => cur = Some((cs, ce.max(e))),
                                            Some((cs, ce)) => {
                                                if win.protect(cs, ce).is_err() {
                                                    err = true;
                                                    break;
                                                }
                                                cur = Some((s, e));
                                            }
                                            None => cur = Some((s, e)),
                                        }
                                    }
                                    if !err && let Some((cs, ce)) = cur && win.protect(cs, ce).is_err() {
                                        err = true;
                                    }
                                });
                            });
                            if err {
                                tg.window = None;
                            } else {
                                fast_ok = true;
                            }
                        }
                        Ok(())
                    })?;
                }
            }
            if fast_ok {
                return Ok(());
            }
        }

        // Full path: load reference + write dirty pages, then (re-)arm DirtyWindow.
        game.load_state(&reference)?;
        let (store, _, memory) = game.wasm_parts();
        let view = memory.view(store);
        // SAFETY: exclusive `&mut SM64Game`, no memory growth after `load_state`.
        let mem = unsafe { view.data_unchecked_mut() };
        let base = mem.as_ptr() as usize;
        let mlen = mem.len();
        let mut patched = Vec::new();
        let mut buf = [0u8; PAGE];
        Self::pages(save, refb.len(), |at, x| {
            let page = &mut buf[..x.len()];
            for ((p, r), x) in page.iter_mut().zip(&refb[at..at + x.len()]).zip(x) {
                *p = r ^ x;
            }
            for (off, addr, len) in mem_pieces(at, x.len(), stack_len, ro_end) {
                mem[addr..addr + len].copy_from_slice(&page[off..off + len]);
                patched.push((addr, addr + len));
            }
            Ok(())
        })?;

        if dirty_restore_enabled() {
            WINDOWS.with_borrow_mut(|map| {
                // Keep thread-local table bounded if many transient games are created.
                if map.len() > 64 && !map.contains_key(&base) {
                    map.clear();
                }
                match map.get_mut(&base) {
                    Some(tg) => {
                        tg.packer_id = self.id;
                        tg.ref_id = ref_id;
                        tg.last_patched = patched;
                        if let Some(win) = tg.window.as_mut() {
                            if !win.covers(base, mlen) || win.protect(0, mlen).is_err() {
                                tg.window = dirty::DirtyWindow::new(base, mlen);
                            }
                        }
                    }
                    None => {
                        let window = dirty::DirtyWindow::new(base, mlen);
                        map.insert(base, TrackedGame { packer_id: self.id, ref_id, window, last_patched: patched });
                    }
                }
            });
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mem_pieces_skip_the_header_and_split_at_the_stack_end() {
        let (stack, ro_end) = (65536usize, 0x7b4620usize);
        assert_eq!(mem_pieces(0, PAGE, stack, ro_end).collect::<Vec<_>>(), vec![(HEADER, 0, PAGE - HEADER)]);
        let at = 16 * PAGE;
        assert_eq!(mem_pieces(at, PAGE, stack, ro_end).collect::<Vec<_>>(), vec![(0, at - HEADER, 44), (44, ro_end, PAGE - 44)]);
        let at = 100 * PAGE;
        assert_eq!(mem_pieces(at, PAGE, stack, ro_end).collect::<Vec<_>>(), vec![(0, ro_end + at - HEADER - stack, PAGE)]);
        assert_eq!(mem_pieces(at, 100, stack, ro_end).collect::<Vec<_>>(), vec![(0, ro_end + at - HEADER - stack, 100)]);
    }
}

//! Cooperative cancellation for long worker jobs (v98).
//!
//! A search's async worker threads each run one job at a time (a GA attempt,
//! a route carry/repair, a guide transplant). When the search deadline hits,
//! the coordinator stops handing out jobs and joins the workers, so a single
//! long job used to keep one thread at 100% CPU long after the deadline
//! (`HANG_EVIDENCE.txt`, v96 `run_sl100c_precloning_5m`: 8m22s of spin while
//! the main thread sat in `join`).
//!
//! The coordinator now owns one `Arc<AtomicBool>` per round; every worker
//! thread [`install`]s it, and the long loops poll [`requested`] at their
//! generation / commit / frame boundaries and wind down with the inputs
//! played so far (every prefix they return is a real, replayable rollout).
//! Threads with nothing installed (the main thread, tests, tools) always see
//! `false`, so behaviour outside async workers is unchanged.

use std::cell::RefCell;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

thread_local! {
    static STOP: RefCell<Option<Arc<AtomicBool>>> = const { RefCell::new(None) };
}

/// Restores the previously installed flag (usually none) when dropped.
#[must_use = "the flag is uninstalled when the guard is dropped"]
pub struct StopGuard {
    prev: Option<Arc<AtomicBool>>,
}

impl Drop for StopGuard {
    fn drop(&mut self) {
        let prev = self.prev.take();
        STOP.with(|s| *s.borrow_mut() = prev);
    }
}

/// Makes `flag` this thread's stop flag until the guard is dropped.
pub fn install(flag: Arc<AtomicBool>) -> StopGuard {
    let prev = STOP.with(|s| s.borrow_mut().replace(flag));
    StopGuard { prev }
}

/// Whether this thread's job was asked to stop (`false` with nothing installed).
#[inline]
pub fn requested() -> bool {
    STOP.with(|s| s.borrow().as_ref().is_some_and(|f| f.load(Ordering::Relaxed)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cancel_flag_is_thread_local_and_guard_restores() {
        assert!(!requested(), "nothing installed: never stopped");
        let flag = Arc::new(AtomicBool::new(false));
        {
            let _g = install(flag.clone());
            assert!(!requested());
            flag.store(true, Ordering::Relaxed);
            assert!(requested());
            // Another thread without the flag installed is unaffected.
            assert!(!std::thread::spawn(requested).join().unwrap());
        }
        assert!(!requested(), "guard drop must uninstall the flag");
    }

    #[test]
    fn cancel_flag_stops_a_worker_loop_promptly() {
        // A worker spinning in an unbounded job loop exits within one poll
        // of the coordinator raising the flag (the v96 post-deadline spin).
        let flag = Arc::new(AtomicBool::new(false));
        let f2 = flag.clone();
        let h = std::thread::spawn(move || {
            let _g = install(f2);
            let mut iters = 0u64;
            while !requested() {
                iters = iters.wrapping_add(1);
                std::hint::spin_loop();
            }
            iters
        });
        std::thread::sleep(std::time::Duration::from_millis(20));
        let t0 = std::time::Instant::now();
        flag.store(true, Ordering::Relaxed);
        h.join().unwrap();
        assert!(t0.elapsed() < std::time::Duration::from_secs(2), "worker must exit promptly");
    }
}

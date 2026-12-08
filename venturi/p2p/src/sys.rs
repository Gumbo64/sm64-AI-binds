//! Friendly resource defaults for `venturi-p2p` (the `atlas_search` binary keeps
//! its own): threads, OS priority and the save-state RAM budget.
//!
//! Linux and the generic unix `setpriority` path are tested; the macOS
//! (`sysctl`) and Windows (`kernel32`) branches are small and untested.

use anyhow::{Result, bail};

/// `--threads`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Threads {
    Auto,
    All,
    N(usize),
}

pub fn parse_threads(s: &str) -> Result<Threads> {
    Ok(match s {
        "auto" => Threads::Auto,
        "all" => Threads::All,
        n => match n.parse::<usize>() {
            Ok(n) if n >= 1 => Threads::N(n),
            _ => bail!("--threads takes auto, all or a number >= 1, got {s:?}"),
        },
    })
}

/// Threads for `cores` cores: all but one on machines with 4 or more (so a
/// laptop or desktop stays responsive), all of them below that.
pub fn auto_threads(cores: usize) -> usize {
    if cores >= 4 { cores - 1 } else { cores.max(1) }
}

pub fn threads_for(t: Threads, cores: usize) -> usize {
    match t {
        Threads::Auto => auto_threads(cores),
        Threads::All => cores.max(1),
        Threads::N(n) => n,
    }
}

pub fn cores() -> usize {
    std::thread::available_parallelism().map_or(1, |n| n.get())
}

/// `--priority`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Priority {
    Low,
    Normal,
}

pub fn parse_priority(s: &str) -> Result<Priority> {
    match s {
        "low" => Ok(Priority::Low),
        "normal" => Ok(Priority::Normal),
        _ => bail!("--priority takes low or normal, got {s:?}"),
    }
}

/// Lowers this process's priority (nice +10 / below-normal class). Call
/// before starting threads: they inherit it on Linux. Best effort.
pub fn set_priority(p: Priority) {
    if p == Priority::Normal {
        return;
    }
    #[cfg(unix)]
    {
        // SAFETY: plain syscall, no pointers.
        unsafe { libc::setpriority(libc::PRIO_PROCESS, 0, 10) };
    }
    #[cfg(windows)]
    {
        unsafe extern "system" {
            fn GetCurrentProcess() -> isize;
            fn SetPriorityClass(h: isize, class: u32) -> i32;
        }
        const BELOW_NORMAL_PRIORITY_CLASS: u32 = 0x4000;
        // SAFETY: the pseudo-handle of this process and a documented class.
        unsafe { SetPriorityClass(GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS) };
    }
}

/// `clamp(ram_mb / 5, 128, 2048)`.
pub fn auto_budget_mb(ram_mb: u64) -> usize {
    (ram_mb / 5).clamp(128, 2048) as usize
}

/// `MemAvailable` in MB from /proc/meminfo text (`MemTotal` if absent).
pub fn parse_meminfo(t: &str) -> Option<u64> {
    let kb = |key: &str| t.lines().find_map(|l| l.strip_prefix(key)?.trim().strip_suffix("kB")?.trim().parse::<u64>().ok());
    kb("MemAvailable:").or_else(|| kb("MemTotal:")).map(|k| k / 1024)
}

/// A cgroup (container) memory limit in MB, if one is set.
#[cfg(target_os = "linux")]
fn cgroup_limit_mb() -> Option<u64> {
    for f in ["/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"] {
        if let Ok(s) = std::fs::read_to_string(f)
            && let Ok(b) = s.trim().parse::<u64>()
            && b < (1 << 50)
        {
            return Some(b / (1 << 20));
        }
    }
    None
}

/// Memory available to us in MB, if the system says.
pub fn available_ram_mb() -> Option<u64> {
    #[cfg(target_os = "linux")]
    {
        let sys = parse_meminfo(&std::fs::read_to_string("/proc/meminfo").ok()?)?;
        return Some(cgroup_limit_mb().map_or(sys, |c| c.min(sys)));
    }
    #[cfg(target_os = "macos")]
    {
        let o = std::process::Command::new("sysctl").args(["-n", "hw.memsize"]).output().ok()?;
        return Some(String::from_utf8_lossy(&o.stdout).trim().parse::<u64>().ok()? >> 20);
    }
    #[cfg(windows)]
    {
        #[repr(C)]
        struct MemStatus {
            len: u32,
            load: u32,
            total_phys: u64,
            avail_phys: u64,
            total_page: u64,
            avail_page: u64,
            total_virt: u64,
            avail_virt: u64,
            avail_ext: u64,
        }
        unsafe extern "system" {
            fn GlobalMemoryStatusEx(s: *mut MemStatus) -> i32;
        }
        let mut m = MemStatus { len: std::mem::size_of::<MemStatus>() as u32, load: 0, total_phys: 0, avail_phys: 0, total_page: 0, avail_page: 0, total_virt: 0, avail_virt: 0, avail_ext: 0 };
        // SAFETY: a correctly sized, initialised struct.
        return (unsafe { GlobalMemoryStatusEx(&mut m) } != 0).then(|| m.avail_phys >> 20);
    }
    #[allow(unreachable_code)]
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn thread_defaults() {
        assert_eq!([1, 2, 3, 4, 8, 16].map(auto_threads), [1, 2, 3, 3, 7, 15]);
        assert_eq!(threads_for(Threads::All, 8), 8);
        assert_eq!(threads_for(Threads::N(2), 64), 2);
        assert_eq!(parse_threads("auto").unwrap(), Threads::Auto);
        assert_eq!(parse_threads("all").unwrap(), Threads::All);
        assert_eq!(parse_threads("3").unwrap(), Threads::N(3));
        assert!(parse_threads("0").is_err() && parse_threads("many").is_err());
    }

    #[test]
    fn ram_budget_clamps() {
        assert_eq!([512, 2048, 4096, 16000, 32000, 128000].map(auto_budget_mb), [128, 409, 819, 2048, 2048, 2048]);
        assert_eq!(auto_budget_mb(0), 128);
    }

    #[test]
    fn meminfo_parsing() {
        let t = "MemTotal:       16384000 kB\nMemFree:  100 kB\nMemAvailable:    8192000 kB\n";
        assert_eq!(parse_meminfo(t), Some(8000));
        assert_eq!(parse_meminfo("MemTotal: 2048000 kB\n"), Some(2000));
        assert_eq!(parse_meminfo("garbage"), None);
        assert_eq!(parse_priority("low").unwrap(), Priority::Low);
        assert!(parse_priority("high").is_err());
    }
}

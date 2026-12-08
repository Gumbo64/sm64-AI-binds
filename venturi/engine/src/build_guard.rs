//! Refuse to run a release binary that is older than its own source.
//!
//! An unattended agent once ran a 09:10 `atlas_search` for seven hours while the
//! fixes it needed (grand-star export, route-swap restart) sat in `engine/src` from
//! 11:40. Every "bug" it hit was already fixed on disk. This check makes that
//! impossible to miss: at startup the binary compares its own mtime with the
//! newest `.rs` / `Cargo.toml` in the crates it is built from, and stops with a
//! one-line fix if the source is newer.
//!
//! - Skipped when the source tree is not on this machine (a shipped binary).
//! - Override (not recommended): `VENTURI_ALLOW_STALE=1`.

use std::path::{Path, PathBuf};
use std::time::SystemTime;

/// Workspace crates `atlas_search` / `atlas_audit` are built from (relative to the workspace root).
const CRATES: &[&str] = &["core", "search", "objectives", "scattershot", "spec", "venturi"];

/// Newest `.rs` / `Cargo.toml` under `root` (skipping `target/`), with its path.
fn newest(root: &Path, best: &mut Option<(SystemTime, PathBuf)>) {
    let Ok(rd) = std::fs::read_dir(root) else { return };
    for e in rd.flatten() {
        let p = e.path();
        let Ok(ft) = e.file_type() else { continue };
        if ft.is_dir() {
            let name = e.file_name();
            if name == "target" || name == ".git" || name == "runs" || name == "node_modules" {
                continue;
            }
            newest(&p, best);
        } else if ft.is_file() {
            let is_src = p.extension().is_some_and(|x| x == "rs") || p.file_name().is_some_and(|n| n == "Cargo.toml");
            if !is_src {
                continue;
            }
            if let Ok(m) = e.metadata().and_then(|m| m.modified()) {
                if best.as_ref().is_none_or(|(t, _)| m > *t) {
                    *best = Some((m, p));
                }
            }
        }
    }
}

/// `Some((seconds_stale, newest_source))` if `exe` is older than the source under `workspace`.
pub fn stale_by(exe: &Path, workspace: &Path, crates: &[&str]) -> Option<(u64, PathBuf)> {
    let exe_m = std::fs::metadata(exe).and_then(|m| m.modified()).ok()?;
    let mut best = None;
    for c in crates {
        newest(&workspace.join(c), &mut best);
    }
    let (src_m, src_p) = best?;
    let d = src_m.duration_since(exe_m).ok()?.as_secs();
    (d > 1).then_some((d, src_p))
}

/// Exit with a clear message if the running binary is older than its source.
pub fn enforce(bin: &str) {
    match crate::config::env_bool("VENTURI_ALLOW_STALE") {
        Ok(Some(true)) => return,
        Ok(_) => {}
        Err(e) => {
            eprintln!("\nERROR: {e}\n");
            std::process::exit(3);
        }
    }
    // venturi's manifest dir is baked in at compile time; the workspace is its parent.
    let ws = Path::new(env!("CARGO_MANIFEST_DIR")).parent().map(Path::to_path_buf);
    let (Some(ws), Ok(exe)) = (ws, std::env::current_exe()) else { return };
    if !ws.join("venturi").join("src").is_dir() {
        return; // shipped binary, no source here
    }
    if let Some((secs, src)) = stale_by(&exe, &ws, CRATES) {
        let rel = src.strip_prefix(&ws).unwrap_or(&src).display().to_string();
        eprintln!(
            "\nERROR: {bin} is STALE: {rel} is {secs}s newer than {}.\n\
             You would be running old code (fixed bugs come back, new flags are missing).\n\
             FIX:  cd {} && python3 tools/venturi_cli.py doctor --fix\n\
             (override, not recommended: VENTURI_ALLOW_STALE=1)\n",
            exe.display(),
            ws.display()
        );
        std::process::exit(3);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    fn touch(p: &Path, t: SystemTime) {
        std::fs::create_dir_all(p.parent().unwrap()).unwrap();
        std::fs::write(p, b"x").unwrap();
        std::fs::File::options().write(true).open(p).unwrap().set_modified(t).unwrap();
    }

    #[test]
    fn a_binary_older_than_its_source_is_stale_and_target_is_ignored() {
        let dir = std::env::temp_dir().join(format!("venturi_bg_{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let t0 = SystemTime::now() - Duration::from_secs(1000);
        let exe = dir.join("bin/atlas_search");
        touch(&exe, t0);
        // Older source: fresh.
        touch(&dir.join("engine/src/lib.rs"), t0 - Duration::from_secs(50));
        assert!(stale_by(&exe, &dir, &["venturi"]).is_none());
        // A newer file under target/ or a non-source file does not count.
        touch(&dir.join("venturi/target/x.rs"), t0 + Duration::from_secs(500));
        touch(&dir.join("venturi/notes.md"), t0 + Duration::from_secs(500));
        assert!(stale_by(&exe, &dir, &["venturi"]).is_none());
        // A newer .rs source: stale, and it names the file.
        touch(&dir.join("engine/src/speed.rs"), t0 + Duration::from_secs(300));
        let (secs, p) = stale_by(&exe, &dir, &["venturi"]).unwrap();
        assert!((299..=301).contains(&secs), "{secs}");
        assert!(p.ends_with("engine/src/speed.rs"));
        let _ = std::fs::remove_dir_all(&dir);
    }
}

//! Which game version (ROM) this process runs, and the version stamp on
//! everything it saves.
//!
//! One version per process: [`set`] is called when the ROM is loaded
//! ([`generator`], [`crate::check_layout`]) and picks the memory layout
//! ([`crate::layout::addrs`]); setting a different one later panics. Saved
//! data carries `"version": "us"|"jp"` (JSON) or a `game_version` file (run
//! directories whose other files are raw); data without one is US (all data
//! before JP support). Loading data of another version than the game's is an
//! error ([`check_saved`]), since inputs don't replay across versions.

use std::sync::atomic::{AtomicU8, Ordering};

use anyhow::{Context, Result, bail};
use sm64_binds::{RomVersion, SM64GameGenerator};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Version {
    Us,
    Jp,
}

impl Version {
    pub const ALL: [Version; 2] = [Version::Us, Version::Jp];

    /// `"us"` / `"jp"`: the spelling everywhere it is saved.
    pub fn as_str(self) -> &'static str {
        match self {
            Version::Us => "us",
            Version::Jp => "jp",
        }
    }

    /// `"us"` / `"jp"` (any case).
    pub fn parse(s: &str) -> Option<Version> {
        match s.to_ascii_lowercase().as_str() {
            "us" => Some(Version::Us),
            "jp" => Some(Version::Jp),
            _ => None,
        }
    }

    /// A saved stamp: missing = US (data from before JP support).
    pub fn from_saved(s: Option<&str>) -> Result<Version> {
        match s {
            None => Ok(Version::Us),
            Some(s) => Version::parse(s).with_context(|| format!("unknown game version {s:?} (us or jp)")),
        }
    }
}

impl std::fmt::Display for Version {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.as_str())
    }
}

impl From<RomVersion> for Version {
    fn from(v: RomVersion) -> Version {
        match v {
            RomVersion::Us => Version::Us,
            RomVersion::Jp => Version::Jp,
        }
    }
}

/// 0 = not set (US), else 1 + the version.
static CURRENT: AtomicU8 = AtomicU8::new(0);

/// The running game's version (US until [`set`]).
#[inline]
pub fn current() -> Version {
    if CURRENT.load(Ordering::Relaxed) == 2 { Version::Jp } else { Version::Us }
}

/// Whether a version was set (by a ROM, or adopted from loaded data).
pub fn is_set() -> bool {
    CURRENT.load(Ordering::Relaxed) != 0
}

/// Sets the process's game version; fails if another was set before: the
/// memory layout is one per process.
pub fn try_set(v: Version) -> Result<()> {
    let code = 1 + v as u8;
    if let Err(old) = CURRENT.compare_exchange(0, code, Ordering::Relaxed, Ordering::Relaxed)
        && old != code
    {
        bail!("the {v} game after the {} game (a ROM or saved data of that version): one game version per process", if old == 2 { "jp" } else { "us" });
    }
    Ok(())
}

/// [`try_set`], panicking on a mismatch.
pub fn set(v: Version) {
    try_set(v).unwrap_or_else(|e| panic!("{e}"));
}

/// The US ROM in the repository root (gitignored).
pub const US_ROM: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../baserom.us.z64");

/// The ROM to use when none is given: `SM64_ROM`, else the US ROM.
pub fn default_rom() -> String {
    crate::flags::var("SM64_ROM").ok().filter(|s| !s.is_empty()).unwrap_or_else(|| US_ROM.to_string())
}

/// A generator for the ROM at `path` (the version is detected from the ROM
/// and [`set`]). Prints the version, so logs say which game they are of.
pub fn generator(path: &str) -> Result<SM64GameGenerator> {
    let bytes = std::fs::read(path).with_context(|| format!("reading the ROM {path}"))?;
    generator_from_bytes(bytes)
}

/// Load a simulator without changing the process version (also used by guides).
/// Only the ABC Trials cartridge opts into a separate US-layout module.
/// Retail ROMs always follow sm64-binds' normal detection and digest checks.
pub fn simulator(bytes: Vec<u8>) -> Result<SM64GameGenerator> {
    if bytes.len() == 64 * 1024 * 1024
        && bytes[16..20] == 0xfd4f4fb8_u32.to_be_bytes()
        && let Some(path) = std::env::var_os("VENTURI_WASM_OVERRIDE")
    {
        let path = std::path::Path::new(&path);
        let wasm = std::fs::read(path).with_context(|| format!("reading {}", path.display()))?;
        let g = SM64GameGenerator::from_wasm(wasm)?;
        if g.get_version() != RomVersion::Us {
            bail!("ABC Trials requires a US-layout WASM");
        }
        eprintln!("ABC Trials simulator from {}", path.display());
        return Ok(g);
    }
    Ok(SM64GameGenerator::new(bytes)?)
}

/// [`generator`] from the ROM's bytes.
pub fn generator_from_bytes(bytes: Vec<u8>) -> Result<SM64GameGenerator> {
    let g = simulator(bytes)?;
    let v = Version::from(g.get_version());
    try_set(v)?;
    eprintln!("game version: {v}");
    Ok(g)
}

/// Fails unless data stamped `saved` (None = unstamped, US) is of the running
/// game's version. `what` names the data for the message. Before any ROM is
/// loaded the data's version is adopted (a ROM of another version then fails
/// to load, [`generator`]).
pub fn check_saved(saved: Option<&str>, what: &str) -> Result<()> {
    let v = Version::from_saved(saved).with_context(|| what.to_string())?;
    if !is_set() {
        return try_set(v).with_context(|| what.to_string());
    }
    if v != current() {
        bail!(
            "{what} is from the {v} game{} but this is the {} game: inputs and positions don't carry across versions",
            if saved.is_none() { " (no version stamp: US)" } else { "" },
            current()
        );
    }
    Ok(())
}

/// The file in a run directory that names its game version.
pub const DIR_FILE: &str = "game_version";

/// Writes `dir`/game_version (the running game's version). Fails, writing
/// nothing, if `dir` already holds another version's data: a game_version
/// file of that version, or (on JP) an unstamped run (US data: tree.bin or
/// summary.json without a stamp). Call it before writing anything else there.
pub fn stamp_dir(dir: &str) -> Result<()> {
    let file = format!("{dir}/{DIR_FILE}");
    match std::fs::read_to_string(&file) {
        Ok(s) => check_saved(Some(s.trim()), &format!("run {dir}"))?,
        Err(_) if ["tree.bin", "summary.json"].iter().any(|f| std::path::Path::new(&format!("{dir}/{f}")).exists()) => {
            check_saved(None, &format!("run {dir}"))?
        }
        Err(_) => {}
    }
    std::fs::create_dir_all(dir)?;
    std::fs::write(&file, format!("{}\n", current()))?;
    Ok(())
}

/// A run directory's version: its game_version file, else US.
pub fn of_dir(dir: &str) -> Result<Version> {
    match std::fs::read_to_string(format!("{dir}/{DIR_FILE}")) {
        Ok(s) => Version::from_saved(Some(s.trim())).with_context(|| format!("{dir}/{DIR_FILE}")),
        Err(_) => Ok(Version::Us),
    }
}

/// Fails unless the run directory `dir` is of the running game's version.
pub fn check_dir(dir: &str) -> Result<()> {
    let saved = std::fs::read_to_string(format!("{dir}/{DIR_FILE}")).ok();
    check_saved(saved.as_deref().map(str::trim), &format!("run {dir}"))
}

/// Which versions an objective (or spec) applies to: empty = every version.
pub fn applies(versions: &[Version]) -> bool {
    versions.is_empty() || versions.contains(&current())
}

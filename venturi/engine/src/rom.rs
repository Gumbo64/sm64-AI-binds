//! ROM bytes: `.z64`, `.v64` and `.n64` dumps (byte-swapped in memory, never
//! on disk), and discovery of a ROM by content when none is named.
//!
//! A candidate is accepted only if the SHA-1 of its z64 bytes is a known
//! retail one ([`RomVersion::detect`]); the file name never counts.

use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, Ordering};

use sm64_binds::RomVersion;

/// Both retail ROMs are 8 MiB in every byte order.
pub const ROM_LEN: u64 = 0x80_0000;

/// A ROM dump's byte order, from its first four bytes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Format {
    /// Big-endian, `80 37 12 40`.
    Z64,
    /// 16-bit byte-swapped, `37 80 40 12`.
    V64,
    /// 32-bit little-endian, `40 12 37 80`.
    N64,
    Unknown,
}

impl Format {
    pub fn of(b: &[u8]) -> Format {
        match b.get(..4) {
            Some([0x80, 0x37, 0x12, 0x40]) => Format::Z64,
            Some([0x37, 0x80, 0x40, 0x12]) => Format::V64,
            Some([0x40, 0x12, 0x37, 0x80]) => Format::N64,
            _ => Format::Unknown,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Format::Z64 => ".z64",
            Format::V64 => ".v64 (16-bit byte-swapped)",
            Format::N64 => ".n64 (32-bit little-endian)",
            Format::Unknown => "unknown format",
        }
    }
}

/// The dump as big-endian `.z64` bytes (swapped in place, in memory), and the
/// format it was in. Unknown formats come back unchanged.
pub fn to_z64(mut b: Vec<u8>) -> (Vec<u8>, Format) {
    let f = Format::of(&b);
    match f {
        Format::V64 => b.chunks_exact_mut(2).for_each(|c| c.swap(0, 1)),
        Format::N64 => b.chunks_exact_mut(4).for_each(|c| c.reverse()),
        Format::Z64 | Format::Unknown => {}
    }
    (b, f)
}

/// The ROM path a run was told: `path`, else `OSS_ROM`; empty counts as unset.
pub fn named(path: Option<&str>, env: Option<String>) -> Option<String> {
    path.map(str::to_string).or(env).filter(|p| !p.trim().is_empty())
}

static SWAP_NOTE: AtomicBool = AtomicBool::new(false);

/// [`to_z64`] for a ROM read from `origin`, saying so (once) if it swapped.
pub fn to_z64_noting(b: Vec<u8>, origin: &str) -> Vec<u8> {
    let (b, f) = to_z64(b);
    if matches!(f, Format::V64 | Format::N64) && !SWAP_NOTE.swap(true, Ordering::Relaxed) {
        eprintln!("rom: {origin} is a {} dump; converted to .z64 in memory (the file is untouched)", f.name());
    }
    b
}

static PRELOADED: OnceLock<Vec<u8>> = OnceLock::new();

/// Makes `bytes` the ROM that `run::rom_at` returns when no path, `OSS_ROM`
/// or `SM64_ROM` names one (the result of a discovery). First call wins.
pub fn preload(bytes: Vec<u8>) {
    let _ = PRELOADED.set(bytes);
}

pub fn preloaded() -> Option<&'static [u8]> {
    PRELOADED.get().map(Vec::as_slice)
}

/// A ROM found by [`discover`].
pub struct Found {
    pub path: PathBuf,
    pub version: RomVersion,
    pub format: Format,
    /// z64 bytes.
    pub bytes: Vec<u8>,
}

/// The places [`discover`] looks by default: `.`, `..` and the home directory.
pub fn default_dirs() -> Vec<PathBuf> {
    let mut v = vec![PathBuf::from("."), PathBuf::from("..")];
    if let Some(h) = obrrt_core::flags::var_os("HOME").or_else(|| obrrt_core::flags::var_os("USERPROFILE")).filter(|h| !h.is_empty()) {
        v.push(PathBuf::from(h));
    }
    v
}

fn is_rom_name(p: &Path) -> bool {
    p.extension().and_then(|e| e.to_str()).is_some_and(|e| ["z64", "v64", "n64"].iter().any(|x| e.eq_ignore_ascii_case(x)))
}

/// The first ROM of version `want` (any retail version if `None`) among the
/// `.z64`/`.v64`/`.n64` files directly inside `dirs` (not recursive), judged
/// by content. Also returns the versions of retail ROMs found but not wanted.
pub fn discover(dirs: &[PathBuf], want: Option<RomVersion>) -> (Option<Found>, Vec<(PathBuf, RomVersion)>) {
    let mut other = Vec::new();
    let mut seen = Vec::new();
    for d in dirs {
        let Ok(rd) = std::fs::read_dir(d) else { continue };
        let mut files: Vec<PathBuf> = rd.filter_map(|e| e.ok()).map(|e| e.path()).filter(|p| is_rom_name(p)).collect();
        files.sort();
        for p in files {
            // `.` and `..` reach the same file: look once.
            if let Ok(c) = p.canonicalize() {
                if seen.contains(&c) {
                    continue;
                }
                seen.push(c);
            }
            if !std::fs::metadata(&p).is_ok_and(|m| m.is_file() && m.len() == ROM_LEN) {
                continue;
            }
            let Ok(raw) = std::fs::read(&p) else { continue };
            let (bytes, format) = to_z64(raw);
            if format == Format::Unknown {
                continue;
            }
            let Some(version) = RomVersion::detect(&bytes) else { continue };
            if want.is_none_or(|w| w == version) {
                return (Some(Found { path: p, version, format, bytes }), other);
            }
            other.push((p, version));
        }
    }
    (None, other)
}

fn upper(v: RomVersion) -> String {
    v.as_str().to_ascii_uppercase()
}

/// The friendly error for a run that needs a ROM and found none: what to get
/// and how to point at it (three `FIX:` lines).
pub fn missing_message(want: Option<RomVersion>, other: &[(PathBuf, RomVersion)]) -> String {
    let need = want.map_or("US or JP".to_string(), upper);
    let sha = want.map_or_else(|| format!("US {} or JP {}", RomVersion::Us.rom_sha1(), RomVersion::Jp.rom_sha1()), |v| v.rom_sha1().to_string());
    let mut s = format!("no SM64 {need} ROM found (looked at .z64/.v64/.n64 files in ., .. and your home directory, matched by SHA-1 {sha}).\n");
    for (p, v) in other {
        s.push_str(&format!("note: {} is a {} ROM, which this run cannot use.\n", p.display(), upper(*v)));
    }
    s.push_str(&format!("FIX: you need the {need} version of Super Mario 64 (retail, 8 MB; .z64, .v64 and .n64 all work).\n"));
    s.push_str("FIX: put it in this folder, or pass --rom <file>.\n");
    s.push_str("FIX: or set it once with: export OSS_ROM=/path/to/rom (Windows: set OSS_ROM=C:\\path\\rom.z64).");
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A fake 8 MiB "ROM" with a z64 header and varied bytes.
    fn fake_z64() -> Vec<u8> {
        let mut b: Vec<u8> = (0..ROM_LEN as usize).map(|i| (i.wrapping_mul(31) >> 3) as u8).collect();
        b[..4].copy_from_slice(&[0x80, 0x37, 0x12, 0x40]);
        b
    }

    fn v64_of(z: &[u8]) -> Vec<u8> {
        let mut b = z.to_vec();
        b.chunks_exact_mut(2).for_each(|c| c.swap(0, 1));
        b
    }

    fn n64_of(z: &[u8]) -> Vec<u8> {
        let mut b = z.to_vec();
        b.chunks_exact_mut(4).for_each(|c| c.reverse());
        b
    }

    #[test]
    fn empty_rom_names_count_as_unset() {
        assert_eq!(named(None, Some(String::new())), None);
        assert_eq!(named(Some(" "), Some("/x".into())), None);
        assert_eq!(named(None, Some("/x".into())).as_deref(), Some("/x"));
        assert_eq!(named(Some("/y"), Some("/x".into())).as_deref(), Some("/y"));
        assert_eq!(named(None, None), None);
    }

    #[test]
    fn byteswaps_v64_and_n64_to_z64() {
        let z = fake_z64();
        let v = v64_of(&z);
        assert_eq!(&v[..4], &[0x37, 0x80, 0x40, 0x12]);
        assert_eq!(Format::of(&v), Format::V64);
        assert_eq!(to_z64(v), (z.clone(), Format::V64));
        let n = n64_of(&z);
        assert_eq!(&n[..4], &[0x40, 0x12, 0x37, 0x80]);
        assert_eq!(to_z64(n), (z.clone(), Format::N64));
        assert_eq!(to_z64(z.clone()), (z, Format::Z64));
        assert_eq!(to_z64(b"hello world".to_vec()), (b"hello world".to_vec(), Format::Unknown));
        assert_eq!(to_z64(vec![]).1, Format::Unknown);
    }

    #[test]
    fn real_roms_round_trip_in_every_format_and_are_found_by_content() {
        for v in RomVersion::ALL {
            let p = format!("{}/../../baserom.{}.z64", env!("CARGO_MANIFEST_DIR"), v.as_str());
            let Ok(z) = std::fs::read(&p) else {
                eprintln!("skipping: no {p}");
                continue;
            };
            assert_eq!(RomVersion::detect(&z), Some(v));
            assert_eq!(RomVersion::detect(&to_z64(v64_of(&z)).0), Some(v));
            assert_eq!(RomVersion::detect(&to_z64(n64_of(&z)).0), Some(v));
            // A directory with the ROM under a misleading name and extension.
            let dir = std::env::temp_dir().join(format!("venturi-rom-test-{}-{}", std::process::id(), v.as_str()));
            std::fs::create_dir_all(&dir).unwrap();
            std::fs::write(dir.join("not-mario.n64"), n64_of(&z)).unwrap();
            std::fs::write(dir.join("decoy.z64"), fake_z64()).unwrap();
            let (f, _) = discover(std::slice::from_ref(&dir), Some(v));
            let f = f.expect("found by content");
            assert_eq!((f.version, f.format, f.bytes == z), (v, Format::N64, true));
            let other = if v == RomVersion::Us { RomVersion::Jp } else { RomVersion::Us };
            let (f, others) = discover(std::slice::from_ref(&dir), Some(other));
            assert!(f.is_none());
            assert_eq!(others.len(), 1);
            std::fs::remove_dir_all(&dir).unwrap();
        }
    }

    #[test]
    fn discovery_ignores_decoys_and_subdirectories() {
        let dir = std::env::temp_dir().join(format!("venturi-rom-test-decoy-{}", std::process::id()));
        std::fs::create_dir_all(dir.join("sub")).unwrap();
        std::fs::write(dir.join("fake.z64"), fake_z64()).unwrap();
        std::fs::write(dir.join("short.v64"), b"\x37\x80\x40\x12").unwrap();
        std::fs::write(dir.join("sub").join("deep.z64"), fake_z64()).unwrap();
        assert!(discover(std::slice::from_ref(&dir), None).0.is_none());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn missing_rom_message_is_three_actionable_fix_lines() {
        let m = missing_message(Some(RomVersion::Jp), &[]);
        let fixes: Vec<&str> = m.lines().filter(|l| l.starts_with("FIX:")).collect();
        assert_eq!(fixes.len(), 3, "{m}");
        assert!(m.contains("JP") && m.contains(RomVersion::Jp.rom_sha1()));
        assert!(m.contains("--rom") && m.contains("OSS_ROM"));
        let m = missing_message(Some(RomVersion::Us), &[(PathBuf::from("x.z64"), RomVersion::Jp)]);
        assert!(m.contains("US") && m.contains("x.z64 is a JP ROM"));
    }
}

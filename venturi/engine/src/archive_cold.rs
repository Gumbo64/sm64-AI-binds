//! Fixed-width disk records. The two backup slots refer to immutable input
//! slices in tree.bin, so eviction never retains a savestate or another Cell.
use std::fs::{File, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};

static NEXT_FILE: AtomicU64 = AtomicU64::new(0);

pub(crate) fn scratch(dir: &Path) -> io::Result<File> {
    loop {
        let id = NEXT_FILE.fetch_add(1, Ordering::Relaxed);
        let path = dir.join(format!(".venturi-cold-{}-{id}", std::process::id()));
        match OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .open(&path)
        {
            Ok(file) => {
                std::fs::remove_file(path)?;
                return Ok(file);
            }
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(err) => return Err(err),
        }
    }
}

pub(crate) fn snapshot(file: &File, path: &Path) -> io::Result<()> {
    let tmp = path.with_extension("tmp");
    let mut output = File::create(&tmp)?;
    io::copy(&mut FromStart { file, pos: 0 }, &mut output)?;
    output.flush()?;
    std::fs::rename(tmp, path)
}

pub(crate) fn link_or_snapshot(file: &File, source: &Path, dest: &Path) -> io::Result<()> {
    if source.is_file() && std::fs::hard_link(source, dest).is_ok() {
        let original = file.metadata()?;
        let linked = std::fs::metadata(dest)?;
        if (original.dev(), original.ino()) == (linked.dev(), linked.ino()) {
            return Ok(());
        }
        std::fs::remove_file(dest)?;
    }
    snapshot(file, dest)
}

// Positional reads keep independent consumers of the same snapshot isolated.
pub(crate) fn read<const N: usize>(file: &File, offset: u64) -> io::Result<[u8; N]> {
    let mut bytes = [0; N];
    file.read_exact_at(&mut bytes, offset)?;
    Ok(bytes)
}

struct FromStart<'a> {
    file: &'a File,
    pos: u64,
}

impl io::Read for FromStart<'_> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let n = self.file.read_at(buf, self.pos)?;
        self.pos += n as u64;
        Ok(n)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct TraceRef {
    pub node: u32,
    pub entry: u32,
    pub frames: u32,
    pub entry_rng: u16,
    pub source: u16,
    pub action_hash: u64,
}

impl TraceRef {
    const SIZE: usize = 24;

    fn encode(self, buf: &mut [u8]) {
        buf[..4].copy_from_slice(&self.node.to_le_bytes());
        buf[4..8].copy_from_slice(&self.entry.to_le_bytes());
        buf[8..12].copy_from_slice(&self.frames.to_le_bytes());
        buf[12..14].copy_from_slice(&self.entry_rng.to_le_bytes());
        buf[14..16].copy_from_slice(&self.source.to_le_bytes());
        buf[16..24].copy_from_slice(&self.action_hash.to_le_bytes());
    }

    fn decode(buf: &[u8]) -> Option<Self> {
        let node = u32::from_le_bytes(buf[..4].try_into().unwrap());
        (node != 0).then(|| Self {
            node,
            entry: u32::from_le_bytes(buf[4..8].try_into().unwrap()),
            frames: u32::from_le_bytes(buf[8..12].try_into().unwrap()),
            entry_rng: u16::from_le_bytes(buf[12..14].try_into().unwrap()),
            source: u16::from_le_bytes(buf[14..16].try_into().unwrap()),
            action_hash: u64::from_le_bytes(buf[16..24].try_into().unwrap()),
        })
    }

    fn identity(self) -> (u16, u64) {
        (self.entry_rng, self.action_hash)
    }
}

pub(crate) const RING_BYTES: u64 = 2 * TraceRef::SIZE as u64;
pub(crate) const BACKUPS_FILE: &str = "backups.bin";

pub(crate) fn backups(file: &File, cell: u32) -> io::Result<[Option<TraceRef>; 2]> {
    let offset = u64::from(cell) * RING_BYTES;
    if offset >= file.metadata()?.len() {
        return Ok([None; 2]);
    }
    let bytes = read::<{ RING_BYTES as usize }>(file, offset)?;
    Ok([
        TraceRef::decode(&bytes[..TraceRef::SIZE]),
        TraceRef::decode(&bytes[TraceRef::SIZE..]),
    ])
}

pub(crate) fn record(
    file: &File,
    cell: u32,
    outgoing: TraceRef,
    primary: TraceRef,
) -> io::Result<()> {
    let [a, b] = backups(file, cell)?;
    let mut choices = [Some(outgoing), a, b];
    choices.sort_by_key(|t| t.map_or(u32::MAX, |t| t.frames));
    let rng = choices
        .iter()
        .flatten()
        .copied()
        .find(|t| t.entry_rng != primary.entry_rng);
    let action = choices.iter().flatten().copied().find(|t| {
        t.action_hash != primary.action_hash && rng.is_none_or(|r| r.identity() != t.identity())
    });
    // Keep a second distinct RNG-only candidate if the path has no action variation.
    let first = rng.or(action);
    let second = if rng.is_some() { action } else { None };
    let second = second.or_else(|| {
        choices.iter().flatten().copied().find(|t| {
            t.identity() != primary.identity() && first.is_none_or(|r| r.identity() != t.identity())
        })
    });
    let mut bytes = [0; RING_BYTES as usize];
    if let Some(trace) = first.or(second) {
        trace.encode(&mut bytes[..TraceRef::SIZE]);
    }
    if let (Some(_), Some(trace)) = (first, second) {
        trace.encode(&mut bytes[TraceRef::SIZE..]);
    }
    file.write_all_at(&bytes, u64::from(cell) * RING_BYTES)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ring_keeps_one_rng_and_one_action_backup() {
        let file = scratch(&std::env::temp_dir()).unwrap();
        let trace = |node, entry_rng, action_hash| TraceRef {
            node,
            entry: 1,
            frames: 20 - node,
            entry_rng,
            source: 0,
            action_hash,
        };
        record(&file, 3, trace(2, 1, 1), trace(3, 1, 2)).unwrap();
        record(&file, 3, trace(3, 1, 2), trace(4, 2, 2)).unwrap();
        record(&file, 3, trace(4, 2, 2), trace(5, 2, 2)).unwrap();
        assert_eq!(
            backups(&file, 3).unwrap(),
            [Some(trace(3, 1, 2)), Some(trace(2, 1, 1))]
        );
        assert_eq!(backups(&file, 2).unwrap(), [None; 2]);
        assert_eq!(backups(&file, 4).unwrap(), [None; 2]);
        assert_eq!(file.metadata().unwrap().len(), 4 * 48);
    }
}

//! Unported cells are represented by one root and a disk index per source run.
//! The live archive contains only materialized replays.
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Seek, Write};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use sm64_binds::{GamePad, SM64Game};

use crate::archive::{Archive, Entry, Found, TransplantReplay, is_damaged_tier};
use crate::archive_cold::{BACKUPS_FILE, TraceRef, backups, read, scratch, snapshot};
use crate::objective::Tree;
use crate::search::{or_supply_sig_in_key, zone};
use crate::speed::FightPhase;
use objective_scattershot::objectives::coin_clusters::merge_coin_sig;
use obrrt_core::{St, Version};

const INDEX: &str = "ports.idx";
const PENDING: &str = "ports.json";
const TREE: &str = "tree.bin";
const CELLS: &str = "cells.jsonl";
const MAGIC: [u8; 4] = *b"OSPI";
const HEADER: u64 = 12;
const NODE_BYTES: u64 = 16;
const CELL_BYTES: u64 = 16;

// Pre-index archives have the same input tree layout. Index them once on
// import; current snapshots attach without scanning cells or replaying them.
fn index_legacy_run(tree: &File, cells: &File, cold_dir: &Path) -> Result<File> {
    let count = u32::from_le_bytes(read::<4>(tree, 0)?);
    ensure!(
        4 + 8 * u64::from(count) <= tree.metadata()?.len(),
        "invalid legacy tree node count"
    );
    let mut index = scratch(cold_dir)?;
    let mut writer = BufWriter::new(&mut index);
    writer.write_all(&MAGIC)?;
    writer.write_all(&count.to_le_bytes())?;
    writer.write_all(&[0; 4])?;
    let mut frames = Vec::<u32>::with_capacity(count as usize);
    let mut offset = 4;
    for id in 0..count {
        let row = read::<8>(tree, offset)?;
        let parent = i32::from_le_bytes(row[..4].try_into()?);
        let len = u32::from_le_bytes(row[4..].try_into()?);
        let frame = if id == 0 {
            ensure!(parent == -1 && len == 0, "invalid legacy tree root");
            0
        } else {
            ensure!(
                parent >= 0 && (parent as u32) < id,
                "invalid legacy tree parent"
            );
            frames[parent as usize]
                .checked_add(len)
                .context("legacy tree frame overflow")?
        };
        frames.push(frame);
        writer.write_all(&offset.to_le_bytes())?;
        writer.write_all(&frame.to_le_bytes())?;
        writer.write_all(&parent.to_le_bytes())?;
        offset += 8 + 4 * u64::from(len);
    }
    ensure!(
        offset == tree.metadata()?.len(),
        "invalid legacy tree length"
    );
    let mut reader = BufReader::new(Positional {
        file: cells,
        offset: 0,
    });
    let mut offset = 0;
    let mut rows = Vec::new();
    let mut line = String::new();
    loop {
        line.clear();
        let n = reader.read_line(&mut line)?;
        if n == 0 {
            break;
        }
        if !line.trim().is_empty() {
            let bucket: Bucket = serde_json::from_str(&line)?;
            rows.push((local_hash(&bucket.key), offset));
        }
        offset += n as u64;
    }
    rows.sort_unstable();
    for &(hash, offset) in &rows {
        writer.write_all(&hash.to_le_bytes())?;
        writer.write_all(&offset.to_le_bytes())?;
    }
    writer.seek(std::io::SeekFrom::Start(8))?;
    writer.write_all(&u32::try_from(rows.len())?.to_le_bytes())?;
    writer.flush()?;
    drop(writer);
    Ok(index)
}

fn local(key: &[Entry]) -> impl Iterator<Item = Entry> + '_ {
    key.iter()
        .copied()
        .filter(|&(id, field, _)| id != 0 || !matches!(field, 1 | 2 | 6..=8))
}

pub(crate) fn local_hash(key: &[Entry]) -> u64 {
    let mut hash = 0xcbf29ce484222325_u64;
    for (id, field, value) in local(key) {
        for b in id
            .to_le_bytes()
            .into_iter()
            .chain([field])
            .chain(value.to_le_bytes())
        {
            hash = (hash ^ u64::from(b)).wrapping_mul(0x100000001b3);
        }
    }
    hash
}

pub(crate) fn write_index(dir: &Path, archive: &Archive, offsets: &[u64]) -> Result<()> {
    let tmp = dir.join("ports.idx.tmp");
    let mut writer = BufWriter::new(File::create(&tmp)?);
    writer.write_all(&MAGIC)?;
    writer.write_all(&(archive.nodes.len() as u32).to_le_bytes())?;
    writer.write_all(&(archive.cells.len() as u32).to_le_bytes())?;
    let mut offset = 4u64;
    for (id, node) in archive.nodes.iter().enumerate() {
        writer.write_all(&offset.to_le_bytes())?;
        writer.write_all(&node.frames.to_le_bytes())?;
        writer.write_all(&node.parent.to_le_bytes())?;
        offset += 8 + 4 * archive.inputs(id).len() as u64;
    }
    let mut cells: Vec<_> = archive
        .cells
        .iter()
        .zip(offsets)
        .map(|(cell, &offset)| (local_hash(&cell.key), offset))
        .collect();
    cells.sort_unstable();
    for (hash, offset) in cells {
        writer.write_all(&hash.to_le_bytes())?;
        writer.write_all(&offset.to_le_bytes())?;
    }
    writer.flush()?;
    std::fs::rename(tmp, dir.join(INDEX))?;
    Ok(())
}

#[derive(Deserialize)]
pub(crate) struct Bucket {
    pub id: u32,
    node: u32,
    pub key: Vec<Entry>,
    #[serde(default)]
    pub damaged: bool,
    #[serde(default)]
    pub dominated: bool,
    star_bits: Option<[u8; 26]>,
}

pub(crate) struct RunTree {
    dir: PathBuf,
    tree: File,
    tree_bytes: u64,
    cells: File,
    index: File,
    pub backups: Option<File>,
    pub backup_sources: Vec<Arc<RunTree>>,
    n_nodes: u32,
    n_cells: u32,
}

impl RunTree {
    pub(crate) fn open(dir: &Path) -> Result<Self> {
        Self::open_impl(dir, true, None)
    }

    pub(crate) fn open_for_port(dir: &Path, scratch_dir: &Path) -> Result<Self> {
        Self::open_impl(dir, true, Some(scratch_dir))
    }

    fn open_impl(dir: &Path, with_backups: bool, legacy: Option<&Path>) -> Result<Self> {
        let tree = File::open(dir.join(TREE))?;
        let cells = File::open(dir.join(CELLS))?;
        let index = match File::open(dir.join(INDEX)) {
            Ok(file) => file,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound && legacy.is_some() => {
                index_legacy_run(&tree, &cells, legacy.unwrap())?
            }
            Err(err) => {
                return Err(err).with_context(|| format!("reading {}", dir.join(INDEX).display()));
            }
        };
        let header = read::<12>(&index, 0)?;
        let n_nodes = u32::from_le_bytes(header[4..8].try_into()?);
        let n_cells = u32::from_le_bytes(header[8..12].try_into()?);
        ensure!(
            header[..4] == MAGIC
                && n_nodes > 0
                && u32::from_le_bytes(read::<4>(&tree, 0)?) == n_nodes
                && index.metadata()?.len()
                    == HEADER + NODE_BYTES * u64::from(n_nodes) + CELL_BYTES * u64::from(n_cells),
            "invalid port index in {}",
            dir.display()
        );
        let backups = if with_backups {
            match File::open(dir.join(BACKUPS_FILE)) {
                Ok(file) => Some(file),
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => None,
                Err(err) => return Err(err.into()),
            }
        } else {
            None
        };
        let backup_sources = if backups.is_some() {
            Self::read_sources(dir)?
        } else {
            Vec::new()
        };
        let tree_bytes = tree.metadata()?.len();
        Ok(Self {
            dir: dir.to_owned(),
            tree,
            tree_bytes,
            cells,
            index,
            backups,
            backup_sources,
            n_nodes,
            n_cells,
        })
    }

    pub(crate) fn identity(&self) -> Result<(u64, u64)> {
        let meta = self.tree.metadata()?;
        Ok((meta.dev(), meta.ino()))
    }

    pub(crate) fn write_sources(dir: &Path, sources: &[Arc<RunTree>]) -> Result<()> {
        let mut names = Vec::with_capacity(sources.len());
        for source in sources {
            let (device, inode) = source.identity()?;
            let name = format!("backup-source-{device:x}-{inode:x}");
            let path = dir.join(&name);
            if !path.is_dir() {
                let tmp = path.with_extension("tmp");
                if tmp.exists() {
                    std::fs::remove_dir_all(&tmp)?;
                }
                source.copy_to(&tmp, false)?;
                std::fs::rename(tmp, path)?;
            }
            names.push(name);
        }
        let tmp = dir.join("backup-sources.json.tmp");
        std::fs::write(&tmp, serde_json::to_vec(&names)?)?;
        std::fs::rename(tmp, dir.join("backup-sources.json"))?;
        Ok(())
    }

    fn read_sources(dir: &Path) -> Result<Vec<Arc<RunTree>>> {
        let names: Vec<String> = match std::fs::read(dir.join("backup-sources.json")) {
            Ok(data) => serde_json::from_slice(&data)?,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => Vec::new(),
            Err(err) => return Err(err.into()),
        };
        names
            .into_iter()
            .map(|name| {
                ensure!(
                    name.starts_with("backup-source-")
                        && Path::new(&name).components().count() == 1,
                    "invalid backup source name"
                );
                Ok(Arc::new(Self::open_impl(&dir.join(name), false, None)?))
            })
            .collect()
    }

    fn copy_to(&self, dir: &Path, with_backups: bool) -> Result<()> {
        std::fs::create_dir(dir)?;
        for (name, file) in [
            (TREE, &self.tree),
            (CELLS, &self.cells),
            (INDEX, &self.index),
        ] {
            crate::archive_cold::link_or_snapshot(file, &self.dir.join(name), &dir.join(name))?;
        }
        if with_backups && let Some(file) = &self.backups {
            Self::write_sources(dir, &self.backup_sources)?;
            crate::archive_cold::link_or_snapshot(
                file,
                &self.dir.join(BACKUPS_FILE),
                &dir.join(BACKUPS_FILE),
            )?;
        }
        Ok(())
    }

    fn node(&self, id: u32) -> Result<(u64, u32, i32)> {
        ensure!(id < self.n_nodes, "invalid port node {id}");
        let row = read::<16>(&self.index, HEADER + NODE_BYTES * u64::from(id))?;
        let offset = u64::from_le_bytes(row[..8].try_into()?);
        let frames = u32::from_le_bytes(row[8..12].try_into()?);
        let parent = i32::from_le_bytes(row[12..].try_into()?);
        ensure!(
            if id == 0 {
                parent == -1 && frames == 0
            } else {
                parent >= 0 && (parent as u32) < id
            },
            "invalid port parent for node {id}"
        );
        Ok((offset, frames, parent))
    }

    pub(crate) fn frames(&self, id: u32) -> Result<u32> {
        Ok(self.node(id)?.1)
    }

    /// Fetch just the requested input slice. The source parent's Frame-0
    /// prefix never enters the replay unless the caller explicitly asks for it.
    pub(crate) fn path(&self, root: u32, mut node: u32) -> Result<Option<Vec<GamePad>>> {
        let start_frame = self.frames(root)?;
        let mut segments = Vec::new();
        while node > root {
            let (offset, frames, parent) = self.node(node)?;
            if frames <= start_frame {
                return Ok(None);
            }
            let len = frames
                .checked_sub(self.frames(parent as u32)?)
                .context("invalid port frames")?;
            segments.push((offset, len, parent));
            node = parent as u32;
        }
        if node != root {
            return Ok(None);
        }
        let mut pads = Vec::new();
        for (offset, len, parent) in segments.into_iter().rev() {
            let header = read::<8>(&self.tree, offset)?;
            ensure!(
                i32::from_le_bytes(header[..4].try_into()?) == parent
                    && u32::from_le_bytes(header[4..].try_into()?) == len,
                "port index does not match tree.bin"
            );
            let size = 4 * u64::from(len);
            ensure!(
                offset
                    .checked_add(8 + size)
                    .is_some_and(|end| end <= self.tree_bytes),
                "incomplete port input slice"
            );
            let mut bytes = vec![0; size as usize];
            self.tree.read_exact_at(&mut bytes, offset + 8)?;
            pads.extend(
                bytes.chunks_exact(4).map(|p| {
                    GamePad::new(u16::from_be_bytes([p[0], p[1]]), p[2] as i8, p[3] as i8)
                }),
            );
        }
        Ok(Some(pads))
    }

    fn backup_path(&self, root: u32, trace: TraceRef) -> Result<Option<Vec<GamePad>>> {
        if trace.source == 0 {
            return self.path(root, trace.node);
        }
        let source = self
            .backup_sources
            .get(trace.source as usize - 1)
            .context("invalid backup source")?;
        if source.frames(trace.node)? <= self.frames(root)? {
            return Ok(None);
        }
        let prefix = self.path(0, root)?.context("invalid port root")?;
        let mut full = source.path(0, trace.node)?.context("invalid backup path")?;
        Ok(full
            .starts_with(&prefix)
            .then(|| full.split_off(prefix.len())))
    }

    fn row(&self, ordinal: u32) -> Result<(u64, u64)> {
        ensure!(ordinal < self.n_cells, "invalid port bucket {ordinal}");
        let offset =
            HEADER + NODE_BYTES * u64::from(self.n_nodes) + CELL_BYTES * u64::from(ordinal);
        let row = read::<16>(&self.index, offset)?;
        Ok((
            u64::from_le_bytes(row[..8].try_into()?),
            u64::from_le_bytes(row[8..].try_into()?),
        ))
    }

    fn bucket(&self, offset: u64) -> Result<Bucket> {
        // A positional reader avoids loading cells.jsonl or moving a shared cursor.
        let mut reader = BufReader::with_capacity(
            2048,
            Positional {
                file: &self.cells,
                offset,
            },
        );
        let mut line = String::new();
        reader.read_line(&mut line)?;
        Ok(serde_json::from_str(&line)?)
    }

    fn lower_bound(&self, hash: u64) -> Result<u32> {
        let (mut lo, mut hi) = (0, self.n_cells);
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if self.row(mid)?.0 < hash {
                lo = mid + 1
            } else {
                hi = mid
            }
        }
        Ok(lo)
    }
}

struct Positional<'a> {
    file: &'a File,
    offset: u64,
}
impl std::io::Read for Positional<'_> {
    fn read(&mut self, bytes: &mut [u8]) -> std::io::Result<usize> {
        let n = self.file.read_at(bytes, self.offset)?;
        self.offset += n as u64;
        Ok(n)
    }
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct PendingRoot {
    pub new_root_node: u32,
    pub delta_t: i64,
    pub new_global_mask: [u8; 26],
    pub old_root_node: u32,
    pub old_global_mask: [u8; 26],
}

pub(crate) struct Unported {
    pub run: RunTree,
    pub root: PendingRoot,
    // Sparse one-byte markers, owned by this port. Unresolved buckets consume
    // no page in userspace and have no entry in Archive's sampling structures.
    resolved: File,
    cursor: u32,
    name: String,
}

impl Unported {
    pub(crate) fn new(run: RunTree, root: PendingRoot, scratch_dir: &Path) -> Result<Self> {
        let name = format!(
            "port-{}-{}",
            std::process::id(),
            NEXT_PORT.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
        );
        let resolved = scratch(scratch_dir)?;
        resolved.set_len(u64::from(run.n_cells))?;
        Ok(Self {
            run,
            root,
            resolved,
            cursor: 0,
            name,
        })
    }

    fn is_resolved(&self, ordinal: u32) -> Result<bool> {
        if ordinal < self.cursor {
            return Ok(true);
        }
        Ok(read::<1>(&self.resolved, u64::from(ordinal))?[0] != 0)
    }

    fn touch(
        &mut self,
        ordinal: u32,
        key: Option<&[Entry]>,
        archive: &mut Archive,
        mut replay: impl FnMut(&Archive, &[GamePad]) -> Result<Option<PortReplay>>,
    ) -> Result<Option<usize>> {
        if self.is_resolved(ordinal)? {
            return Ok(None);
        }
        let (_, offset) = self.run.row(ordinal)?;
        let bucket = self.run.bucket(offset)?;
        if key.is_some_and(|k| !local(k).eq(local(&bucket.key))) {
            return Ok(None);
        }

        let mut result = None;
        if !bucket.dominated && bucket.node != self.root.old_root_node {
            let mut landed = false;
            if let Some(primary) = self.run.path(self.root.old_root_node, bucket.node)? {
                (landed, result) = self.try_trace(&bucket, archive, &primary, &mut replay)?;
            }
            // A bucket's live champion can have reached it on a different
            // branch. Cold traces may still descend from the selected root.
            if !landed && let Some(file) = &self.run.backups {
                for trace in backups(file, bucket.id)?.into_iter().flatten() {
                    if let Some(pads) = self.run.backup_path(self.root.old_root_node, trace)? {
                        let (landed, cell) =
                            self.try_trace(&bucket, archive, &pads, &mut replay)?;
                        result = cell.or(result);
                        if landed {
                            break;
                        }
                    }
                }
            }
        }
        self.resolved.write_all_at(&[1], u64::from(ordinal))?;
        Ok(result)
    }

    fn try_trace(
        &self,
        bucket: &Bucket,
        archive: &mut Archive,
        pads: &[GamePad],
        replay: &mut impl FnMut(&Archive, &[GamePad]) -> Result<Option<PortReplay>>,
    ) -> Result<(bool, Option<usize>)> {
        let Some(mut port) = replay(archive, pads)? else {
            return Ok((false, None));
        };
        let expected_progress = bucket.star_bits.is_none_or(|bits| {
            bits.into_iter()
                .zip(self.root.old_global_mask)
                .zip(self.root.new_global_mask)
                .zip(port.found.star_bits)
                .all(|(((a, old), new), actual)| (a ^ old) | new == actual)
        });
        let landed = local(&port.found.key).eq(local(&bucket.key))
            && expected_progress
            && bucket.damaged
                == is_damaged_tier(port.found.busy, port.found.wedges, port.found.lava_boost);
        let root = self.root.new_root_node as usize;
        let start = archive.nodes[root].frames;
        let frames = self.run.frames(self.root.old_root_node)? as i64
            + pads.len() as i64
            + self.root.delta_t;
        ensure!(
            frames == i64::from(start) + pads.len() as i64 && frames <= i64::from(u32::MAX),
            "invalid transplant frame offset"
        );
        let damaged = is_damaged_tier(port.found.busy, port.found.wedges, port.found.lava_boost);
        if !archive.wanted_tier(&port.found.key, frames as u32, damaged) {
            return Ok((landed, None));
        }
        let (parent, split, entered) = match port.entry {
            Some((split, ref mut entry)) if split < pads.len() => (
                archive.push_node(entry, start + split as u32, root, &pads[..split], true) as usize,
                split,
                false,
            ),
            _ => (root, 0, port.found.entered),
        };
        let cell = archive
            .insert(
                port.found,
                frames as u32,
                parent,
                &pads[split..],
                0,
                entered,
            )
            .map(|(cell, _)| cell);
        // A valid replay may lose to an existing verified, faster champion.
        Ok((landed, cell))
    }
}

static NEXT_PORT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub(crate) struct PortReplay {
    found: Found,
    entry: Option<(usize, Found)>,
}

fn replay_port<R: TransplantReplay>(
    game: &mut R,
    archive: &Archive,
    tree: &Tree,
    root: usize,
    pads: &[GamePad],
    replay_max: u32,
    version: Version,
) -> Result<Option<PortReplay>> {
    let node = &archive.nodes[root];
    let (mut level, mut live_zone) = ((node.zone >> 8) as u16, node.zone);
    let (mut coin_sig, mut area_mask) = (node.coin_sig, node.area_mask);
    let mut entry = None;
    let mut entry_frames = archive.entry_frames(root);
    let mut state = None;
    for (i, &pad) in pads.iter().enumerate() {
        game.step(pad)?;
        let frame = node.frames + i as u32 + 1;
        let st = game.read(frame, tree.objects, version);
        if !st.alive() || !st.pos.iter().all(|x| x.is_finite()) || !archive.admits(&st) {
            return Ok(None);
        }
        (coin_sig, area_mask) = merge_coin_sig(level, coin_sig, area_mask, &st);
        level = st.level;
        let next_zone = zone(&st);
        if next_zone != live_zone {
            live_zone = next_zone;
            entry_frames = frame;
            entry = Some((
                i + 1,
                Found {
                    zone: live_zone,
                    coin_sig,
                    area_mask,
                    coins: st.coins,
                    rng_seed: st.rng_seed,
                    ..Found::default()
                },
            ));
        }
        state = Some(st);
    }
    let Some(st) = state else { return Ok(None) };
    let group = tree.group(&st);
    if !archive.admits_time(group, st.frame, entry_frames) {
        return Ok(None);
    }
    let mut key = tree.key_with_zone_frames(&st, Some(st.frame - entry_frames));
    if coin_sig != 0 && tree.tracks_coins(&st) {
        or_supply_sig_in_key(&mut key, tree, coin_sig);
    }
    let found = Found {
        key,
        group,
        busy: tree.busy(&st),
        zone: live_zone,
        entered: entry.is_some(),
        pos: st
            .pos
            .map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16),
        wedges: st.wedges().clamp(0, 8) as u8,
        lava_boost: st.action == obrrt_core::ACT_LAVA_BOOST,
        coin_sig,
        area_mask,
        coins: st.coins,
        star_bits: st.collected(),
        caps: (st.save_flags & 0x0e) as u8,
        ttc_speed: st.ttc_speed,
        act: st.act,
        rng_seed: st.rng_seed,
        gt_mod64: (st.global_timer & 63) as u8,
        fight_phase: FightPhase::read(&st, version),
        save: (node.replay.saturating_add(pads.len() as u32) > replay_max)
            .then(|| game.pack(archive, live_zone))
            .flatten(),
        ..Found::default()
    };
    Ok(Some(PortReplay { found, entry }))
}

trait PortDriver: Send {
    fn replay(
        &mut self,
        archive: &Archive,
        root: usize,
        pads: &[GamePad],
    ) -> Result<Option<PortReplay>>;
}

struct LivePort {
    game: SM64Game,
    tree: Arc<Tree>,
    replay_max: u32,
    version: Version,
}

impl PortDriver for LivePort {
    fn replay(
        &mut self,
        archive: &Archive,
        root: usize,
        pads: &[GamePad],
    ) -> Result<Option<PortReplay>> {
        archive.restore(&mut self.game, root)?;
        replay_port(
            &mut self.game,
            archive,
            &self.tree,
            root,
            pads,
            self.replay_max,
            self.version,
        )
    }
}

pub(crate) struct Ports {
    pub sources: Vec<Unported>,
    driver: Mutex<Box<dyn PortDriver>>,
    next: usize,
}

impl Ports {
    pub(crate) fn new(game: SM64Game, tree: Arc<Tree>, replay_max: u32, version: Version) -> Self {
        Self::with_driver(Box::new(LivePort {
            game,
            tree,
            replay_max,
            version,
        }))
    }

    fn with_driver(driver: Box<dyn PortDriver>) -> Self {
        Self {
            sources: Vec::new(),
            driver: Mutex::new(driver),
            next: 0,
        }
    }

    pub(crate) fn touch_key(&mut self, archive: &mut Archive, key: &[Entry]) -> Result<()> {
        let hash = local_hash(key);
        for src in &mut self.sources {
            if src.cursor == src.run.n_cells {
                continue;
            }
            let mut i = src.run.lower_bound(hash)?;
            while i < src.run.n_cells {
                let (candidate, _) = src.run.row(i)?;
                if candidate != hash {
                    break;
                }
                Self::touch(
                    src,
                    i,
                    Some(key),
                    archive,
                    self.driver.get_mut().unwrap().as_mut(),
                )?;
                i += 1;
            }
        }
        Ok(())
    }

    pub(crate) fn has_pending(&self) -> bool {
        self.sources.iter().any(|src| src.cursor < src.run.n_cells)
    }

    pub(crate) fn sample(&mut self, archive: &mut Archive) -> Result<Option<usize>> {
        let sources = self.sources.len();
        for _ in 0..sources {
            let src = &mut self.sources[self.next];
            self.next = (self.next + 1) % sources;
            if src.cursor == src.run.n_cells {
                continue;
            }
            let i = src.cursor;
            let cell = Self::touch(
                src,
                i,
                None,
                archive,
                self.driver.get_mut().unwrap().as_mut(),
            )?;
            src.cursor += 1;
            return Ok(cell);
        }
        Ok(None)
    }

    fn touch(
        src: &mut Unported,
        ordinal: u32,
        key: Option<&[Entry]>,
        archive: &mut Archive,
        driver: &mut dyn PortDriver,
    ) -> Result<Option<usize>> {
        let root = src.root.new_root_node as usize;
        src.touch(ordinal, key, archive, |archive, pads| {
            driver.replay(archive, root, pads)
        })
    }

    pub(crate) fn write(&self, dir: &Path) -> Result<()> {
        let mut records = Vec::new();
        for src in &self.sources {
            if src.cursor == src.run.n_cells {
                continue;
            }
            let bundle = dir.join(&src.name);
            if !bundle.exists() {
                let tmp = bundle.with_extension("tmp");
                if tmp.exists() {
                    std::fs::remove_dir_all(&tmp)?;
                }
                src.run.copy_to(&tmp, true)?;
                std::fs::rename(&tmp, &bundle)?;
            }
            snapshot(&src.resolved, &bundle.join("resolved.bin"))?;
            records.push(SavedPort {
                bundle: src.name.clone(),
                root: src.root.clone(),
                cursor: src.cursor,
            });
        }
        let tmp = dir.join("ports.json.tmp");
        std::fs::write(&tmp, serde_json::to_vec(&records)?)?;
        std::fs::rename(tmp, dir.join(PENDING))?;
        Ok(())
    }
}

#[derive(Deserialize, Serialize)]
pub(crate) struct SavedPort {
    pub bundle: String,
    pub root: PendingRoot,
    cursor: u32,
}

pub(crate) fn saved_ports(dir: &Path) -> Result<Vec<SavedPort>> {
    match std::fs::read(dir.join(PENDING)) {
        Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(Vec::new()),
        Err(err) => Err(err.into()),
    }
}

impl SavedPort {
    fn bundle_dir(&self, dir: &Path) -> Result<PathBuf> {
        let bundle = PathBuf::from(&self.bundle);
        ensure!(
            bundle.components().count() == 1 && self.bundle.starts_with("port-"),
            "invalid port bundle"
        );
        Ok(dir.join(bundle))
    }

    pub(crate) fn rebase(
        self,
        dir: &Path,
        target: &PendingRoot,
        scratch_dir: &Path,
    ) -> Result<Unported> {
        let run = RunTree::open(&self.bundle_dir(dir)?)?;
        let mut root = self.root;
        root.new_root_node = target.new_root_node;
        root.delta_t += target.delta_t;
        root.new_global_mask = target.new_global_mask;
        Unported::new(run, root, scratch_dir)
    }

    pub(crate) fn restore(
        self,
        dir: &Path,
        new_root_node: u32,
        scratch_dir: &Path,
    ) -> Result<Unported> {
        let bundle = self.bundle_dir(dir)?;
        let mut root = self.root;
        root.new_root_node = new_root_node;
        let mut src = Unported::new(RunTree::open(&bundle)?, root, scratch_dir)?;
        let mut resolved = File::open(bundle.join("resolved.bin"))?;
        ensure!(
            resolved.metadata()?.len() == u64::from(src.run.n_cells)
                && self.cursor <= src.run.n_cells,
            "invalid port progress"
        );
        std::io::copy(&mut resolved, &mut src.resolved)?;
        src.cursor = self.cursor;
        Ok(src)
    }
}

pub(crate) fn root_matches(a: &St, b: &St) -> bool {
    a.level == b.level
        && a.area == b.area
        && a.act == b.act
        && a.action == b.action
        && a.action_timer == b.action_timer
        && a.pos == b.pos
        && a.vel == b.vel
        && a.yaw == b.yaw
        && a.cam_yaw == b.cam_yaw
        && a.act_select == b.act_select
        && a.health == b.health
        && a.ttc_speed == b.ttc_speed
}

/// All paths are relative to the transplant manifest. The prefix is replayed
/// from power-on through new_frame even when that exact frame lost its bucket.
#[derive(Deserialize)]
pub(crate) struct TransplantSpec {
    pub run: PathBuf,
    pub old_node: u32,
    pub prefix: PathBuf,
    pub new_frame: u32,
    pub rng_gate: Option<RngGate>,
}

#[derive(Deserialize)]
pub(crate) struct RngGate {
    pub lut: PathBuf,
    pub end_node: u32,
    pub exit_seeds: Vec<u16>,
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::tests::archive;

    struct TempRun(PathBuf);

    impl TempRun {
        fn new() -> Self {
            let id = NEXT_PORT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let dir =
                std::env::temp_dir().join(format!("venturi-port-test-{}-{id}", std::process::id()));
            std::fs::create_dir(&dir).unwrap();
            Self(dir)
        }
    }

    impl Drop for TempRun {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn found(bucket: i32) -> Found {
        Found {
            key: vec![(1, 0, bucket)],
            wedges: 8,
            ..Found::default()
        }
    }

    fn pads(frames: usize, buttons: u16) -> Vec<GamePad> {
        vec![GamePad::new(buttons, 0, 0); frames]
    }

    struct Replay {
        seen: Arc<Mutex<Vec<u16>>>,
        dead: bool,
    }

    impl PortDriver for Replay {
        fn replay(
            &mut self,
            _: &Archive,
            root: usize,
            pads: &[GamePad],
        ) -> Result<Option<PortReplay>> {
            assert_eq!(root, 0);
            let button = pads[0].button;
            self.seen.lock().unwrap().push(button);
            let bucket = match (self.dead, button) {
                (false, 2) => 2, // alive but diverges into a new bucket
                (false, 3) => 1,
                _ => return Ok(None),
            };
            Ok(Some(PortReplay {
                found: found(bucket),
                entry: None,
            }))
        }
    }

    fn pending(dead: bool, root: u32) -> (TempRun, Archive, Arc<Mutex<Vec<u16>>>) {
        let dir = TempRun::new();
        let mut source = archive();
        source.enable_cold_storage(&dir.0).unwrap();
        source
            .insert(found(1), 3, 0, &pads(3, 3), 0, false)
            .unwrap();
        source
            .insert(found(1), 2, 0, &pads(2, 2), 0, false)
            .unwrap();
        source
            .insert(found(1), 1, 0, &pads(1, 1), 0, false)
            .unwrap();
        assert_eq!(source.cells.len(), 2);
        source.write(dir.0.to_str().unwrap()).unwrap();
        let mut target = archive();
        let seen = Arc::new(Mutex::new(Vec::new()));
        let mut ports = Ports::with_driver(Box::new(Replay {
            seen: seen.clone(),
            dead,
        }));
        ports.sources.push(
            Unported::new(
                RunTree::open(&dir.0).unwrap(),
                PendingRoot {
                    new_root_node: 0,
                    delta_t: 0,
                    new_global_mask: [0; 26],
                    old_root_node: root,
                    old_global_mask: [0; 26],
                },
                &dir.0,
            )
            .unwrap(),
        );
        target.ports = Some(ports);
        (dir, target, seen)
    }

    #[test]
    fn attach_defers_all_replays_and_sampling_materializes_waterfall() {
        let (_dir, mut target, seen) = pending(false, 0);
        assert!(seen.lock().unwrap().is_empty());
        assert_eq!(target.cells.len(), 1);
        assert_eq!(target.nodes.len(), 1);

        let winner = (0..2).find_map(|_| target.sample_port().unwrap()).unwrap();
        assert_eq!(*seen.lock().unwrap(), [1, 2, 3]);
        assert_eq!(target.cells.len(), 3);
        assert_eq!(target.cells[winner].key.as_ref(), &[(1, 0, 1)]);
        assert_eq!(target.path(target.cells[winner].node as usize), pads(3, 3));
        let drift = target.find(&[(1, 0, 2)]).unwrap();
        assert_eq!(target.path(target.cells[drift].node as usize), pads(2, 2));
        assert_eq!(target.sample_port().unwrap(), None);
    }

    #[test]
    fn dominance_materializes_before_comparing_with_verified_candidate() {
        let (_dir, mut target, seen) = pending(false, 0);
        assert!(
            target
                .insert(found(1), 10, 0, &pads(10, 8), 0, false)
                .is_none()
        );
        assert_eq!(target.cells[target.find(&[(1, 0, 1)]).unwrap()].frames, 3);
        assert_eq!(*seen.lock().unwrap(), [1, 2, 3]);
    }

    #[test]
    fn dead_pending_bucket_cannot_block_verified_cell() {
        let (_dir, mut target, seen) = pending(true, 0);
        let (cell, added) = target
            .insert(found(1), 10, 0, &pads(10, 8), 0, false)
            .unwrap();
        assert!(added);
        assert_eq!(target.cells[cell].frames, 10);
        assert_eq!(*seen.lock().unwrap(), [1, 2, 3]);
        target
            .insert(found(1), 9, 0, &pads(9, 9), 0, false)
            .unwrap();
        assert_eq!(*seen.lock().unwrap(), [1, 2, 3]);
    }

    #[test]
    fn merge_preserves_backups_off_disk_without_importing_their_nodes() {
        let (dir, target, _) = pending(false, 0);
        let merged = TempRun::new();
        let mut archive = archive();
        archive.enable_cold_storage(&merged.0).unwrap();
        archive
            .insert(found(1), 1, 0, &pads(1, 1), 0, false)
            .unwrap();
        archive
            .import_cold_backups(&dir.0, &std::fs::read_to_string(dir.0.join(CELLS)).unwrap())
            .unwrap();
        assert_eq!(archive.nodes.len(), 2);
        archive.write(merged.0.to_str().unwrap()).unwrap();
        drop(target);
        drop(dir);
        let source = RunTree::open(&merged.0).unwrap();
        let traces = backups(source.backups.as_ref().unwrap(), 1).unwrap();
        assert_eq!(
            source.backup_path(0, traces[0].unwrap()).unwrap().unwrap(),
            pads(2, 2)
        );
        assert_eq!(
            source.backup_path(0, traces[1].unwrap()).unwrap().unwrap(),
            pads(3, 3)
        );
    }

    #[test]
    fn unported_snapshot_survives_independently_of_original_run() {
        let (dir, target, _) = pending(false, 0);
        let output = TempRun::new();
        target.write(output.0.to_str().unwrap()).unwrap();
        drop(target);
        drop(dir);
        let records = saved_ports(&output.0).unwrap();
        assert_eq!(records.len(), 1);
        let port = records
            .into_iter()
            .next()
            .unwrap()
            .restore(&output.0, 0, &output.0)
            .unwrap();
        assert_eq!(port.run.n_cells, 2);
        assert_eq!(port.run.path(0, 3).unwrap().unwrap(), pads(1, 1));
    }
}

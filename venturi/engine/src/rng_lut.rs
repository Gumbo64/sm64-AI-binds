//! Segment RNG transitions in the format emitted by tools/build_rng_lut.py.
use std::path::Path;
use std::sync::{LazyLock, OnceLock};

use anyhow::{Context, Result, ensure};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use sm64_binds::GamePad;

const SEEDS: usize = 1 << 16;

pub struct RngLut {
    transition: Transition,
    reverse: OnceLock<Reverse>,
}

enum Transition {
    Affine(u16),
    Table(Box<[u16]>),
}

struct Reverse {
    offsets: Box<[u32]>,
    seeds: Box<[u16]>,
}

impl RngLut {
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let transition = match data.len() {
            2 => Transition::Affine(u16::from_le_bytes(data.try_into()?)),
            n if n == 2 * SEEDS => Transition::Table(words(data).collect()),
            _ => anyhow::bail!("RngLut must be 2 or 131072 bytes"),
        };
        Ok(Self {
            transition,
            reverse: OnceLock::new(),
        })
    }

    pub fn load(path: &Path) -> Result<Self> {
        if path.extension().is_some_and(|ext| ext == "json") {
            return Ok(Self::load_segment(path)?.0);
        }
        Self::from_bytes(&std::fs::read(path)?)
    }

    pub(crate) fn load_segment(path: &Path) -> Result<(Self, Segment)> {
        let parent = path.parent().unwrap_or(Path::new("."));
        let segment: Segment = serde_json::from_slice(&std::fs::read(path)?)?;
        ensure!(segment.version == 1, "unsupported RngLut version");
        let data = std::fs::read(parent.join(&segment.forward))?;
        ensure!(
            digest(&data) == segment.forward_sha256,
            "RngLut forward checksum mismatch"
        );
        let lut = Self::from_bytes(&data)?;
        if let Some(reverse) = &segment.reverse {
            lut.load_reverse(&std::fs::read(parent.join(reverse))?)?;
        }
        Ok((lut, segment))
    }

    fn load_reverse(&self, bytes: &[u8]) -> Result<()> {
        let boundary = 4 * (SEEDS + 1);
        ensure!(
            bytes.len() == boundary + 2 * SEEDS,
            "invalid RngLut reverse index size"
        );
        let Transition::Table(forward) = &self.transition else {
            anyhow::bail!("unexpected reverse index for affine RngLut");
        };
        let offsets: Box<[u32]> = bytes[..boundary]
            .chunks_exact(4)
            .map(|x| u32::from_le_bytes(x.try_into().unwrap()))
            .collect();
        let seeds: Box<[u16]> = words(&bytes[boundary..]).collect();
        ensure!(
            offsets[0] == 0
                && offsets[SEEDS] as usize == SEEDS
                && offsets.windows(2).all(|v| v[0] <= v[1]),
            "invalid RngLut reverse offsets"
        );
        for (end, limits) in offsets.windows(2).enumerate() {
            let group = &seeds[limits[0] as usize..limits[1] as usize];
            ensure!(
                group.windows(2).all(|s| s[0] < s[1])
                    && group.iter().all(|&s| forward[s as usize] as usize == end),
                "invalid RngLut reverse seeds"
            );
        }
        let _ = self.reverse.set(Reverse { offsets, seeds });
        Ok(())
    }

    pub fn apply(&self, seed: u16) -> u16 {
        match &self.transition {
            Transition::Affine(steps) => advance(seed, *steps),
            Transition::Table(table) => table[seed as usize],
        }
    }

    pub fn preimage(&self, seed: u16) -> &[u16] {
        let reverse = self.reverse.get_or_init(|| {
            let mut offsets = vec![0u32; SEEDS + 1];
            for input in 0..=u16::MAX {
                offsets[self.apply(input) as usize + 1] += 1;
            }
            for i in 0..SEEDS {
                offsets[i + 1] += offsets[i];
            }
            let mut cursor = offsets.clone();
            let mut seeds = vec![0; SEEDS];
            for input in 0..=u16::MAX {
                let slot = &mut cursor[self.apply(input) as usize];
                seeds[*slot as usize] = input;
                *slot += 1;
            }
            Reverse {
                offsets: offsets.into_boxed_slice(),
                seeds: seeds.into_boxed_slice(),
            }
        });
        let i = seed as usize;
        &reverse.seeds[reverse.offsets[i] as usize..reverse.offsets[i + 1] as usize]
    }
}

fn words(bytes: &[u8]) -> impl Iterator<Item = u16> + '_ {
    bytes
        .chunks_exact(2)
        .map(|x| u16::from_le_bytes([x[0], x[1]]))
}

use obrrt_core::rng::random_u16 as step;

struct Cycle {
    index: Box<[u16]>,
    values: Vec<u16>,
}

static CYCLE: LazyLock<Cycle> = LazyLock::new(|| {
    let mut index = vec![u16::MAX; SEEDS];
    let mut values = Vec::with_capacity(65114);
    let mut seed = 0;
    while index[seed as usize] == u16::MAX {
        index[seed as usize] = values.len() as u16;
        values.push(seed);
        seed = step(seed);
    }
    Cycle {
        index: index.into_boxed_slice(),
        values,
    }
});

fn advance(mut seed: u16, mut steps: u16) -> u16 {
    if steps == 0 {
        return seed;
    }
    while CYCLE.index[seed as usize] == u16::MAX {
        seed = step(seed);
        steps -= 1;
        if steps == 0 {
            return seed;
        }
    }
    CYCLE.values[(CYCLE.index[seed as usize] as usize + steps as usize) % CYCLE.values.len()]
}

#[derive(Deserialize)]
pub(crate) struct Segment {
    version: u32,
    forward: String,
    forward_sha256: String,
    reverse: Option<String>,
    pub rom: String,
    pub rom_sha256: String,
    pub start: u32,
    pub end: u32,
    pub anchor_sha256: String,
    pub inputs_sha256: String,
}

pub(crate) fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub(crate) fn pad_digest(pads: &[GamePad]) -> String {
    let mut hash = Sha256::new();
    for pad in pads {
        let [a, b] = pad.button.to_be_bytes();
        hash.update([a, b, pad.stick_x as u8, pad.stick_y as u8]);
    }
    format!("{:x}", hash.finalize())
}

/// Expand external `RngLens` references relative to `atlas_dir`:
/// 1. `target_seeds_file`: loads a JSON array of `u16` (or `{"target_seeds": [...]}`
///    with optional hex strings like `"0x89a8"`), merges with any inline `target_seeds`,
///    sorts & dedups, and stores into `params.target_seeds`.
/// 2. `entry_rng_lut`: replaces downstream `target_seeds` with the sorted, deduped
///    union of their preimages through the LUT.
pub fn expand_atlas(schema: &str, atlas_dir: &Path) -> Result<String> {
    if !schema.contains("entry_rng_lut") && !schema.contains("target_seeds_file") {
        return Ok(schema.to_owned());
    }
    let mut spec: Value = serde_json::from_str(schema)?;
    let root = if spec.get("atlas").is_some() {
        &mut spec["atlas"]
    } else {
        &mut spec
    };
    expand_lens(root, atlas_dir)?;
    Ok(serde_json::to_string_pretty(&spec)?)
}

fn parse_seed_value(v: &Value) -> Result<u16> {
    if let Some(n) = v.as_u64() {
        return u16::try_from(n).with_context(|| format!("seed {n} out of u16 range"));
    }
    if let Some(s) = v.as_str() {
        let t = s.trim();
        let parsed = if let Some(hex) = t.strip_prefix("0x").or_else(|| t.strip_prefix("0X")) {
            u16::from_str_radix(hex, 16)
        } else {
            t.parse::<u16>()
        };
        return parsed.with_context(|| format!("invalid seed string {t:?}"));
    }
    anyhow::bail!("seed entry must be a u16 integer or hex/decimal string, got {v}");
}

fn load_target_seeds_file(path: &Path) -> Result<Vec<u16>> {
    let raw = std::fs::read_to_string(path)
        .with_context(|| format!("reading target_seeds_file {}", path.display()))?;
    let val: Value = serde_json::from_str(&raw)
        .with_context(|| format!("parsing target_seeds_file {}", path.display()))?;
    let arr = match &val {
        Value::Array(a) => a,
        Value::Object(map) => map
            .get("target_seeds")
            .and_then(Value::as_array)
            .with_context(|| {
                format!(
                    "target_seeds_file {} object must contain array field `target_seeds`",
                    path.display()
                )
            })?,
        _ => anyhow::bail!(
            "target_seeds_file {} must be a JSON array or {{\"target_seeds\": [...]}}",
            path.display()
        ),
    };
    let mut seeds = Vec::with_capacity(arr.len());
    for entry in arr {
        seeds.push(parse_seed_value(entry)?);
    }
    seeds.sort_unstable();
    seeds.dedup();
    ensure!(
        !seeds.is_empty(),
        "target_seeds_file {} contains no seeds",
        path.display()
    );
    Ok(seeds)
}

fn expand_lens(lens: &mut Value, atlas_dir: &Path) -> Result<()> {
    if lens["kind"] == "RngLens"
        && let Some(params) = lens.get_mut("params").and_then(Value::as_object_mut)
    {
        // Step 1: resolve `target_seeds_file` first so `entry_rng_lut` can invert the
        // entire GPU-precomputed passing basin when both are present.
        if let Some(file_val) = params.remove("target_seeds_file")
            && !file_val.is_null()
        {
            let rel = file_val
                .as_str()
                .context("target_seeds_file must be a path string")?;
            let path = atlas_dir.join(rel);
            let mut merged = load_target_seeds_file(&path)?;
            if let Some(existing) = params.remove("target_seeds") {
                if let Some(arr) = existing.as_array() {
                    for entry in arr {
                        merged.push(parse_seed_value(entry)?);
                    }
                }
            }
            merged.sort_unstable();
            merged.dedup();
            params.insert("target_seeds".into(), serde_json::to_value(merged)?);
        }

        // Step 2: resolve `entry_rng_lut` preimage expansion.
        if let Some(path) = params.remove("entry_rng_lut") {
            let path = atlas_dir.join(path.as_str().context("entry_rng_lut must be a path")?);
            let lut = RngLut::load(&path).with_context(|| format!("loading {}", path.display()))?;
            let targets: Vec<u16> = serde_json::from_value(
                params
                    .remove("target_seeds")
                    .context("entry_rng_lut requires downstream target_seeds")?,
            )?;
            let mut upstream: Vec<u16> = targets
                .into_iter()
                .flat_map(|seed| lut.preimage(seed).iter().copied())
                .collect();
            upstream.sort_unstable();
            upstream.dedup();
            ensure!(
                !upstream.is_empty(),
                "entry_rng_lut cannot reach any downstream target seed"
            );
            params.insert("target_seeds".into(), serde_json::to_value(upstream)?);
        }
    }
    if let Some(children) = lens.get_mut("children").and_then(Value::as_array_mut) {
        for child in children {
            expand_lens(child, atlas_dir)?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn affine_uses_retail_cycle_and_inverts_transients() {
        let lut = RngLut::from_bytes(&1u16.to_le_bytes()).unwrap();
        assert_eq!(lut.apply(0), 0xe074);
        assert_eq!(lut.apply(22026), 0xe074);
        assert_eq!(lut.preimage(0xe074), &[0, 22026]);
        assert_eq!(CYCLE.values.len(), 65114);
        assert_eq!(
            RngLut::from_bytes(&65114u16.to_le_bytes())
                .unwrap()
                .apply(22026),
            0
        );
    }

    #[test]
    fn nonlinear_preimages_include_every_input() {
        let table: Vec<u8> = (0..=u16::MAX).flat_map(|n| (n % 7).to_le_bytes()).collect();
        let lut = RngLut::from_bytes(&table).unwrap();
        assert_eq!(lut.apply(u16::MAX), 1);
        assert!(lut.preimage(7).is_empty());
        assert_eq!(&lut.preimage(3)[..3], &[3, 10, 17]);
        assert_eq!((0..7).map(|n| lut.preimage(n).len()).sum::<usize>(), SEEDS);
        assert!(RngLut::from_bytes(&[5]).is_err());
    }

    #[test]
    fn rng_lens_marks_backward_targets() {
        let path =
            std::env::temp_dir().join(format!("venturi-lens-{}.rnglut.bin", std::process::id()));
        std::fs::write(&path, 1u16.to_le_bytes()).unwrap();
        let schema = serde_json::json!({"kind":"Root","children":[{
            "kind":"RngLens", "params":{"center":[0,0,0],"radius":100,
              "entry_rng_lut":path.file_name().unwrap().to_str().unwrap(), "target_seeds":[0xe074]}
        }]});
        let expanded = expand_atlas(&schema.to_string(), path.parent().unwrap()).unwrap();
        std::fs::remove_file(path).unwrap();
        let tree = crate::objective::Tree::load(&expanded).unwrap();
        let mut st = crate::testutil::st([0.0; 3], 0.0, 6, 1, 0);
        st.rng_seed = 22026;
        assert!(tree.key(&st).contains(&(1, 2, 1)));
        st.rng_seed = 0xe074;
        assert!(!tree.key(&st).contains(&(1, 2, 1)));
        assert_eq!(
            serde_json::from_str::<Value>(&expanded).unwrap()["children"][0]["params"]["target_seeds"],
            serde_json::json!([0, 22026])
        );
    }

    #[test]
    fn target_seeds_file_expands_array_object_and_chains_with_entry_rng_lut() {
        let dir = std::env::temp_dir().join(format!("venturi-seeds-file-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);

        // 1. Plain JSON array of u16 (+ hex strings), merged with inline target_seeds.
        let arr_path = dir.join("basin_arr.json");
        std::fs::write(&arr_path, r#"[4660, "0x89a8", 4660]"#).unwrap();
        let schema1 = serde_json::json!({
            "atlas": {
                "kind": "Root",
                "children": [{
                    "kind": "RngLens",
                    "params": {
                        "level": 9,
                        "center": [0, 0, 0],
                        "radius": 200,
                        "target_seeds_file": "basin_arr.json",
                        "target_seeds": [100]
                    }
                }]
            }
        });
        let exp1 = expand_atlas(&schema1.to_string(), &dir).unwrap();
        let v1: Value = serde_json::from_str(&exp1).unwrap();
        assert_eq!(
            v1["atlas"]["children"][0]["params"]["target_seeds"],
            serde_json::json!([100, 4660, 0x89a8])
        );
        assert!(v1["atlas"]["children"][0]["params"].get("target_seeds_file").is_none());

        // 2. Object format `{"target_seeds": [...]}` chained BEFORE `entry_rng_lut`!
        let obj_path = dir.join("basin_obj.json");
        std::fs::write(&obj_path, r#"{"meta": "gpu", "target_seeds": [57460]}"#).unwrap(); // 0xe074 == 57460
        let lut_path = dir.join("step1.rnglut.bin");
        std::fs::write(&lut_path, 1u16.to_le_bytes()).unwrap();
        let schema2 = serde_json::json!({
            "kind": "Root",
            "children": [{
                "kind": "RngLens",
                "params": {
                    "level": 6,
                    "center": [0, 0, 0],
                    "radius": 200,
                    "target_seeds_file": "basin_obj.json",
                    "entry_rng_lut": "step1.rnglut.bin"
                }
            }]
        });
        let exp2 = expand_atlas(&schema2.to_string(), &dir).unwrap();
        let tree = crate::objective::Tree::load(&exp2).unwrap();
        let mut st = crate::testutil::st([0.0; 3], 0.0, 6, 1, 0);
        st.rng_seed = 22026;
        assert!(tree.key(&st).contains(&(1, 2, 1)), "preimage of target_seeds_file seed 0xe074 must hit");
        st.rng_seed = 0xe074;
        assert!(!tree.key(&st).contains(&(1, 2, 1)));

        let _ = std::fs::remove_dir_all(&dir);
    }
}

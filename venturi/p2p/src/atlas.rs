//! Atlases that need no files: `--builtin-atlas <name>` (embedded in the
//! binary) and `--atlas-url <url>` (fetched). Either becomes a file in a
//! private temp directory (whose name we choose) that the search loads as it
//! would any `--atlas`.

use std::path::PathBuf;

use anyhow::{Context, Result, ensure};

use crate::fetch;

pub const BUILTIN: &[(&str, &str)] = &[
    ("star16_moatwarp_jp", include_str!("../../engine/atlases/star16_moatwarp_jp.json")),
    ("star120_jp", include_str!("../../engine/atlases/star120_jp.json")),
];

const BUILTIN_BASINS: &[(&str, &str)] = &[
    ("basins/jp_wf100c_rel940_180.json", include_str!("../../engine/atlases/basins/jp_wf100c_rel940_180.json")),
    ("basins/ttc100c_gpu_op8_top512.json", include_str!("../../engine/atlases/basins/ttc100c_gpu_op8_top512.json")),
    ("basins/jp_bbh100c_rel1875.json", include_str!("../../engine/atlases/basins/jp_bbh100c_rel1875.json")),
    ("basins/jp_bob100c_rel2100.json", include_str!("../../engine/atlases/basins/jp_bob100c_rel2100.json")),
    ("basins/jp_hmc100c_rel2205.json", include_str!("../../engine/atlases/basins/jp_hmc100c_rel2205.json")),
    ("basins/jp_jrb100c_rel525.json", include_str!("../../engine/atlases/basins/jp_jrb100c_rel525.json")),
    ("basins/jp_sl100c_rel900.json", include_str!("../../engine/atlases/basins/jp_sl100c_rel900.json")),
    ("basins/jp_ssl100c_rel1065.json", include_str!("../../engine/atlases/basins/jp_ssl100c_rel1065.json")),
    ("basins/jp_thi100c_rel1755.json", include_str!("../../engine/atlases/basins/jp_thi100c_rel1755.json")),
    ("basins/jp_ttm100c_rel2220.json", include_str!("../../engine/atlases/basins/jp_ttm100c_rel2220.json")),
    ("basins/jp_wdw100c_rel1200.json", include_str!("../../engine/atlases/basins/jp_wdw100c_rel1200.json")),
    ("basins/us_bbh100c_rel1875.json", include_str!("../../engine/atlases/basins/us_bbh100c_rel1875.json")),
    ("basins/us_bob100c_rel2100.json", include_str!("../../engine/atlases/basins/us_bob100c_rel2100.json")),
    ("basins/us_hmc100c_rel2205.json", include_str!("../../engine/atlases/basins/us_hmc100c_rel2205.json")),
    ("basins/us_jrb100c_rel525.json", include_str!("../../engine/atlases/basins/us_jrb100c_rel525.json")),
    ("basins/us_sl100c_rel900.json", include_str!("../../engine/atlases/basins/us_sl100c_rel900.json")),
    ("basins/us_ssl100c_rel1065.json", include_str!("../../engine/atlases/basins/us_ssl100c_rel1065.json")),
    ("basins/us_thi100c_rel1635.json", include_str!("../../engine/atlases/basins/us_thi100c_rel1635.json")),
    ("basins/us_ttm100c_rel2220.json", include_str!("../../engine/atlases/basins/us_ttm100c_rel2220.json")),
    ("basins/us_wdw100c_rel1200.json", include_str!("../../engine/atlases/basins/us_wdw100c_rel1200.json")),
    ("basins/us_wf100c_rel945.json", include_str!("../../engine/atlases/basins/us_wf100c_rel945.json")),
];

/// Inline any `BUILTIN_BASINS` referenced via `target_seeds_file` inside a shipped
/// built-in atlas so `TempAtlas::builtin` produces a completely self-contained file
/// with zero external path dependencies.
fn expand_builtin_basins(text: &str) -> Result<String> {
    if !text.contains("target_seeds_file") {
        return Ok(text.to_owned());
    }
    let mut v: serde_json::Value = serde_json::from_str(text)?;
    fn walk(node: &mut serde_json::Value) -> Result<()> {
        if let Some(obj) = node.as_object_mut() {
            if obj.get("kind").and_then(|k| k.as_str()) == Some("RngLens")
                && let Some(params) = obj.get_mut("params").and_then(|p| p.as_object_mut())
                && let Some(rel) = params.remove("target_seeds_file")
                && !rel.is_null()
            {
                let rel = rel.as_str().context("builtin target_seeds_file must be a string")?;
                let raw = BUILTIN_BASINS
                    .iter()
                    .find(|(k, _)| *k == rel)
                    .map(|(_, data)| *data)
                    .with_context(|| format!("unknown builtin basin {rel:?}"))?;
                let parsed: serde_json::Value = serde_json::from_str(raw)?;
                let seeds = parsed
                    .get("target_seeds")
                    .cloned()
                    .unwrap_or(parsed);
                params.insert("target_seeds".into(), seeds);
            }
            for child in obj.values_mut() {
                walk(child)?;
            }
        } else if let Some(arr) = node.as_array_mut() {
            for item in arr {
                walk(item)?;
            }
        }
        Ok(())
    }
    walk(&mut v)?;
    Ok(serde_json::to_string(&v)?)
}

pub fn builtin(name: &str) -> Result<&'static str> {
    BUILTIN.iter().find(|(n, _)| *n == name).map(|(_, t)| *t).with_context(|| {
        format!("unknown built-in atlas {name:?} (have: {})", BUILTIN.iter().map(|(n, _)| *n).collect::<Vec<_>>().join(", "))
    })
}

/// A file name stem made only of `[A-Za-z0-9_-]`, from the last path segment of a URL.
pub fn stem_of_url(url: &str) -> String {
    let seg = fetch::check_url(url).ok().and_then(|u| u.path_segments().and_then(|mut s| s.next_back().map(str::to_string))).unwrap_or_default();
    let seg = seg.strip_suffix(".json").unwrap_or(&seg);
    let s: String = seg.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '_' || *c == '-').take(48).collect();
    if s.is_empty() { "atlas".into() } else { s }
}

/// The text is a JSON object with an `atlas` tree (what `Tree::load` reads):
/// a cheap check before it is written anywhere. The search validates the rest.
pub fn check_atlas_text(t: &str) -> Result<()> {
    let v: serde_json::Value = serde_json::from_str(t).context("atlas is not valid JSON")?;
    ensure!(v.get("atlas").is_some_and(|a| a.is_object()), "atlas JSON has no \"atlas\" object");
    Ok(())
}

/// Keys that name a file: never allowed with a non-empty string in an atlas
/// from the network (the search would open that path: `/dev/zero`, a FIFO, a
/// UNC path). `config.trick_pool` is the only such field the search reads; the
/// scan also refuses anything else that looks like one, at any depth.
pub fn check_fetched_atlas(t: &str) -> Result<()> {
    check_atlas_text(t)?;
    let v: serde_json::Value = serde_json::from_str(t)?;
    if let Some(p) = v.pointer("/config/trick_pool").filter(|p| !p.is_null()) {
        let ok = p.as_str().is_some_and(|s| matches!(s.trim(), "" | "builtin"));
        ensure!(ok, "fetched atlas sets config.trick_pool to a file path; only \"builtin\" or nothing is allowed for atlases from the network");
    }
    fn walk(v: &serde_json::Value, at: &str) -> Result<()> {
        match v {
            serde_json::Value::Object(m) => {
                for (k, x) in m {
                    let kl = k.to_ascii_lowercase();
                    let names_file = kl.contains("path") || kl.contains("file") || kl == "trick_pool";
                    if names_file && !(kl == "trick_pool" && at == "/config") {
                        ensure!(x.as_str().is_none_or(|s| s.trim().is_empty()) && !x.is_array() && !x.is_object(), "fetched atlas has a file-naming field {at}/{k}; not allowed for atlases from the network");
                    }
                    walk(x, &format!("{at}/{k}"))?;
                }
            }
            serde_json::Value::Array(a) => a.iter().try_for_each(|x| walk(x, at))?,
            _ => {}
        }
        Ok(())
    }
    walk(&v, "")
}

/// The name (and so the `runs/<name>` directory) of an atlas fetched from
/// `url`: a distinct prefix and a hash of the URL, never just what the page
/// says, so it cannot land in an existing run's directory.
pub fn fetched_name(url: &str) -> String {
    let h = blake3::hash(url.trim().as_bytes());
    format!("url-{}-{}", stem_of_url(url).chars().take(24).collect::<String>(), &h.to_hex()[..8])
}

/// A private temp directory holding one atlas file; removed on drop.
pub struct TempAtlas {
    dir: PathBuf,
    pub path: String,
}

impl TempAtlas {
    pub fn write(stem: &str, text: &str) -> Result<TempAtlas> {
        check_atlas_text(text)?;
        ensure!(!stem.is_empty() && stem.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-'), "bad atlas name");
        let dir = std::env::temp_dir().join(format!("venturi-p2p-{}-{:08x}", std::process::id(), rand::random::<u32>()));
        let mut b = std::fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            b.mode(0o700);
        }
        b.create(&dir).with_context(|| format!("creating {}", dir.display()))?;
        let f = dir.join(format!("{stem}.json"));
        std::fs::write(&f, text)?;
        let path = f.to_str().context("temp path is not UTF-8")?.to_string();
        Ok(TempAtlas { dir, path })
    }

    pub async fn fetch(url: &str) -> Result<TempAtlas> {
        let text = fetch::get_text(url, fetch::MAX_ATLAS_BYTES).await.context("--atlas-url")?;
        check_fetched_atlas(&text)?;
        TempAtlas::write(&fetched_name(url), &text)
    }

    /// The temp directory (so a signal handler can remove it).
    pub fn dir(&self) -> PathBuf {
        self.dir.clone()
    }

    pub fn builtin(name: &str) -> Result<TempAtlas> {
        let expanded = expand_builtin_basins(builtin(name)?)?;
        TempAtlas::write(name, &expanded)
    }
}

impl Drop for TempAtlas {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn builtin_atlases_are_valid_and_unknown_names_listed() {
        for (n, t) in BUILTIN {
            check_atlas_text(t).unwrap_or_else(|e| panic!("{n}: {e}"));
        }
        let e = builtin("nope").unwrap_err().to_string();
        assert!(e.contains("star16_moatwarp_jp") && e.contains("star120_jp"));
    }

    #[test]
    fn url_stems_are_sanitised() {
        assert_eq!(stem_of_url("https://x.org/a/star120_jp.json?x=1"), "star120_jp");
        assert_eq!(stem_of_url("https://x.org/../..%2f$(rm).json"), "2frm");
        assert_eq!(stem_of_url("https://x.org/"), "atlas");
    }

    #[test]
    fn fetched_atlases_cannot_name_files() {
        let ok = |c: &str| check_fetched_atlas(&format!(r#"{{"config": {c}, "atlas": {{}}}}"#));
        assert!(ok("{}").is_ok());
        assert!(ok(r#"{"trick_pool": null}"#).is_ok());
        assert!(ok(r#"{"trick_pool": ""}"#).is_ok());
        assert!(ok(r#"{"trick_pool": "builtin"}"#).is_ok());
        for bad in ["/dev/zero", "/tmp/fifo", r"\\\\host\\share\\x", "tricks.json", "../x"] {
            assert!(ok(&format!(r#"{{"trick_pool": {}}}"#, serde_json::to_string(bad).unwrap())).is_err(), "{bad}");
        }
        assert!(check_fetched_atlas(r#"{"atlas": {"params": {"spots_file": "/dev/zero"}}}"#).is_err());
        assert!(check_fetched_atlas(r#"{"atlas": {"params": {"target_seeds_file": "basins/x.json"}}}"#).is_err());
        // The shipped built-in atlases (after resolving embedded BUILTIN_BASINS) are clean.
        for (n, t) in BUILTIN {
            let expanded = expand_builtin_basins(t).unwrap_or_else(|e| panic!("{n}: {e}"));
            check_fetched_atlas(&expanded).unwrap_or_else(|e| panic!("{n}: {e}"));
        }
    }

    #[test]
    fn fetched_names_are_prefixed_and_hashed() {
        let a = fetched_name("https://x.org/star120_jp.json");
        assert!(a.starts_with("url-star120_jp-") && a.len() == "url-star120_jp-".len() + 8, "{a}");
        assert_ne!(a, fetched_name("https://y.org/star120_jp.json"));
        assert!(fetched_name("https://x.org/").starts_with("url-atlas-"));
        // Never equal to a plain run name like `star120_jp`.
        assert_ne!(a, "star120_jp");
    }

    #[test]
    fn temp_atlas_is_private_and_cleaned_up() {
        let d;
        {
            let t = TempAtlas::builtin("star16_moatwarp_jp").unwrap();
            assert!(std::fs::read_to_string(&t.path).unwrap().contains("atlas"));
            d = t.dir.clone();
        }
        assert!(!d.exists());
        assert!(TempAtlas::write("x", "{}").is_err());
    }
}

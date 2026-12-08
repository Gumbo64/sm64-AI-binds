//! The node's identity in a file: 32 raw bytes, made (0600, never clobbering)
//! if missing, refused with an error if malformed. The key is never printed.

use std::io::Write;
use std::path::Path;

use anyhow::{Context, Result, bail};
use iroh::SecretKey;

fn parse(p: &Path, b: &[u8]) -> Result<SecretKey> {
    let Ok(k) = <[u8; 32]>::try_from(b) else {
        bail!(
            "secret key file {} is malformed: {} bytes, expected exactly 32 raw bytes. Not touching it; fix or delete the file (deleting gives a new identity).",
            p.display(),
            b.len()
        );
    };
    Ok(SecretKey::from_bytes(&k))
}

fn read_existing(p: &Path) -> Result<SecretKey> {
    let md = std::fs::metadata(p).with_context(|| format!("secret key file {}", p.display()))?;
    anyhow::ensure!(md.is_file(), "secret key file {} is not a regular file", p.display());
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if md.permissions().mode() & 0o077 != 0 {
            eprintln!("warning: secret key file {} is readable by other users; run chmod 600 on it", p.display());
        }
    }
    // Bounded read: a wrong path must not slurp a huge file.
    anyhow::ensure!(md.len() <= 4096, "secret key file {} is malformed: {} bytes, expected exactly 32 raw bytes", p.display(), md.len());
    let b = std::fs::read(p).with_context(|| format!("reading secret key file {}", p.display()))?;
    parse(p, &b)
}

fn private_options() -> std::fs::OpenOptions {
    let mut o = std::fs::OpenOptions::new();
    o.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        o.mode(0o600);
    }
    o
}

/// The key in `p`; if there is no such file, a fresh key written there
/// atomically (a private temp file linked into place, so a concurrent start
/// or a crash never leaves a short file) with mode 0600.
pub fn load_or_create(p: &Path) -> Result<SecretKey> {
    match std::fs::symlink_metadata(p) {
        Ok(_) => return read_existing(p),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(e).with_context(|| format!("secret key file {}", p.display())),
    }
    let key = SecretKey::generate();
    let dir = p.parent().filter(|d| !d.as_os_str().is_empty()).unwrap_or_else(|| Path::new("."));
    let name = p.file_name().context("secret key path has no file name")?.to_string_lossy();
    // A random suffix: a leftover from a crash (or the same pid in a new container) never blocks us.
    let tmp = dir.join(format!(".{name}.{:016x}.tmp", rand::random::<u64>()));
    let written = (|| -> Result<()> {
        let mut f = private_options().open(&tmp).with_context(|| format!("creating {} (is the directory writable?)", tmp.display()))?;
        f.write_all(&key.to_bytes())?;
        f.sync_all()?;
        Ok(())
    })();
    if let Err(e) = written {
        let _ = std::fs::remove_file(&tmp);
        return Err(e);
    }
    let linked = std::fs::hard_link(&tmp, p);
    let _ = std::fs::remove_file(&tmp);
    match linked {
        Ok(()) => Ok(key),
        // Someone made it first: theirs is the identity.
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => read_existing(p),
        // No hard links here (FAT, some phone storage): still never overwrite.
        Err(_) => {
            let mut f = private_options().open(p).with_context(|| format!("creating secret key file {}", p.display()))?;
            f.write_all(&key.to_bytes())?;
            f.sync_all()?;
            Ok(key)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmpdir(name: &str) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("venturi-keyfile-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn creates_once_then_reloads_the_same_key_privately() {
        let d = tmpdir("ok");
        let p = d.join("seed.key");
        let a = load_or_create(&p).unwrap();
        let b = load_or_create(&p).unwrap();
        assert_eq!(a.public(), b.public());
        assert_eq!(std::fs::read(&p).unwrap().len(), 32);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(std::fs::metadata(&p).unwrap().permissions().mode() & 0o777, 0o600);
        }
        // No temp file left behind.
        assert_eq!(std::fs::read_dir(&d).unwrap().count(), 1);
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn stale_temp_files_do_not_block_and_failures_leave_none() {
        let d = tmpdir("stale");
        // What an older version left behind for this very pid.
        std::fs::write(d.join(format!(".seed.key.{}.tmp", std::process::id())), b"junk").unwrap();
        let p = d.join("seed.key");
        load_or_create(&p).unwrap();
        assert_eq!(std::fs::read(&p).unwrap().len(), 32);
        // A directory that is not there: an error, and nothing left over.
        assert!(load_or_create(&d.join("nope").join("k")).is_err());
        assert_eq!(std::fs::read_dir(&d).unwrap().count(), 2);
        std::fs::remove_dir_all(&d).unwrap();
    }

    #[test]
    fn refuses_a_malformed_file_and_leaves_it_alone() {
        let d = tmpdir("bad");
        let p = d.join("bad.key");
        std::fs::write(&p, b"short").unwrap();
        let e = load_or_create(&p).unwrap_err().to_string();
        assert!(e.contains("malformed") && e.contains("5 bytes"), "{e}");
        assert_eq!(std::fs::read(&p).unwrap(), b"short");
        std::fs::remove_dir_all(&d).unwrap();
    }
}

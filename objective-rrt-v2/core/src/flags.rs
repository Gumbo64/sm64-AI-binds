//! Typed, process-local feature flags shared by every obrrt crate.
//!
//! The objectives/search crates historically read their `OBRRT_*` switches
//! straight from the process environment, so drivers (`atlas_search`,
//! `atlas_gpu_bench`, matrix mode) used to *mutate* the environment with
//! `std::env::set_var` to install defaults. That is unsound once threads
//! exist and leaks into anything spawned afterwards.
//!
//! This module replaces it: drivers install values through [`set`] /
//! [`set_default`] (an in-process override table, never the OS environment),
//! and every reader calls [`var`] / [`var_os`], which consult the table first
//! and fall back to the real environment. Precedence:
//!
//! 1. an explicit [`set`] (typed driver configuration, e.g. from the Atlas),
//! 2. the real environment variable (an explicit legacy user override),
//! 3. a [`set_default`] value (driver default, ignored when 2 is present).
//!
//! [`set_default`] never shadows a variable present in the environment, so a
//! user's `OBRRT_TECH=...` keeps winning over driver defaults exactly as with
//! the old `set_var`-if-absent idiom.

use std::collections::HashMap;
use std::env::VarError;
use std::ffi::OsString;
use std::sync::{OnceLock, RwLock};

fn table() -> &'static RwLock<HashMap<String, String>> {
    static T: OnceLock<RwLock<HashMap<String, String>>> = OnceLock::new();
    T.get_or_init(|| RwLock::new(HashMap::new()))
}

fn lookup(key: &str) -> Option<String> {
    table().read().unwrap_or_else(|e| e.into_inner()).get(key).cloned()
}

/// Like [`std::env::var`], but sees typed overrides first.
pub fn var<K: AsRef<str>>(key: K) -> Result<String, VarError> {
    let key = key.as_ref();
    match lookup(key) {
        Some(v) => Ok(v),
        None => std::env::var(key),
    }
}

/// Like [`std::env::var_os`], but sees typed overrides first.
pub fn var_os<K: AsRef<str>>(key: K) -> Option<OsString> {
    let key = key.as_ref();
    lookup(key).map(OsString::from).or_else(|| std::env::var_os(key))
}

/// Whether `key` is set either as an override or in the environment.
pub fn is_set(key: &str) -> bool {
    var_os(key).is_some()
}

/// Sets `key` to `val` (overrides the environment). Never touches the OS env.
pub fn set(key: &str, val: impl Into<String>) {
    table().write().unwrap_or_else(|e| e.into_inner()).insert(key.to_string(), val.into());
}

/// Sets `key` to `val` unless it is already set (override or environment).
/// Returns whether the default was installed.
pub fn set_default(key: &str, val: impl Into<String>) -> bool {
    if std::env::var_os(key).is_some() {
        return false;
    }
    let mut t = table().write().unwrap_or_else(|e| e.into_inner());
    if t.contains_key(key) {
        return false;
    }
    t.insert(key.to_string(), val.into());
    true
}

/// Removes an override (the environment, if any, becomes visible again).
pub fn unset(key: &str) {
    table().write().unwrap_or_else(|e| e.into_inner()).remove(key);
}

/// A sorted snapshot of the current overrides (for logs / `cmd.txt`).
pub fn overrides() -> Vec<(String, String)> {
    let mut v: Vec<_> = table().read().unwrap_or_else(|e| e.into_inner()).iter().map(|(k, v)| (k.clone(), v.clone())).collect();
    v.sort();
    v
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn override_is_visible_and_env_untouched() {
        let k = "OBRRT_FLAGS_TEST_OVERRIDE_A";
        assert!(var(k).is_err());
        set(k, "7");
        assert_eq!(var(k).as_deref(), Ok("7"));
        assert_eq!(var_os(k), Some(OsString::from("7")));
        assert!(std::env::var_os(k).is_none(), "process env must not be mutated");
        unset(k);
        assert!(var(k).is_err());
    }

    #[test]
    fn default_respects_existing_values() {
        let k = "OBRRT_FLAGS_TEST_DEFAULT_B";
        assert!(set_default(k, "1"));
        assert!(!set_default(k, "2"), "first default wins");
        assert_eq!(var(k).as_deref(), Ok("1"));
        set(k, "3");
        assert_eq!(var(k).as_deref(), Ok("3"), "explicit set beats default");
        assert!(std::env::var_os(k).is_none());
        assert!(overrides().iter().any(|(kk, v)| kk == k && v == "3"));
        unset(k);
    }

    #[test]
    fn default_never_shadows_real_env() {
        // PATH is always present in the environment.
        let before = std::env::var("PATH").unwrap();
        assert!(!set_default("PATH", "/nope"));
        assert_eq!(var("PATH").unwrap(), before);
    }
}

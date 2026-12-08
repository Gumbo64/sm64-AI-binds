//! The domain set-up obrrt2 does from its environment, shared with the other
//! drivers (spec's `legs`): the steering controller, the movement library
//! (`OBRRT_MOVES=1`) or only its policies (`OBRRT_MOVE_GA=1` without it),
//! the dialog/menu policies (`OBRRT_FAST_MODAL`) and the technique set
//! (`OBRRT_TECH`, "all" by default). Switches read lazily where they are used
//! (OBRRT_CALM, _LAKITU_ARC, _PAINTING_FAST, _GP_CATCH, _SWIM_HOLD, the
//! search's OBRRT_MOVE_GA*) need nothing here.
//!
//! Drivers configure it through the typed [`ObjCfg`] + [`configure`], which
//! write into [`obrrt_core::flags`] (an in-process table) and never mutate
//! the process environment. [`from_env`] is the legacy shim (`obrrt2`,
//! `agent`, `spec`, `policy`): it is `configure(&ObjCfg::default())`, i.e.
//! exactly the old behaviour of reading only the real environment.

use obrrt_core::flags;

/// Typed objective configuration. Every field is optional; `None` leaves the
/// switch to the environment / earlier configuration.
///
/// * `defaults`: `OBRRT_*` driver defaults, installed only where neither the
///   environment nor an earlier typed setting has the key (the old
///   `set_var`-if-absent idiom).
/// * `tech`, `moatwarp`, `exclude_kinds`: Atlas-declared values. Like
///   `defaults`, an explicit environment variable still overrides them
///   (legacy CLI overrides keep working).
#[derive(Clone, Debug, Default, PartialEq)]
pub struct ObjCfg {
    pub defaults: Vec<(String, String)>,
    pub tech: Option<String>,
    pub moatwarp: Option<bool>,
    pub exclude_kinds: Option<Vec<String>>,
}

impl ObjCfg {
    /// Adds a default `key=val` (builder style).
    pub fn default_flag(mut self, key: &str, val: &str) -> Self {
        self.defaults.push((key.to_string(), val.to_string()));
        self
    }

    /// Installs the flags into [`obrrt_core::flags`] without running the
    /// domain installers (for drivers that call [`configure`] later, or
    /// not at all). Never touches the process environment.
    pub fn apply_flags(&self) {
        if let Some(t) = &self.tech {
            flags::set_default("OBRRT_TECH", t.as_str());
        }
        if let Some(m) = self.moatwarp {
            flags::set_default("OBRRT_MOATWARP", if m { "1" } else { "0" });
        }
        if let Some(x) = self.exclude_kinds.as_ref().filter(|x| !x.is_empty()) {
            flags::set_default("OBRRT_EXCLUDE_KINDS", x.join(","));
        }
        for (k, v) in &self.defaults {
            flags::set_default(k, v.as_str());
        }
    }
}

/// Applies `cfg` ([`ObjCfg::apply_flags`]) then installs it all; returns the
/// effective OBRRT_TECH value and the enabled technique names.
pub fn configure(cfg: &ObjCfg) -> Result<(String, Vec<&'static str>), String> {
    cfg.apply_flags();
    crate::moves::install_controller();
    // OBRRT_FAST_MODAL=0: the old dialog/menu macros (A every 4th frame)
    // instead of the frame-optimal policies (menu.rs).
    if let Ok(v) = flags::var("OBRRT_FAST_MODAL") {
        crate::set_fast_modal(v != "0");
    }
    let on = |k: &str| flags::var(k).is_ok_and(|v| v == "1");
    // OBRRT_MOVES=1: steering's ground/air mode through the movement library.
    if on("OBRRT_MOVES") {
        crate::moves::install();
    }
    // OBRRT_MOVE_GA=1 without OBRRT_MOVES: the library offers only its
    // policies (search/src/movegenome.rs), the default steering stays generic.
    if on("OBRRT_MOVE_GA") && !on("OBRRT_MOVES") {
        crate::moves::install_policies();
    }
    // OBRRT_TECH: which speedrun-technique objectives are on (extra/tech/mod.rs).
    let tech = flags::var("OBRRT_TECH").unwrap_or_else(|_| "all".into());
    crate::extra::tech::configure(&tech)?;
    Ok((tech, crate::extra::tech::enabled_names()))
}

/// Legacy shim: installs it all from the environment (plus any typed flags
/// already set); returns the OBRRT_TECH value and the enabled technique names.
pub fn from_env() -> Result<(String, Vec<&'static str>), String> {
    configure(&ObjCfg::default())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    static FLAG_TEST: Mutex<()> = Mutex::new(());

    #[test]
    fn apply_flags_sets_typed_values_without_touching_env() {
        let _guard = FLAG_TEST.lock().unwrap();
        let cfg = ObjCfg::default()
            .default_flag("OBRRT_OBJCFG_TEST_DEFAULT", "1")
            .default_flag("OBRRT_OBJCFG_TEST_DEFAULT", "2");
        cfg.apply_flags();
        assert_eq!(flags::var("OBRRT_OBJCFG_TEST_DEFAULT").as_deref(), Ok("1"), "first default wins");
        assert!(std::env::var_os("OBRRT_OBJCFG_TEST_DEFAULT").is_none(), "env must stay untouched");
        flags::unset("OBRRT_OBJCFG_TEST_DEFAULT");
    }

    #[test]
    fn empty_cfg_is_noop() {
        let _guard = FLAG_TEST.lock().unwrap();
        let before = flags::overrides();
        ObjCfg::default().apply_flags();
        assert_eq!(flags::overrides(), before);
    }

    #[test]
    fn configure_typed_tech_matches_atlas() {
        let _guard = FLAG_TEST.lock().unwrap();
        // Only meaningful when the user has not exported OBRRT_TECH etc.
        if std::env::var_os("OBRRT_TECH").is_some() || std::env::var_os("OBRRT_EXCLUDE_KINDS").is_some() {
            return;
        }
        let cfg = ObjCfg {
            tech: Some("all,-moatwarp".into()),
            moatwarp: Some(false),
            exclude_kinds: Some(vec!["Sign::Read".into(), "Mario::Wait".into()]),
            ..Default::default()
        };
        let (tech, names) = configure(&cfg).expect("configure");
        assert_eq!(tech, "all,-moatwarp");
        assert!(!names.contains(&"moatwarp"));
        assert_eq!(flags::var("OBRRT_EXCLUDE_KINDS").as_deref(), Ok("Sign::Read,Mario::Wait"));
        assert_eq!(flags::var("OBRRT_MOATWARP").as_deref(), Ok("0"));
        for k in ["OBRRT_TECH", "OBRRT_MOATWARP", "OBRRT_EXCLUDE_KINDS"] {
            assert!(std::env::var_os(k).is_none(), "{k} leaked into env");
        }
    }
}

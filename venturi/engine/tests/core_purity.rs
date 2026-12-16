//! Layer 1 of the core-engine gate: the core search files stay free of SM64 knowledge.
//! See `venturi/docs/CORE_VS_MARKETPLACE.md`.
//!
//! A text scan, so it needs no ROM and no WASM. Comments and `#[cfg(test)]` items are
//! ignored. Some rules allow nothing. The others are ratchets: the leaks that are already
//! there are counted, and no file may gain one.

use std::fs;
use std::path::{Path, PathBuf};

const GUIDE: &str = "venturi/docs/CORE_VS_MARKETPLACE.md";

/// The most a file may hold. These numbers only go down: when you remove a leak, lower its
/// number in the same commit. Never raise one.
struct Ceiling {
    file: &'static str,
    /// String literals that name an SM64 behaviour (`"bhv..."`).
    behaviors: usize,
    /// String literals that name a directive (`"Star::Collect"`).
    directives: usize,
    /// Comparisons of a raw key field (`e.1 == 4`).
    key_fields: usize,
}

const fn ceiling(file: &'static str, behaviors: usize, directives: usize, key_fields: usize) -> Ceiling {
    Ceiling { file, behaviors, directives, key_fields }
}

const CEILINGS: [Ceiling; 8] = [
    ceiling("archive", 2, 6, 12),
    ceiling("search", 0, 11, 1),
    ceiling("ga", 0, 200, 0),
    ceiling("speed", 2, 14, 8),
    ceiling("validate", 1, 13, 0),
    ceiling("directive_bandit", 0, 0, 0),
    ceiling("sampling", 0, 0, 0),
    ceiling("m64", 0, 0, 0),
];

/// Hacks that were deleted from core: string literals (whole) and code (without spaces).
const DELETED_NAMES: [&str; 8] = [
    "in_bitdw_hall",
    "in_wf_room",
    "in_ccm_room",
    "in_bob_room",
    "in_pss_room",
    "BitFSBullySpeedTier",
    "BitFSSquishSite",
    "BitFSDryTiltExit",
];
const DELETED_CODE: [&str; 1] = ["hold*12"];

/// Closures that compare two items run many times per item, so a draw inside one favours
/// whoever is compared last. Draw once per item: `sampling::select_best_arm`.
const COMPARATORS: [&str; 4] = [".max_by(", ".min_by(", ".sort_by(", ".sort_unstable_by("];

// ---------- the scanner ----------

#[derive(Clone, Debug, PartialEq)]
enum Tok {
    /// Code, with whitespace kept only between two words.
    Code(char),
    /// The contents of a string literal.
    Str(String),
}

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

/// Rust source without its comments.
fn lex(src: &str) -> Vec<Tok> {
    let s: Vec<char> = src.chars().collect();
    let at = |i: usize| s.get(i).copied().unwrap_or('\0');
    let mut out: Vec<Tok> = Vec::new();
    let mut gap = false;
    let mut i = 0;
    while i < s.len() {
        let c = s[i];
        if c.is_whitespace() {
            (gap, i) = (true, i + 1);
        } else if c == '/' && at(i + 1) == '/' {
            while i < s.len() && s[i] != '\n' {
                i += 1;
            }
        } else if c == '/' && at(i + 1) == '*' {
            let mut depth = 0;
            loop {
                match (at(i), at(i + 1)) {
                    ('/', '*') => (depth, i) = (depth + 1, i + 2),
                    ('*', '/') => (depth, i) = (depth - 1, i + 2),
                    _ => i += 1,
                }
                if depth == 0 || i >= s.len() {
                    break;
                }
            }
            gap = true;
        } else if let Some(hashes) = raw_string(&s, i) {
            let close: String = std::iter::once('"').chain(std::iter::repeat_n('#', hashes)).collect();
            let body: String = s[i + hashes + 2..].iter().collect();
            let len = body.find(&close).expect("an unterminated raw string");
            i += hashes + 2 + body[..len].chars().count() + close.len();
            out.push(Tok::Str(body[..len].to_string()));
        } else if c == '"' {
            let start = i + 1;
            i = start;
            while at(i) != '"' {
                i += if at(i) == '\\' { 2 } else { 1 };
            }
            out.push(Tok::Str(s[start..i].iter().collect()));
            i += 1;
        } else if c == '\'' && (at(i + 1) == '\\' || at(i + 2) == '\'') {
            // A character literal (a lifetime has no closing quote).
            i += if at(i + 1) == '\\' { 3 } else { 2 };
            while at(i) != '\'' {
                i += 1;
            }
            i += 1;
        } else {
            if gap && is_word(c) && matches!(out.last(), Some(Tok::Code(p)) if is_word(*p)) {
                out.push(Tok::Code(' '));
            }
            out.push(Tok::Code(c));
            (gap, i) = (false, i + 1);
        }
    }
    out
}

/// The number of `#` if a raw string (`r"`, `r#"`) starts at `i`.
fn raw_string(s: &[char], i: usize) -> Option<usize> {
    // `br"` is raw too; `for"` isn't anything.
    let starts_word = i == 0 || !is_word(s[i - 1]) || (s[i - 1] == 'b' && (i == 1 || !is_word(s[i - 2])));
    if s[i] != 'r' || !starts_word {
        return None;
    }
    let hashes = s[i + 1..].iter().take_while(|&&c| c == '#').count();
    (s.get(i + 1 + hashes) == Some(&'"')).then_some(hashes)
}

/// Drops every item, field or statement marked `#[cfg(test)]`.
fn without_tests(toks: Vec<Tok>) -> Vec<Tok> {
    let marker: Vec<Tok> = "#[cfg(test)]".chars().map(Tok::Code).collect();
    let mut out = Vec::with_capacity(toks.len());
    let mut i = 0;
    while i < toks.len() {
        if toks[i..].starts_with(&marker) {
            i = end_of_item(&toks, i + marker.len());
        } else {
            out.push(toks[i].clone());
            i += 1;
        }
    }
    out
}

/// Past the item at `i`: its body's `}`, or the `;` or (for a field or match arm) `,` that
/// ends it. A `}` that closes the enclosing block is left in place.
fn end_of_item(toks: &[Tok], mut i: usize) -> usize {
    while toks[i..].starts_with(&[Tok::Code('#'), Tok::Code('[')]) {
        i += 1 + toks[i..].iter().position(|t| *t == Tok::Code(']')).unwrap();
    }
    let head: String = code(&toks[i..toks.len().min(i + 60)]);
    let is_item = ["pub", "fn", "mod", "impl", "struct", "enum", "trait", "const", "static", "use", "type", "unsafe", "async"]
        .iter()
        .any(|k| head.strip_prefix(k).is_some_and(|rest| !rest.starts_with(is_word)));
    let mut depth = 0;
    while i < toks.len() {
        match toks[i] {
            Tok::Code('(' | '[' | '{') => depth += 1,
            Tok::Code(')' | ']') => depth -= 1,
            Tok::Code('}') if depth == 0 => return i,
            Tok::Code('}') => {
                depth -= 1;
                if depth == 0 {
                    return i + 1;
                }
            }
            Tok::Code(';') if depth == 0 => return i + 1,
            Tok::Code(',') if depth == 0 && !is_item => return i + 1,
            _ => {}
        }
        i += 1;
    }
    i
}

/// The code alone, each string literal shown as `""`.
fn code(toks: &[Tok]) -> String {
    let mut s = String::new();
    for t in toks {
        match t {
            Tok::Code(c) => s.push(*c),
            Tok::Str(_) => s.push_str("\"\""),
        }
    }
    s
}

struct Production {
    code: String,
    strings: Vec<String>,
}

fn production(src: &str) -> Production {
    let toks = without_tests(lex(src));
    let strings = toks.iter().filter_map(|t| if let Tok::Str(s) = t { Some(s.clone()) } else { None }).collect();
    Production { code: code(&toks), strings }
}

/// The argument lists of every call to one of [`COMPARATORS`] that draws a random number.
fn draws_in_comparators(code: &str) -> Vec<&str> {
    let mut bad = Vec::new();
    for call in COMPARATORS {
        for (at, _) in code.match_indices(call) {
            let args = &code[at + call.len() - 1..];
            let mut depth = 0;
            let end = args
                .find(|c| {
                    depth += match c {
                        '(' => 1,
                        ')' => -1,
                        _ => 0,
                    };
                    depth == 0
                })
                .unwrap_or(args.len());
            let args = &args[..end];
            // `rng` on its own is a generator; `cell.rng` is the game's seed, plain data.
            let generator = args.match_indices("rng").any(|(i, _)| {
                let before = args[..i].chars().next_back().unwrap_or(' ');
                !is_word(before) && before != '.' && !args[i + 3..].starts_with(is_word)
            });
            if generator || args.contains(".sample") || args.contains(".random") {
                bad.push(&code[at..at + call.len() - 1 + end.min(120)]);
            }
        }
    }
    bad
}

fn is_behavior(s: &str) -> bool {
    s.starts_with("bhv")
}

fn is_directive(s: &str) -> bool {
    s.contains("::")
}

fn key_field_checks(code: &str) -> usize {
    code.matches(".1==").count()
}

fn venturi_dir() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf()
}

fn core_files() -> impl Iterator<Item = (&'static Ceiling, Production)> {
    CEILINGS.iter().map(|c| {
        let path = venturi_dir().join(format!("engine/src/{}.rs", c.file));
        let src = fs::read_to_string(&path).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
        (c, production(&src))
    })
}

fn report(problems: Vec<String>) {
    assert!(problems.is_empty(), "\n{}\nThe rules: {GUIDE}\n", problems.join("\n"));
}

// ---------- the gate ----------

#[test]
fn no_random_draw_inside_a_comparator() {
    let mut problems = Vec::new();
    for (c, p) in core_files() {
        for call in draws_in_comparators(&p.code) {
            problems.push(format!("{}.rs draws a random number inside a comparator: {call}\n  Draw once per item, e.g. with sampling::select_best_arm.", c.file));
        }
    }
    report(problems);
}

#[test]
fn deleted_hacks_stay_deleted() {
    let mut problems = Vec::new();
    for (c, p) in core_files() {
        let names = p.strings.iter().map(String::as_str).filter(|s| DELETED_NAMES.contains(s));
        for hack in names.chain(DELETED_CODE.into_iter().filter(|h| p.code.contains(h))) {
            problems.push(format!("{}.rs brings back `{hack}`. It belongs in a Lens, an Objective trait method or the atlas.", c.file));
        }
    }
    report(problems);
}

#[test]
fn no_dead_code_is_allowed() {
    let dead = |(c, p): (&Ceiling, Production)| (p.code.contains("dead_code")).then(|| format!("{}.rs allows dead_code. Delete the unused code instead.", c.file));
    report(core_files().filter_map(dead).collect());
}

#[test]
fn game_knowledge_in_core_only_shrinks() {
    let mut problems = Vec::new();
    for (c, p) in core_files() {
        let strings = |pred: fn(&str) -> bool| p.strings.iter().filter(|s| pred(s)).count();
        for (what, fix, now, max) in [
            ("\"bhv...\" behaviour names", "Put the check in a Lens or Objective", strings(is_behavior), c.behaviors),
            ("\"Directive::Name\" literals", "Add an Objective trait method", strings(is_directive), c.directives),
            ("raw key field checks (`.1 ==`)", "Declare the field's meaning with a LaneRole or Lens trait method", key_field_checks(&p.code), c.key_fields),
        ] {
            if now > max {
                problems.push(format!("{}.rs has {now} {what}, over its ceiling of {max}. {fix}. Don't raise the ceiling.", c.file));
            } else if now < max {
                println!("{}.rs is down to {now} {what}: lower its ceiling from {max} in core_purity.rs", c.file);
            }
        }
    }
    report(problems);
}

/// `venturi/` stands alone: nothing in it uses the old `sm64_ai` crate.
#[test]
fn venturi_does_not_use_the_old_crate() {
    // Split, so that this file doesn't match itself.
    let needles = [concat!("sm64", "_ai::"), concat!("sm64", "-ai =")];
    let mut dirs = vec![venturi_dir()];
    let (mut seen, mut problems) = (0, Vec::new());
    while let Some(dir) = dirs.pop() {
        for entry in fs::read_dir(&dir).unwrap().flatten() {
            let (path, name) = (entry.path(), entry.file_name());
            let (name, kind) = (name.to_string_lossy(), entry.file_type().unwrap());
            if kind.is_dir() && !name.starts_with('.') && !["target", "runs", "logs", "builds", "sessions", "node_modules"].contains(&&*name) {
                dirs.push(path);
            } else if kind.is_file() && (name.ends_with(".rs") || name == "Cargo.toml") {
                seen += 1;
                let text = fs::read_to_string(&path).unwrap();
                if needles.iter().any(|n| text.contains(n)) {
                    problems.push(format!("{} refers to the old sm64_ai crate", path.display()));
                }
            }
        }
    }
    assert!(seen > 100, "only {seen} files scanned under {}", venturi_dir().display());
    report(problems);
}

// ---------- the scanner's own tests ----------

#[test]
fn comments_and_test_items_are_ignored() {
    let p = production(
        r##"
        /* "bhvA" /* nested "X::A" */ still */ // e.1 == 1 "bhvB"
        fn keep<'a>(e: &'a E) -> bool { e . 1  ==  3 && c != '"' && c != '\'' && s == "Y::B" }
        #[cfg(test)]
        #[derive(Debug)]
        fn gone<T, U>(x: [u8; 2]) -> bool { if x { e.1 == 4 } else { f("bhvC}") } }
        struct S { a: u8, #[cfg(test)] hook: Map<A, B>, b: u8 }
        #[cfg(test)] use x::{y, z};
        const R: &str = r#"say "bhvD" \"#;
        #[cfg(test)]
        mod tests { const X: &str = "bhvE"; }
        fn last() {}
        "##,
    );
    assert_eq!(p.strings, ["Y::B", r#"say "bhvD" \"#]);
    assert_eq!(key_field_checks(&p.code), 1);
    for kept in ["fn keep<'a>", "struct S{a:u8,", "b:u8}", "fn last(){}"] {
        assert!(p.code.contains(kept), "{kept} is missing from {}", p.code);
    }
    for gone in ["gone", "tests", "Map", "use x"] {
        assert!(!p.code.contains(gone), "{gone} is still in {}", p.code);
    }
}

#[test]
fn draws_are_found_only_inside_comparators() {
    let bad = |src: &str| draws_in_comparators(&production(src).code).len();
    assert_eq!(bad("v.iter().max_by(|a, b| a.sample(rng).total_cmp(&b.sample(rng)))"), 1);
    assert_eq!(bad("v.sort_by(|a, b| {\n let x: f64 = self.rng.random();\n x.total_cmp(&b.0) })"), 1);
    assert_eq!(bad("v.sort_unstable_by(|a, b| f(a, &mut rng).cmp(&f(b, &mut rng)))"), 1);
    // The seed the game holds is data, and a draw outside the closure is the right way.
    assert_eq!(bad("v.iter().min_by(|a, b| a.rng.cmp(&b.rng)); let x = p.sample(rng);"), 0);
    assert_eq!(bad("v.sort_by(f64::total_cmp); v.iter().map(|p| p.sample(rng)).max_by(|a, b| a.total_cmp(b))"), 0);
}

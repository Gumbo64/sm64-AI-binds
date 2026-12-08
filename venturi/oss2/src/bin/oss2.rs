//! `oss2 <schema.json> [minutes] [seed] [--seed file.m64]... [--noise NAME] [--iterations N] [--frames N] [--out DIR] [--rom FILE]`
//! (default pink noise). Writes runs/<schema stem>/{schema.json, objectives.json, stats.json, cells.jsonl, tree.bin, ...}.
//! See `oss2::run` / `atlas_search --help` for every flag (search parameters are flags, not env vars).

fn main() -> anyhow::Result<()> {
    oss2::run::run(oss2::run::Args::parse(std::env::args())?, false)
}

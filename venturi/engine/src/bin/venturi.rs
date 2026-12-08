//! `venturi <schema.json> [minutes] [seed] [--seed file.m64]... [--noise NAME] [--iterations N] [--frames N] [--out DIR] [--rom FILE]`
//! (default pink noise). Writes runs/<schema stem>/{schema.json, objectives.json, stats.json, cells.jsonl, tree.bin, ...}.
//! See `venturi::run` / `atlas_search --help` for every flag (search parameters are flags, not env vars).

fn main() -> anyhow::Result<()> {
    venturi::run::run(venturi::run::Args::parse(std::env::args())?, false)
}

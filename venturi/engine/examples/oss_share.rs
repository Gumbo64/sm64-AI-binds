//! `cargo run --release --example oss_share -- schemas/zero_star.json [minutes] [seed] [--seed file.m64]... [--noise NAME] [--iterations N] [--out DIR]`
//! `oss`, plus input sharing between states that entered the same zone (every 100 batches).
//! Writes runs/<schema stem>-share/. See `venturi::run`.

fn main() -> anyhow::Result<()> {
    venturi::run::run(venturi::run::Args::parse(std::env::args())?, true)
}

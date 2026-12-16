## What changes, and why

<!-- One or two sentences. For a search result, give the Frame-0 first_hit before and after. -->

## Which layer

The rules are in `venturi/docs/CORE_VS_MARKETPLACE.md`.

- [ ] **Marketplace** (atlases, funnels, Lenses, Directives, tools, docs). Telemetry judges it, no review needed.
  - [ ] A changed atlas passes `venturi_cli.py audit-atlas` with no `[DEAD]` or `[FLICKER]` lens.
- [ ] **Core engine** (`venturi/engine/src/{archive,search,ga,speed,validate,directive_bandit,funnel,sampling,m64}.rs`)
  - [ ] No false monotonicity: a drop, throw, clip or setup never counts as lost progress.
  - [ ] No false holonomy: being close is never taken to mean reachable.
  - [ ] No duplicated sync/async path, and all Thompson credit and cost is accounted for.
  - [ ] No game knowledge: it lives on a Lens or Objective trait, or in the atlas. No `core_purity` ceiling went up.
  - [ ] `python3 tools/venturi_cli.py review-core` was run, and its findings are answered below.

## Checks

- [ ] `cargo test -p venturi --test core_purity -- --test-threads=4`
- [ ] No ROM, `.m64`, key or `.claude/` file is committed.

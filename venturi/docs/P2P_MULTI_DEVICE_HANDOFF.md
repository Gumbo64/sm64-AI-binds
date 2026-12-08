# Handoff: Multi-Device 1-Click `venturi-p2p` (Iroh Distributed Search)

> **Goal**: Make `venturi-p2p` effortless to run on as many devices as possible (Linux/macOS/Windows PCs, Raspberry Pi / ARM cloud / Android Termux, Docker / spot VMs, Google Colab / Kaggle) with **1 command**, **zero Rust install**, **stable bootstrap tickets**, **auto-detected ROMs**, and **friendly CPU/RAM guardrails**.

---

## 1. Current State & Repository Layout

- **Workspace root**: `/workspaces/sm64-combined`
- **Rust workspace**: `/workspaces/sm64-combined/sm64-AI-binds/venturi` (git branch `obrrt-v2`)
- **P2P crate**: `sm64-AI-binds/venturi/p2p/` (package name: `venturi-p2p`)
  - Binary entry: `p2p/src/bin/venturi-p2p.rs`
  - Protocol & bridge: `p2p/src/{bridge.rs, node.rs, score.rs, wire.rs}`
  - Docs & tests: `p2p/README.md`, `p2p/tests/`
- **Search crate**: `sm64-AI-binds/venturi/venturi/`
  - Note: `atlas_search` uses the **unified adaptive search loop** (no separate explore/speedup modes); `venturi-p2p` forwards search flags to `venturi::run::atlas_args`.
- **Related skills & docs**:
  - `.agents/skills/venturi-framework-intuition/SKILL.md`
  - `.agents/skills/venturi-atlas-design/SKILL.md`
  - `docs/FRAMEWORK_OVERVIEW.md`
  - `tools/venturi_cli.py`

### What Already Works in `venturi-p2p`
- Iroh QUIC + n0 relays + NAT hole-punching (`--join <ticket>`, `--local` for LAN/loopback).
- Signed `iroh-gossip` announces + `iroh-blobs` (BLAKE3-verified, lz4-compressed `.m64` frames).
- Prefix-tree ingest (`Archive::keep_kids` + `bridge::ingest_pads`) — peers only emulate frames after the shared prefix.
- Byzantine-safe local replay verification + Thompson-sampling peer scoring (`p2p/src/score.rs`) + relaying (`p2p/tests/relay.rs`), so public/untrusted/spot devices can join and disconnect freely without poisoning the swarm.

---

## 2. Deliverables to Implement (Priority Order)

### Task 1 — Stable Bootstrap Tickets (`--secret-key` & `--join-url`)
- **Problem**: Restarting the seed peer rotates its ephemeral Iroh `EndpointId`, breaking every worker's `--join <ticket>`.
- **Implement in `p2p/src/bin/venturi-p2p.rs` and `p2p/src/node.rs`**:
  1. `--secret-key <path>`: Load a 32-byte Iroh `SecretKey` from `<path>` (creating it with `0600` permissions if missing) so a seed peer keeps a **permanent `EndpointId` / ticket** across restarts.
  2. `--ticket-out <path>`: Write the peer's live ticket string to `<path>` on startup (makes automation/gist-publishing trivial).
  3. `--join-url <https://...>`: Fetch a plain-text ticket (and optional `--atlas-url` / `--topic` metadata JSON or single-line ticket) over HTTP(S) at startup, with clear error message if unreachable.
  4. Optional `--seed-only` (or `--threads 1` low-CPU seed mode) for running a tiny always-on bootstrap/relay peer on a free VPS / Oracle / Fly.io box.
- **Test**: Restart a `--secret-key` peer twice in a unit/integration test and assert identical `EndpointId` + ticket acceptance.

### Task 2 — Zero-Pain ROM Discovery & Auto-Byteswap
- **Problem**: Regular users drop `.v64` / `.n64` byte-swapped ROMs or forget `--rom`, and we cannot distribute copyrighted ROMs.
- **Implement in `venturi` / `p2p` ROM loader**:
  1. If `--rom` and `OSS_ROM` are omitted, scan `.`, `..`, and `$HOME` for `*.z64`, `*.v64`, `*.n64` matching SM64 JP (`CRC1=0x4eaa3d0e` / known SHA1) or US (`CRC1=0x635a2bff`) depending on the atlas version (`jp` vs `us`).
  2. Auto-detect `.v64` (16-bit byte-swapped, magic `0x37804012`) and `.n64` (32-bit little-endian, magic `0x40123780`) and **byteswap to `.z64` (`0x80371240`) in memory** transparently, printing a clear message.
  3. If no valid ROM is found, exit with a friendly 3-line `FIX:` message stating the expected ROM version (`JP` or `US`) and how to pass `--rom` or `OSS_ROM`.

### Task 3 — Device-Friendly Resource Guardrails (So People Leave It Running)
- **Implement in `p2p/src/bin/venturi-p2p.rs` (and/or `engine/src/run.rs`)**:
  1. **Smart default threads**: If `--threads` / `RAYON_NUM_THREADS` is unset, default to `max(1, available_parallelism - 1)` on machines with `>= 4` cores (keep 1 core free so laptops/desktops never lag), and support `--threads auto|all|<N>`.
  2. **Low OS priority by default**: Add `--priority low|normal` (default `low`: `nice +10` on Unix / `BELOW_NORMAL_PRIORITY_CLASS` on Windows via small `#[cfg]` helper).
  3. **Auto RAM budget**: If `--save-budget-mb` / `OSS_SAVE_BUDGET_MB` is unset, read system available RAM (`/proc/meminfo` on Linux, `sysctl` on macOS, `GlobalMemoryStatusEx` on Windows — or `sysinfo` crate if already in `Cargo.lock`) and default to `clamp(ram_mb / 5, 128, 2048)` MB so 2 GB Raspberry Pis / Termux phones never OOM while 32 GB desktops fly.

### Task 4 — One-Click Distribution Packaging (Scripts, Docker, Colab, CI)
> **Dropped (2026-12-04):** `join.bat` (Windows runs `venturi-p2p.exe` directly) and `colab_worker.ipynb` (Colab's rules ban distributed computing workers on the free tier and peer-to-peer file-sharing on every tier). Do not recreate them.

Create a clean `p2p/deploy/` directory containing:
1. **`p2p/deploy/join.sh`** (Linux / macOS / WSL / Android Termux):
   - Auto-detects `uname -s` / `uname -m` (`linux-x86_64`, `linux-aarch64`, `macos-arm64`), downloads the latest prebuilt `venturi-p2p` binary (configurable `VENTURI_RELEASE_URL`) or falls back to local `target/release/venturi-p2p`, validates ROM presence, and runs `venturi-p2p --join ...` (or `--join-url ...`).
2. **`p2p/deploy/join.bat`** (Windows):
   - Supports dragging a `.z64`/`.v64` ROM onto `join.bat` or auto-finding it in the same folder, then launches `venturi-p2p.exe --join ...`.
3. **`p2p/deploy/Dockerfile`** (multi-arch `linux/amd64`, `linux/arm64`):
   - Minimal runtime image (`debian:bookworm-slim` or `distroless`), entrypoint `venturi-p2p`, usage:
     `docker run --rm -v ./baserom.jp.z64:/rom.z64:ro venturi-p2p --rom /rom.z64 --join <ticket> --atlas <atlas>`
4. **`p2p/deploy/colab_worker.ipynb`** (Google Colab / Kaggle 1-cell worker):
   - Mounts Drive (or accepts uploaded ROM), downloads `venturi-p2p` binary, prints `!nproc`, and joins the swarm automatically.
5. **`.github/workflows/release-p2p.yml`** (or `p2p/deploy/release-p2p.yml` template if outside git root):
   - Cross-compiles & uploads standalone `venturi-p2p` archives for `x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu`, `aarch64-apple-darwin`, `x86_64-pc-windows-msvc`, plus bundles `engine/atlases/*.json` alongside the binary.
6. **Optional Atlas Embedding / Sharing**:
   - Consider allowing `--atlas-url <url>` or embedding the key default atlases (`star16_moatwarp_jp.json`, `star120_jp.json`) via `--builtin-atlas <name>` so a worker needs literally **only the binary + ROM + ticket**.

---

## 3. Hard Constraints & Hygiene Rules

- **Never commit copyrighted ROMs (`*.z64`, `*.v64`, `*.n64`) or private `--secret-key` files.**
- **Never push to git remotes** unless explicitly asked by the user.
- **Respect dirty working tree**: Only edit files scoped to `p2p/`, ROM-loading helpers in `venturi/`, and `p2p/deploy/`. Do not touch `runs/` or active search processes.
- **Do not disturb running services** (`:8095`, `:8091`, `:5173`, `:5180`, `:18099`).
- **Keep `--local` and existing `p2p/tests/*` 100% passing.**

---

## 4. Verification Checklist (Must Pass Before Done)

1. `cargo test -j 4 -p venturi -p venturi-p2p` — **100% green**, zero warnings in `p2p`.
2. `cargo build --release -j 4 -p venturi-p2p` — builds cleanly.
3. **Persistent key test**: Start peer A with `--secret-key /tmp/test_seed.key --ticket-out /tmp/test_ticket.txt --local`, stop, restart, verify identical EndpointId.
4. **2-peer live loopback test**: Peer A (`--local --ticket-out ...`) + Peer B (`--local --join $(cat /tmp/test_ticket.txt)`) connect and exchange replays/cells cleanly.
5. **Byteswap & ROM auto-detect test**: Unit test `.v64` and `.n64` byteswapping to `.z64` + missing-ROM actionable error exit.
6. **Deploy script lint**: `bash -n p2p/deploy/join.sh`, valid JSON for `p2p/deploy/colab_worker.ipynb`, valid `Dockerfile` syntax.
7. Update `p2p/README.md` with a 30-second **"Run on Any Device"** quickstart section.

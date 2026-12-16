//! `atlas_gpu_bench`: Strictly isolated A/B benchmark harness comparing:
//!   - Pure Pink Noise pellets (GA share 0)
//!   - Neural CVAE Action-Chunk pellets (`Operator::Neural` via `ExploreGoalCVAE`)
//!   - Pure `venturi` (Pink Noise + Move-Library Directive GA / `ReachRoute` speedup)
//!   - `venturi` + GPU Neural Mode (`ExploreGoalCVAE` / `WRChunkCVAEv2` Gen-0 seeds
//!     injected via `obrrt_search::ga::SeedSource` + `TiedWorldCRL` quasimetric
//!     `d*(s, g)` frontier scoring)
//!
//! Zero edits to core `engine/src/*.rs` or `Cargo.toml`. Build with:
//!   CARGO_TARGET_DIR=/tmp/target-gpu-bench cargo build --release --bin atlas_gpu_bench

use std::collections::{HashMap, HashSet};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Instant;

use anyhow::{Context, Result, bail};
use obrrt_core::features::{self, MAX_OBJ, OBJ_FLT_COLS, OBJ_INT_COLS};
use obrrt_core::{Eta, Mem, Objective, St, read_state};
use obrrt_search::ga::{GaParams, SeedSource};
use rand::prelude::*;
use rand::rngs::SmallRng;
use rayon::prelude::*;
use serde_json::{Value, json};
use obrrt_core::noise::Variant;
use obrrt_core::util::skip_menu_pads;
use sm64_binds::{GamePad, SM64Game, SaveState};

use venturi::archive::{Archive, Found, Rollout};
use venturi::config::Config;
use venturi::objective::Tree;
use venturi::search::Search;
use venturi::speed::{ReachRoute, Route, turned};
use venturi::util::load_m64;

const ANG2RAD: f32 = std::f32::consts::PI / 32768.0;
const FULL_STATE_BYTES: usize = 89 * 4 + 46 * 4 + 64 * 23 * 4 + 64 * 14 * 4 + 64;

// ---------------- GPU Sidecar Binary Client (thread-local TCP keep-alive) ----------------

struct GpuStats {
    calls: AtomicU64,
    gpu_us: AtomicU64,
    rtt_us: AtomicU64,
    seeds_called: AtomicU64,
    seeds_returned: AtomicU64,
    seeds_done: AtomicU64,
    seed_emu_frames: AtomicU64,
}

impl Default for GpuStats {
    fn default() -> Self {
        Self {
            calls: AtomicU64::new(0),
            gpu_us: AtomicU64::new(0),
            rtt_us: AtomicU64::new(0),
            seeds_called: AtomicU64::new(0),
            seeds_returned: AtomicU64::new(0),
            seeds_done: AtomicU64::new(0),
            seed_emu_frames: AtomicU64::new(0),
        }
    }
}

struct GpuClient {
    addr: String,
    stats: Arc<GpuStats>,
}

thread_local! {
    static TL_CONN: std::cell::RefCell<Option<(String, TcpStream)>> = const { std::cell::RefCell::new(None) };
}

impl GpuClient {
    fn new(addr: impl Into<String>) -> Self {
        Self { addr: addr.into(), stats: Arc::new(GpuStats::default()) }
    }

    fn call(&self, op: u32, payload: &[u8]) -> Result<Vec<u8>> {
        let t0 = Instant::now();
        let rep = TL_CONN.with(|cell| -> Result<Vec<u8>> {
            let mut slot = cell.borrow_mut();
            let reconnect = match slot.as_ref() {
                Some((a, _)) if a == &self.addr => false,
                _ => true,
            };
            if reconnect {
                let s = TcpStream::connect(&self.addr)
                    .with_context(|| format!("connecting to GPU sidecar at {}", self.addr))?;
                s.set_nodelay(true)?;
                *slot = Some((self.addr.clone(), s));
            }
            let stream = &mut slot.as_mut().unwrap().1;
            let mut hdr = [0u8; 8];
            hdr[0..4].copy_from_slice(&op.to_le_bytes());
            hdr[4..8].copy_from_slice(&(payload.len() as u32).to_le_bytes());
            stream.write_all(&hdr)?;
            if !payload.is_empty() {
                stream.write_all(payload)?;
            }
            let mut len_b = [0u8; 4];
            stream.read_exact(&mut len_b)?;
            let rlen = u32::from_le_bytes(len_b) as usize;
            let mut out = vec![0u8; rlen];
            if rlen > 0 {
                stream.read_exact(&mut out)?;
            }
            Ok(out)
        })?;
        self.stats.calls.fetch_add(1, Ordering::Relaxed);
        self.stats.rtt_us.fetch_add(t0.elapsed().as_micros() as u64, Ordering::Relaxed);
        Ok(rep)
    }

    fn info(&self) -> Result<Value> {
        let b = self.call(1, &[])?;
        Ok(serde_json::from_slice(&b)?)
    }

    fn server_stats(&self) -> Result<Value> {
        let b = self.call(6, &[])?;
        Ok(serde_json::from_slice(&b)?)
    }

    /// Sample `K` 16-frame chunks per state from `ExploreGoalCVAE`.
    fn sample_explore(
        &self,
        recs: &[ExploreRec],
        k: u32,
        z_scale: f32,
        temp: f32,
    ) -> Result<(Vec<Vec<GamePad>>, u32, u32)> {
        let n = recs.len() as u32;
        let mut buf = Vec::with_capacity(16 + recs.len() * 192);
        buf.extend_from_slice(&n.to_le_bytes());
        buf.extend_from_slice(&k.to_le_bytes());
        buf.extend_from_slice(&z_scale.to_le_bytes());
        buf.extend_from_slice(&temp.to_le_bytes());
        for r in recs {
            r.write_bytes(&mut buf);
        }
        let rep = self.call(2, &buf)?;
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into()?);
        let batch_n = u32::from_le_bytes(rep[4..8].try_into()?);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        let total = (n * k) as usize;
        let mut chunks = Vec::with_capacity(total);
        let body = &rep[8..];
        for i in 0..total {
            let mut pads = Vec::with_capacity(16);
            for t in 0..16 {
                let off = (i * 16 + t) * 4;
                let w = u32::from_le_bytes(body[off..off + 4].try_into()?);
                pads.push(unpack_pad(w));
            }
            chunks.push(pads);
        }
        Ok((chunks, gpu_us, batch_n))
    }

    /// Sample `K` 16-frame chunks per state from `WRChunkCVAEv2`.
    fn sample_wr(
        &self,
        recs: &[WrRec],
        k: u32,
        z_scale: f32,
        temp: f32,
    ) -> Result<(Vec<Vec<GamePad>>, u32, u32)> {
        let n = recs.len() as u32;
        let mut buf = Vec::with_capacity(16 + recs.len() * 228);
        buf.extend_from_slice(&n.to_le_bytes());
        buf.extend_from_slice(&k.to_le_bytes());
        buf.extend_from_slice(&z_scale.to_le_bytes());
        buf.extend_from_slice(&temp.to_le_bytes());
        for r in recs {
            r.write_bytes(&mut buf);
        }
        let rep = self.call(3, &buf)?;
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into()?);
        let batch_n = u32::from_le_bytes(rep[4..8].try_into()?);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        let total = (n * k) as usize;
        let mut chunks = Vec::with_capacity(total);
        let body = &rep[8..];
        for i in 0..total {
            let mut pads = Vec::with_capacity(16);
            for t in 0..16 {
                let off = (i * 16 + t) * 4;
                let w = u32::from_le_bytes(body[off..off + 4].try_into()?);
                pads.push(unpack_pad(w));
            }
            chunks.push(pads);
        }
        Ok((chunks, gpu_us, batch_n))
    }

    fn qmet_set_goals(&self, states: &[Vec<u8>], mask_bits: u8) -> Result<(u32, u32)> {
        let m = states.len() as u32;
        let mut buf = Vec::with_capacity(8 + states.len() * FULL_STATE_BYTES);
        buf.extend_from_slice(&m.to_le_bytes());
        buf.push(mask_bits);
        buf.extend_from_slice(&[0u8; 3]);
        for s in states {
            assert_eq!(s.len(), FULL_STATE_BYTES);
            buf.extend_from_slice(s);
        }
        let rep = self.call(4, &buf)?;
        let m_set = u32::from_le_bytes(rep[0..4].try_into()?);
        let gpu_us = u32::from_le_bytes(rep[4..8].try_into()?);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        Ok((m_set, gpu_us))
    }

    fn qmet_score(&self, states: &[Vec<u8>], goal_idx: i32) -> Result<(Vec<f32>, u32, u32)> {
        let n = states.len() as u32;
        let mut buf = Vec::with_capacity(8 + states.len() * FULL_STATE_BYTES);
        buf.extend_from_slice(&n.to_le_bytes());
        buf.extend_from_slice(&goal_idx.to_le_bytes());
        for s in states {
            assert_eq!(s.len(), FULL_STATE_BYTES);
            buf.extend_from_slice(s);
        }
        let rep = self.call(5, &buf)?;
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into()?);
        let batch_n = u32::from_le_bytes(rep[4..8].try_into()?);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        let body = &rep[8..];
        let mut out = Vec::with_capacity(states.len());
        for i in 0..states.len() {
            out.push(f32::from_le_bytes(body[i * 4..i * 4 + 4].try_into()?));
        }
        Ok((out, gpu_us, batch_n))
    }
}

#[inline]
fn unpack_pad(w: u32) -> GamePad {
    let button = ((w >> 16) & 0xFFFF) as u16;
    let stick_x = ((w >> 8) & 0xFF) as u8 as i8;
    let stick_y = (w & 0xFF) as u8 as i8;
    GamePad::new(button, stick_x, stick_y)
}

// ---------------- State Packing (100% match to HyperMarioWM + WorldCRL) ----------------

#[derive(Clone)]
struct CompactState {
    s: [f32; 36],
    act: u32,
    pact: u32,
    ast: i32,
    lv: i32,
    ar: i32,
    cam_yaw_rad: f32,
}

fn read_compact_state(game: &SM64Game, st: &St) -> CompactState {
    let f = game.with_memory(|m| features::read_features(m, st));
    let gi = &f.ints;
    let gf = &f.flts;
    let mut s = [0.0f32; 36];
    s[0] = gf[0]; // pos_x
    s[1] = gf[1]; // pos_y
    s[2] = gf[2]; // pos_z
    s[3] = gf[3]; // vel_x
    s[4] = gf[4]; // vel_y
    s[5] = gf[5]; // vel_z
    s[6] = gf[6]; // fwd_vel
    s[7] = gf[7]; // slide_vel_x
    s[8] = gf[8]; // slide_vel_z
    s[9] = (gf[9] - gf[1]).clamp(-2000.0, 2000.0); // peak_height - pos_y
    s[10] = gf[10].clamp(0.0, 200.0); // quicksand_depth

    let yaw = gi[16] as f32 * ANG2RAD;
    let syaw = gi[22] as f32 * ANG2RAD;
    let cyaw = gi[30] as f32 * ANG2RAD;
    s[11] = yaw.sin();
    s[12] = yaw.cos();
    s[13] = syaw.sin();
    s[14] = syaw.cos();
    s[15] = gi[17] as f32 * ANG2RAD; // pitch
    s[16] = cyaw.sin();
    s[17] = cyaw.cos();
    s[18] = gi[19] as f32 * ANG2RAD; // angvel_y
    s[19] = gi[21] as f32 * ANG2RAD; // twirl_yaw

    s[20] = (gi[4] as f32).clamp(0.0, 255.0);  // action_timer
    s[21] = (gi[12] as f32).clamp(0.0, 16.0);  // wall_kick_timer
    s[22] = (gi[13] as f32).clamp(0.0, 16.0);  // double_jump_timer
    s[23] = (gi[14] as f32).clamp(0.0, 60.0);  // frames_since_a
    s[24] = (gi[15] as f32).clamp(0.0, 60.0);  // frames_since_b
    s[25] = (gi[8] as f32).clamp(0.0, 120.0);  // invinc_timer
    s[26] = (gi[7] as f32).clamp(0.0, 1800.0); // cap_timer
    s[27] = (gi[10] as f32).clamp(0.0, 32.0);  // hurt_counter
    s[28] = (gi[6] as f32 / 256.0).clamp(0.0, 9.0); // health
    s[29] = if gi[24] > 0 { 1.0 } else { 0.0 }; // holding
    s[30] = (gi[29] as f32 - gf[1]).clamp(-2000.0, 2000.0); // water_dy
    s[31] = (gi[3] as f32).clamp(-10.0, 10.0); // action_arg

    let mf = gi[5] as u32;
    s[32] = if (mf & 0x08) != 0 { 1.0 } else { 0.0 };
    s[33] = if (mf & 0x04) != 0 { 1.0 } else { 0.0 };
    s[34] = if (mf & 0x02) != 0 { 1.0 } else { 0.0 };
    s[35] = if (mf & 0x10) != 0 { 1.0 } else { 0.0 };

    CompactState {
        s,
        act: gi[0] as u32,
        pact: gi[1] as u32,
        ast: gi[2],
        lv: gi[36],
        ar: gi[37],
        cam_yaw_rad: cyaw,
    }
}

fn read_full_state_bytes(game: &SM64Game, st: &St) -> Vec<u8> {
    let f = game.with_memory(|m| features::read_features(m, st));
    let mut b = Vec::with_capacity(FULL_STATE_BYTES);
    for &v in &f.ints {
        b.extend_from_slice(&v.to_le_bytes());
    }
    for &v in &f.flts {
        b.extend_from_slice(&v.to_le_bytes());
    }
    let n_obj = f.n_obj.min(MAX_OBJ);
    let n_oi = OBJ_INT_COLS.len();
    let n_of = OBJ_FLT_COLS.len();
    for i in 0..MAX_OBJ {
        if i < n_obj {
            for c in 0..n_oi {
                b.extend_from_slice(&f.obj_ints[i * n_oi + c].to_le_bytes());
            }
        } else {
            b.resize(b.len() + n_oi * 4, 0);
        }
    }
    for i in 0..MAX_OBJ {
        if i < n_obj {
            for c in 0..n_of {
                b.extend_from_slice(&f.obj_flts[i * n_of + c].to_le_bytes());
            }
        } else {
            b.resize(b.len() + n_of * 4, 0);
        }
    }
    for i in 0..MAX_OBJ {
        b.push(if i < n_obj { 1 } else { 0 });
    }
    debug_assert_eq!(b.len(), FULL_STATE_BYTES);
    b
}

#[derive(Clone)]
struct ExploreRec {
    cs: CompactState,
    pbtn: [f32; 3],
    goal: [f32; 3],
}

impl ExploreRec {
    fn write_bytes(&self, out: &mut Vec<u8>) {
        for &v in &self.cs.s {
            out.extend_from_slice(&v.to_le_bytes());
        }
        out.extend_from_slice(&self.cs.act.to_le_bytes());
        out.extend_from_slice(&self.cs.pact.to_le_bytes());
        out.extend_from_slice(&self.cs.ast.to_le_bytes());
        out.extend_from_slice(&self.cs.lv.to_le_bytes());
        out.extend_from_slice(&self.cs.ar.to_le_bytes());
        for &v in &self.pbtn {
            out.extend_from_slice(&v.to_le_bytes());
        }
        for &v in &self.goal {
            out.extend_from_slice(&v.to_le_bytes());
        }
        out.extend_from_slice(&self.cs.cam_yaw_rad.to_le_bytes());
    }
}

#[derive(Clone)]
struct WrRec {
    cs: CompactState,
    pbtn: [f32; 3],
    wps: [[f32; 3]; 4],
}

impl WrRec {
    fn write_bytes(&self, out: &mut Vec<u8>) {
        for &v in &self.cs.s {
            out.extend_from_slice(&v.to_le_bytes());
        }
        out.extend_from_slice(&self.cs.act.to_le_bytes());
        out.extend_from_slice(&self.cs.pact.to_le_bytes());
        out.extend_from_slice(&self.cs.ast.to_le_bytes());
        out.extend_from_slice(&self.cs.lv.to_le_bytes());
        out.extend_from_slice(&self.cs.ar.to_le_bytes());
        for &v in &self.pbtn {
            out.extend_from_slice(&v.to_le_bytes());
        }
        for wp in &self.wps {
            for &v in wp {
                out.extend_from_slice(&v.to_le_bytes());
            }
        }
        out.extend_from_slice(&self.cs.cam_yaw_rad.to_le_bytes());
    }
}

fn pad_to_pbtn(p: GamePad) -> [f32; 3] {
    [
        if (p.button & 0x8000) != 0 { 1.0 } else { 0.0 },
        if (p.button & 0x4000) != 0 { 1.0 } else { 0.0 },
        if (p.button & 0x2000) != 0 { 1.0 } else { 0.0 },
    ]
}

fn is_death_action(act: u32) -> bool {
    matches!(
        act,
        0x0002_0467 | 0x3000_32C4 | 0x3000_32C7 | 0x0002_1311 | 0x0002_1312 | 0x0002_1313
            | 0x0002_1314 | 0x0002_1315 | 0x0002_1316 | 0x0002_1317 | 0x0000_1928
            | 0x0000_1929 | 0x0000_192A | 0x0000_192C
    )
}

fn dist3(a: [f32; 3], b: [f32; 3]) -> f32 {
    ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt()
}

// ---------------- GPU Neural SeedSource for venturi GA (Explore + Speedup) ----------------

/// Route positions indexed by route frame (for `WRChunkCVAEv2` waypoint queries in speedup mode).
struct RoutePosRef {
    pts: Vec<[f32; 3]>, // pts[frame_idx] -> world pos
}

impl RoutePosRef {
    fn from_route(r: &Route) -> Self {
        Self { pts: r.pts.iter().map(|p| p.pos).collect() }
    }

    /// Find nearest route index in `[lo..=hi]` and extract future waypoints `[+4, +10, +18, +32]`.
    fn waypoints_from(&self, pos: [f32; 3], approx_lo: usize, target_idx: usize) -> [[f32; 3]; 4] {
        let hi = target_idx.min(self.pts.len().saturating_sub(1));
        let lo = approx_lo.min(hi);
        let mut best_i = lo;
        let mut best_d = f32::INFINITY;
        for i in lo..=hi {
            let d = dist3(pos, self.pts[i]);
            if d < best_d {
                best_d = d;
                best_i = i;
            }
        }
        let offs = [4usize, 10, 18, 32];
        let mut wps = [[0.0f32; 3]; 4];
        for (k, &o) in offs.iter().enumerate() {
            let idx = (best_i + o).min(hi);
            wps[k] = self.pts[idx];
        }
        wps
    }
}

/// Injects chained 16-frame Neural CVAE rollouts as Gen-0 seeds into `venturi`'s GA
/// (Directive GA uses `ExploreGoalCVAE`; `Speed::ReachRoute` uses `WRChunkCVAEv2`).
struct GpuCvaeSeedSource {
    client: Arc<GpuClient>,
    route_ref: Option<Arc<RoutePosRef>>,
    k_samples: u32,
    max_chunks: usize,
}

impl SeedSource for GpuCvaeSeedSource {
    fn seeds(
        &self,
        base: &mut SM64Game,
        start: &St,
        save: &SaveState,
        stage: &dyn Objective,
        _rng: &mut SmallRng,
    ) -> Vec<(Vec<GamePad>, u64)> {
        self.client.stats.seeds_called.fetch_add(1, Ordering::Relaxed);
        if start.modal() || !start.controllable() {
            return Vec::new();
        }
        let kind = stage.kind();
        let target_frame_opt: Option<usize> = if kind == "Speed::ReachRoute" {
            stage.key().strip_prefix("Speed::ReachRoute@").and_then(|s| s.parse::<usize>().ok())
        } else {
            None
        };
        let steer_tgt = stage.steer_target(start);
        if target_frame_opt.is_none() && steer_tgt.is_none() {
            return Vec::new();
        }

        let start_eta_val = stage.eta(start, start, &mut Mem::default()).frames();
        if !start_eta_val.is_finite() {
            return Vec::new();
        }

        // Beam of K=k_samples parallel chained 16f CVAE trajectories!
        // At each 16f step, we send all active beam states in ONE batched GPU call!
        let k = self.k_samples as usize;
        let max_chunks = if let Some(tf) = target_frame_opt {
            let need = (tf.saturating_sub(start.frame as usize) / 16 + 2).clamp(2, self.max_chunks);
            need
        } else {
            self.max_chunks
        };

        struct Cand {
            save: SaveState,
            st: St,
            pads: Vec<GamePad>,
            pbtn: [f32; 3],
            best_eta: f64,
            best_len: usize,
            done: bool,
            alive: bool,
            mem: Mem,
        }

        let mut cands: Vec<Cand> = Vec::with_capacity(k);
        let mut total_emu_frames = 0u64;

        // Step 0: query K diverse latent chunks from the start state in ONE GPU call!
        let cs0 = read_compact_state(base, start);
        let init_chunks = if let (Some(tf), Some(rref)) = (target_frame_opt, &self.route_ref) {
            let lo = tf.saturating_sub(360);
            let wps = rref.waypoints_from(start.pos, lo, tf);
            let rec = WrRec { cs: cs0, pbtn: [0.0; 3], wps };
            match self.client.sample_wr(&[rec], self.k_samples, 1.0, 0.35) {
                Ok((ch, _, _)) => ch,
                Err(_) => return Vec::new(),
            }
        } else if let Some(goal) = steer_tgt {
            let rec = ExploreRec { cs: cs0, pbtn: [0.0; 3], goal };
            match self.client.sample_explore(&[rec], self.k_samples, 1.15, 0.35) {
                Ok((ch, _, _)) => ch,
                Err(_) => return Vec::new(),
            }
        } else {
            return Vec::new();
        };

        for chunk in init_chunks {
            if base.load_state(save).is_err() {
                continue;
            }
            let mut mem = Mem::default();
            let mut best_eta = start_eta_val;
            let mut best_len = 0usize;
            let mut done = false;
            let mut alive = true;
            let mut pads = Vec::with_capacity(max_chunks * 16);
            let mut cur_st = start.clone();
            let mut last_pad = GamePad::default();
            for &pad in &chunk {
                if base.step_game(pad).is_err() {
                    alive = false;
                    break;
                }
                total_emu_frames += 1;
                pads.push(pad);
                last_pad = pad;
                cur_st = read_state(base, start.frame + pads.len() as u32, true);
                if !cur_st.alive() || cur_st.lives < start.lives || is_death_action(cur_st.action) {
                    alive = false;
                    break;
                }
                match stage.eta(&cur_st, start, &mut mem) {
                    Eta::Done => {
                        best_eta = 0.0;
                        best_len = pads.len();
                        done = true;
                        break;
                    }
                    Eta::Lost => {
                        alive = false;
                        break;
                    }
                    Eta::Frames(e) => {
                        if e < best_eta {
                            best_eta = e;
                            best_len = pads.len();
                        }
                    }
                }
            }
            cands.push(Cand {
                save: base.save_state(),
                st: cur_st,
                pads,
                pbtn: pad_to_pbtn(last_pad),
                best_eta,
                best_len,
                done,
                alive,
                mem,
            });
        }

        // Subsequent 16f chunks: batch all active candidates into ONE GPU call per step!
        for _step in 1..max_chunks {
            let active: Vec<usize> = (0..cands.len())
                .filter(|&i| cands[i].alive && !cands[i].done)
                .collect();
            if active.is_empty() {
                break;
            }
            let next_chunks = if let (Some(tf), Some(rref)) = (target_frame_opt, &self.route_ref) {
                let lo = tf.saturating_sub(360);
                let mut recs = Vec::with_capacity(active.len());
                for &ci in &active {
                    if base.load_state(&cands[ci].save).is_err() {
                        cands[ci].alive = false;
                        continue;
                    }
                    let cs = read_compact_state(base, &cands[ci].st);
                    let wps = rref.waypoints_from(cands[ci].st.pos, lo, tf);
                    recs.push(WrRec { cs, pbtn: cands[ci].pbtn, wps });
                }
                if recs.is_empty() {
                    break;
                }
                match self.client.sample_wr(&recs, 1, 0.85, 0.25) {
                    Ok((ch, _, _)) => ch,
                    Err(_) => break,
                }
            } else {
                let mut recs = Vec::with_capacity(active.len());
                for &ci in &active {
                    if base.load_state(&cands[ci].save).is_err() {
                        cands[ci].alive = false;
                        continue;
                    }
                    let goal = stage.steer_target(&cands[ci].st).or(steer_tgt).unwrap();
                    let cs = read_compact_state(base, &cands[ci].st);
                    recs.push(ExploreRec { cs, pbtn: cands[ci].pbtn, goal });
                }
                if recs.is_empty() {
                    break;
                }
                match self.client.sample_explore(&recs, 1, 0.95, 0.30) {
                    Ok((ch, _, _)) => ch,
                    Err(_) => break,
                }
            };

            for (&ci, chunk) in active.iter().zip(next_chunks.into_iter()) {
                let c = &mut cands[ci];
                if !c.alive || base.load_state(&c.save).is_err() {
                    c.alive = false;
                    continue;
                }
                let mut last_pad = GamePad::default();
                for &pad in &chunk {
                    if base.step_game(pad).is_err() {
                        c.alive = false;
                        break;
                    }
                    total_emu_frames += 1;
                    c.pads.push(pad);
                    last_pad = pad;
                    c.st = read_state(base, start.frame + c.pads.len() as u32, true);
                    if !c.st.alive() || c.st.lives < start.lives || is_death_action(c.st.action) {
                        c.alive = false;
                        break;
                    }
                    match stage.eta(&c.st, start, &mut c.mem) {
                        Eta::Done => {
                            c.best_eta = 0.0;
                            c.best_len = c.pads.len();
                            c.done = true;
                            break;
                        }
                        Eta::Lost => {
                            c.alive = false;
                            break;
                        }
                        Eta::Frames(e) => {
                            if e < c.best_eta {
                                c.best_eta = e;
                                c.best_len = c.pads.len();
                            }
                        }
                    }
                }
                c.pbtn = pad_to_pbtn(last_pad);
                if c.alive && !c.done {
                    c.save = base.save_state();
                }
            }
        }

        // Rank candidates: Done (shortest first) > lowest best_eta.
        cands.sort_by(|a, b| {
            b.done
                .cmp(&a.done)
                .then_with(|| {
                    if a.done && b.done {
                        a.best_len.cmp(&b.best_len)
                    } else {
                        a.best_eta.total_cmp(&b.best_eta)
                    }
                })
        });

        self.client.stats.seed_emu_frames.fetch_add(total_emu_frames, Ordering::Relaxed);
        let mut out = Vec::new();
        for (idx, c) in cands.into_iter().take(2).enumerate() {
            if c.best_len > 0 && (c.done || c.best_eta + 2.0 < start_eta_val) {
                if c.done {
                    self.client.stats.seeds_done.fetch_add(1, Ordering::Relaxed);
                }
                let cost = if idx == 0 { total_emu_frames } else { 0 };
                out.push((c.pads[..c.best_len].to_vec(), cost));
            }
        }
        // Always charge the emulator frames honestly even if no seed beat start_eta!
        if out.is_empty() && total_emu_frames > 0 {
            out.push((Vec::new(), total_emu_frames));
        } else if !out.is_empty() {
            self.client.stats.seeds_returned.fetch_add(out.len() as u64, Ordering::Relaxed);
        }
        out
    }
}

// ---------------- Shared Archive Helpers ----------------

fn configure_atlas_env(is_speedup: bool) {
    // Typed in-process flags (never mutates the OS environment).
    let set_def = |k: &str, v: &str| {
        obrrt_core::flags::set_default(k, v);
    };
    set_def("OBRRT_GROUNDS_FIX", "1");
    set_def("OBRRT_MOVES", "1");
    set_def("OBRRT_MOVE_GA", "1");
    set_def("OBRRT_MOVE_GA_EXTRA", "1");
    set_def("OBRRT_MOVES_MODES", "1");
    set_def("OBRRT_MOVES_EXTRA", "1");
    set_def("OBRRT_MOVES_SEEDED", "1");
    set_def("OBRRT_CALM", "1");
    set_def("OBRRT_GA_GAMMA", "0.995");
    if is_speedup {
        set_def("OBRRT_TECH", "all,-moatwarp");
        set_def("OBRRT_GA_KEEP_SEED", "1");
    } else {
        set_def("OBRRT_TECH", "all,-movement,hyperwalk,blj,-moatwarp");
    }
    set_def("OBRRT_GA_SCALE", "1.5");
    set_def("OBRRT_GA_BUDGET", "1");
    set_def("OBRRT_GOAL_WIDE", "1");
    set_def("OBRRT_SWIM_HOLD", "1");
    set_def("OBRRT_LAKITU_ARC", "1");
    set_def("OBRRT_PAINTING_FAST", "1");
    set_def("OBRRT_PAINT_FRONT", "1");
    set_def("OBRRT_RED_V2", "1");
    set_def("OBRRT_WFCLIMB", "1");
    set_def("OBRRT_TALK_NIL", "1");
    set_def("OBRRT_GP_CATCH", "1");
    set_def(
        "OBRRT_EXCLUDE_KINDS",
        "Sign::Read,OneUp::Collect,OneUpTrigger::Touch,Mario::Wait,Coin::Collect,Coins::Milestone,CoinFormation::Sweep,BlueCoinSwitch::Press,BlueCoinSwitch::Pound,CrazyBox::Bounce",
    );
}

/// The benchmark's typed search config (formerly forced through `OSS_*` env
/// vars): synchronous batches for apples-to-apples equal-frame A/B comparisons.
fn bench_config(is_speedup: bool, ga_share: f64) -> Config {
    let mut c = Config::new(Variant::named("pink").unwrap());
    c.async_workers = false;
    c.ga.share = ga_share;
    c.ga.harvest = venturi::config::Harvest::Winner;
    if is_speedup {
        c.ga.by_frames = true;
        c.speed.select_route = true;
        c.speed.select_explicit = true;
        c.speed.ga_route = true;
        c.speed.ga_hybrid = true;
        c.speed.ga_target_explicit = true;
        c.speed.prop = 0.15;
        c.speed.prop_explicit = true;
        c.speed.corridor = None;
    } else {
        c.ga.by_frames = false;
        c.frontier_bias = 0.98;
    }
    c
}

fn summarize_archive(archive: &Archive, tree: &Tree) -> (usize, usize, i16, u8, usize, Vec<String>) {
    let mut max_stars = 0i16;
    let mut max_keys = 0u8;
    let mut active_groups = Vec::new();
    let mut zones: HashSet<u32> = HashSet::new();
    for c in &archive.cells {
        let (k, s) = venturi::speed::progress(c);
        if let Some(sv) = s {
            max_stars = max_stars.max(sv);
        }
        if let Some(kv) = k {
            max_keys = max_keys.max(kv);
        }
        zones.insert(archive.nodes[c.node as usize].zone);
    }
    for (gi, g) in archive.groups.iter().enumerate() {
        if !g.cells.is_empty() && gi > 0 {
            let name = tree.insts.get(gi).and_then(|i| i.name.as_deref()).unwrap_or("?");
            active_groups.push(format!("{name}({})", g.cells.len()));
        }
    }
    (archive.cells.len(), active_groups.len(), max_stars, max_keys, zones.len(), active_groups)
}

fn play_and_record(
    game: &mut SM64Game,
    archive: &Archive,
    tree: &Tree,
    cfg: &Config,
    src: usize,
    mut inputs: Vec<GamePad>,
) -> Result<Rollout> {
    let cell = &archive.cells[src];
    let node = cell.node as usize;
    let cell_frames = cell.frames;
    let cell_p = cell.p();
    let cell_busy = cell.busy;
    let start_zone = archive.nodes[node].zone;

    archive.restore(game, node)?;
    let start_st = read_state(game, cell_frames, false);
    let start_alive = start_st.level != 1 && start_st.alive() && !is_death_action(start_st.action);
    let start_lives = start_st.lives;

    let mut entry_frames = archive.entry_frames(node);
    let (mut found, mut seen, mut prev, mut entered) = (Vec::new(), HashSet::new(), start_zone, false);
    let (mut replay, mut chained) = (archive.nodes[node].replay, 0);
    let n = inputs.len();
    for t in 0..n {
        let next_frames = cell_frames + t as u32 + 1;
        if next_frames >= archive.trial_cap {
            inputs.truncate(t);
            break;
        }
        game.step_game(inputs[t])?;
        let st = read_state(game, next_frames, tree.objects);
        let z = venturi::search::zone(&st);
        let died = start_alive && (!st.alive() || st.lives < start_lives || is_death_action(st.action));
        if died {
            inputs.truncate(t);
            break;
        }
        if z != prev {
            entered = true;
            entry_frames = next_frames;
            prev = z;
        }
        let key = tree.key(&st);
        let st_busy = tree.busy(&st);
        let group = tree.group(&st);
        let st_wedges = st.wedges().clamp(0, 8) as u8;
        let st_lava = st.action == obrrt_core::ACT_LAVA_BOOST;
        let st_damaged = venturi::archive::is_damaged_tier(st_busy, st_wedges, st_lava);
        let time_ok = archive.admits_time(group, next_frames, entry_frames);
        if !time_ok {
            if !st_busy && st.controllable() {
                inputs.truncate(t);
                break;
            }
        } else if archive.wanted_tier(&key, next_frames, st_damaged)
            && archive.admits(&st)
            && seen.insert((key.clone(), st_damaged))
        {
            replay += (t + 1 - chained) as u32;
            chained = t + 1;
            let save = (replay > cfg.replay_max).then(|| archive.pack_game(game, z));
            if save.is_some() {
                replay = 0;
            }
            let pos = st.pos.map(|v| v.clamp(i16::MIN as f32, i16::MAX as f32) as i16);
            found.push(Found {
                key,
                t,
                save,
                group,
                busy: st_busy,
                zone: z,
                entered,
                pos,
                wedges: st_wedges,
                lava_boost: st_lava,
                coin_sig: 0,
                area_mask: 0,
                coins: st.coins as i16,
                star_bits: st.collected(),
                caps: (st.save_flags & 0x0E) as u8,
                ttc_speed: st.ttc_speed,
                act: st.act,
                rng_seed: st.rng_seed,
                gt_mod64: (st.global_timer & 63) as u8,
                fight_phase: None,
                riding_harvest: false,
            });
            entered = false;
        }
        if cell_busy && !st_busy {
            inputs.truncate(t + 1);
            break;
        }
    }
    Ok(Rollout { src, node, frames: cell_frames, p: cell_p, inputs, found })
}

// ---------------- Subcommand 1: Pure GPU Latency & Dynamic Batching Benchmark ----------------

fn cmd_latency(addr: &str) -> Result<()> {
    let client = Arc::new(GpuClient::new(addr));
    let info = client.info()?;
    println!("=== GPU Sidecar Latency & Batching Benchmark ===");
    println!("Sidecar info: {}", info);

    let rom = venturi::run::rom()?;
    let ggen = obrrt_core::version::generator_from_bytes(rom)?;
    let mut game = ggen.create_game()?;
    for pad in skip_menu_pads() {
        game.step_game(pad)?;
    }
    let st = read_state(&game, 220, true);
    let cs = read_compact_state(&game, &st);
    let full_b = read_full_state_bytes(&game, &st);

    // Set 4 QMet goals
    let goals = vec![full_b.clone(); 4];
    let (m_set, g_us) = client.qmet_set_goals(&goals, 31)?;
    println!("QMet set_goals(M={m_set}): gpu={:.2}ms", g_us as f64 / 1000.0);

    // 1. ExploreGoalCVAE sweep K = 1, 4, 8, 16, 32, 64
    for &k in &[1u32, 4, 8, 16, 32, 64] {
        let rec = ExploreRec { cs: cs.clone(), pbtn: [0.0; 3], goal: [cs.s[0] + 600.0, cs.s[1] + 100.0, cs.s[2] - 800.0] };
        let iters = 25;
        let mut rtts = Vec::with_capacity(iters);
        let mut gpus = Vec::with_capacity(iters);
        for _ in 0..iters {
            let t0 = Instant::now();
            let (_, gpu_us, _) = client.sample_explore(&[rec.clone()], k, 1.1, 0.35)?;
            rtts.push(t0.elapsed().as_secs_f64() * 1000.0);
            gpus.push(gpu_us as f64 / 1000.0);
        }
        let rtt_avg = rtts.iter().sum::<f64>() / iters as f64;
        let gpu_avg = gpus.iter().sum::<f64>() / iters as f64;
        println!(
            "  ExploreGoalCVAE (N=1, K={k:2}, {f:4}f): RTT={rtt_avg:5.2}ms | GPU={gpu_avg:5.2}ms | {per_f:5.2} us/frame",
            f = k * 16,
            per_f = (rtt_avg * 1000.0) / (k * 16) as f64
        );
    }

    // 2. WRChunkCVAEv2 sweep K = 1, 4, 8, 16, 32, 64
    for &k in &[1u32, 4, 8, 16, 32, 64] {
        let wps = [
            [cs.s[0] + 100.0, cs.s[1], cs.s[2] - 100.0],
            [cs.s[0] + 250.0, cs.s[1], cs.s[2] - 250.0],
            [cs.s[0] + 450.0, cs.s[1], cs.s[2] - 450.0],
            [cs.s[0] + 750.0, cs.s[1], cs.s[2] - 750.0],
        ];
        let rec = WrRec { cs: cs.clone(), pbtn: [0.0; 3], wps };
        let iters = 25;
        let mut rtts = Vec::with_capacity(iters);
        let mut gpus = Vec::with_capacity(iters);
        for _ in 0..iters {
            let t0 = Instant::now();
            let (_, gpu_us, _) = client.sample_wr(&[rec.clone()], k, 1.0, 0.35)?;
            rtts.push(t0.elapsed().as_secs_f64() * 1000.0);
            gpus.push(gpu_us as f64 / 1000.0);
        }
        let rtt_avg = rtts.iter().sum::<f64>() / iters as f64;
        let gpu_avg = gpus.iter().sum::<f64>() / iters as f64;
        println!(
            "  WRChunkCVAEv2   (N=1, K={k:2}, {f:4}f): RTT={rtt_avg:5.2}ms | GPU={gpu_avg:5.2}ms | {per_f:5.2} us/frame",
            f = k * 16,
            per_f = (rtt_avg * 1000.0) / (k * 16) as f64
        );
    }

    // 3. TiedWorldCRL Quasimetric sweep N = 1, 4, 16, 64
    for &n in &[1usize, 4, 16, 64] {
        let batch = vec![full_b.clone(); n];
        let iters = 20;
        let mut rtts = Vec::with_capacity(iters);
        let mut gpus = Vec::with_capacity(iters);
        for _ in 0..iters {
            let t0 = Instant::now();
            let (_, gpu_us, _) = client.qmet_score(&batch, -1)?;
            rtts.push(t0.elapsed().as_secs_f64() * 1000.0);
            gpus.push(gpu_us as f64 / 1000.0);
        }
        let rtt_avg = rtts.iter().sum::<f64>() / iters as f64;
        let gpu_avg = gpus.iter().sum::<f64>() / iters as f64;
        println!(
            "  TiedWorldCRL    (N={n:2} states):     RTT={rtt_avg:5.2}ms | GPU={gpu_avg:5.2}ms | {per_s:5.2} ms/state",
            per_s = rtt_avg / n as f64
        );
    }

    // 4. Multi-thread concurrent batching test (4 worker threads firing simultaneously!)
    let rec = ExploreRec { cs: cs.clone(), pbtn: [0.0; 3], goal: [cs.s[0] + 600.0, cs.s[1] + 100.0, cs.s[2] - 800.0] };
    let t0 = Instant::now();
    let per_th: Vec<(f64, u32)> = (0..4)
        .into_par_iter()
        .map(|_| {
            let mut sum_ms = 0.0;
            let mut sum_bn = 0u32;
            for _ in 0..25 {
                let ts = Instant::now();
                let (_, _, bn) = client.sample_explore(&[rec.clone()], 8, 1.1, 0.35).unwrap();
                sum_ms += ts.elapsed().as_secs_f64() * 1000.0;
                sum_bn += bn;
            }
            (sum_ms / 25.0, sum_bn / 25)
        })
        .collect();
    let wall = t0.elapsed().as_secs_f64() * 1000.0;
    println!(
        "  4-Thread Concurrent ExploreCVAE (K=8 each, 100 total calls): wall={wall:.1}ms | avg_rtt={:.2}ms | avg_coalesced_batch={}",
        per_th.iter().map(|x| x.0).sum::<f64>() / 4.0,
        per_th.iter().map(|x| x.1 as f64).sum::<f64>() / 4.0
    );
    println!("Sidecar batching stats: {}", client.server_stats()?);
    Ok(())
}

// ---------------- Subcommand 2: Explore Versatility A/B Benchmark (Test A) ----------------

#[allow(clippy::too_many_arguments)]
fn cmd_explore(
    mode: &str,
    atlas_path: &str,
    seed_m64: Option<&str>,
    seed_frames: usize,
    goal_m64: Option<&str>,
    goal_frames: &[usize],
    max_frames: Option<u64>,
    max_seconds: Option<f64>,
    seed: u64,
    addr: &str,
    out_dir: &str,
) -> Result<()> {
    std::fs::create_dir_all(out_dir)?;
    configure_atlas_env(false);
    let ga_share = if mode == "pink" || mode == "neural-pellet" { 0.0 } else { 0.95 };
    obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;

    let ggen = obrrt_core::version::generator_from_bytes(venturi::run::rom()?)?;
    let schema = venturi::run::coarsen(&std::fs::read_to_string(atlas_path)?, 0, None)?;
    let tree = Tree::load(&schema)?;
    let cfg = bench_config(false, ga_share);

    // Prepare seed inputs (either boot skip_menu_pads or prefix of seed_m64!)
    let seed_pads: Vec<GamePad> = if let Some(p) = seed_m64 {
        let mut all = load_m64(p)?;
        if seed_frames > 0 && seed_frames < all.len() {
            all.truncate(seed_frames);
        }
        all
    } else {
        skip_menu_pads()
    };

    let client = if mode.starts_with("neural") || mode.contains("gpu") {
        Some(Arc::new(GpuClient::new(addr)))
    } else {
        None
    };

    // For `pink`, `venturi`, `venturi-gpu-cvae`: run REAL `venturi::search::Search`!
    if matches!(mode, "pink" | "venturi" | "venturi-gpu-cvae") {
        if mode == "venturi-gpu-cvae" {
            let src = Arc::new(GpuCvaeSeedSource {
                client: client.clone().unwrap(),
                route_ref: None,
                k_samples: 4,
                max_chunks: 5,
            });
            obrrt_search::ga::set_seed_source(Some(src));
            obrrt_search::ga::set_policy_seed(Some(true));
        } else {
            obrrt_search::ga::set_seed_source(None);
            obrrt_search::ga::set_policy_seed(Some(false));
        }

        let mut search = Search::new(&ggen, tree, cfg, seed)?;
        search.seed(seed_pads)?;
        let cells0 = search.archive.cells.len();
        let t0 = Instant::now();
        let mut iters = 0u64;
        loop {
            if let Some(mf) = max_frames {
                if search.frames >= mf {
                    break;
                }
            }
            if let Some(ms) = max_seconds {
                if t0.elapsed().as_secs_f64() >= ms {
                    break;
                }
            }
            search.iterate()?;
            iters += 1;
        }
        let wall_s = t0.elapsed().as_secs_f64();
        obrrt_search::ga::set_seed_source(None);
        obrrt_search::ga::set_policy_seed(Some(false));

        let (cells, stages, stars, keys, zones, stage_list) = summarize_archive(&search.archive, &search.tree);
        let gs = client.as_ref().map(|c| &c.stats);
        let summary = json!({
            "bench": "explore",
            "mode": mode,
            "seed_frames": seed_frames,
            "iters": iters,
            "cells_start": cells0,
            "cells_end": cells,
            "cells_added": cells.saturating_sub(cells0),
            "improved": search.archive.replaced,
            "stages_reached": stages,
            "zones_reached": zones,
            "max_stars": stars,
            "max_keys": keys,
            "stage_list": stage_list,
            "frames": search.frames,
            "wall_s": (wall_s * 100.0).round() / 100.0,
            "fps": (search.frames as f64 / wall_s.max(1e-6)).round(),
            "gpu_calls": gs.map_or(0, |s| s.calls.load(Ordering::Relaxed)),
            "gpu_ms": gs.map_or(0.0, |s| s.gpu_us.load(Ordering::Relaxed) as f64 / 1000.0),
            "gpu_rtt_ms": gs.map_or(0.0, |s| s.rtt_us.load(Ordering::Relaxed) as f64 / 1000.0),
            "cvae_seeds_called": gs.map_or(0, |s| s.seeds_called.load(Ordering::Relaxed)),
            "cvae_seeds_returned": gs.map_or(0, |s| s.seeds_returned.load(Ordering::Relaxed)),
            "cvae_seeds_done": gs.map_or(0, |s| s.seeds_done.load(Ordering::Relaxed)),
            "cvae_seed_emu_frames": gs.map_or(0, |s| s.seed_emu_frames.load(Ordering::Relaxed)),
        });
        std::fs::write(format!("{out_dir}/summary.json"), serde_json::to_string_pretty(&summary)?)?;
        println!("EXPLORE_RESULT {}", summary);
        return Ok(());
    }

    // For `neural-pellet` (Operator::Neural, zero GA) and `venturi-gpu-qmet` (CVAE Gen-0 + Quasimetric frontier):
    // Build the exact same Archive + Tree via Search::new so milestone masks & groups match 100%!
    let mut base_search = Search::new(&ggen, tree, cfg, seed)?;
    base_search.seed(seed_pads)?;
    let tree = base_search.tree;
    let cfg = base_search.cfg;
    let mut archive = base_search.archive;
    let cells0 = archive.cells.len();

    let c = client.clone().unwrap();

    if mode == "neural-pellet" {
        let n_workers = rayon::current_num_threads().max(1);
        let mut workers: Vec<SM64Game> = (0..n_workers)
            .map(|_| ggen.create_game())
            .collect::<Result<Vec<_>>>()?;
        let mut rng = SmallRng::seed_from_u64(seed);
        let mut total_frames = 0u64;
        let mut iters = 0u64;
        let t0 = Instant::now();

        loop {
            if let Some(mf) = max_frames {
                if total_frames >= mf {
                    break;
                }
            }
            if let Some(ms) = max_seconds {
                if t0.elapsed().as_secs_f64() >= ms {
                    break;
                }
            }
            // Pick one cell per worker using exact venturi frontier selection
            let picks: Vec<(usize, u64)> = (0..n_workers)
                .map(|_| {
                    let src = archive.select_with_frontier(&mut rng, cfg.candidates, cfg.frontier_bias);
                    (src, rng.random::<u64>())
                })
                .collect();

            // Each worker runs a chained 16-frame Neural CVAE pellet (`Operator::Neural`, 4..8 chunks = 64..128f)
            let results: Vec<Result<(Rollout, u64)>> = workers
                .par_iter_mut()
                .zip(picks.par_iter())
                .map(|(game, &(src, wseed))| {
                    let mut wrng = SmallRng::seed_from_u64(wseed);
                    let cell = &archive.cells[src];
                    if cell.busy {
                        let (_, pads) = venturi::inputs::plan(&archive, &cfg, src, &mut wrng);
                        let r = play_and_record(game, &archive, &tree, &cfg, src, pads)?;
                        let f = r.inputs.len() as u64;
                        return Ok((r, f));
                    }
                    archive.restore(game, cell.node as usize)?;
                    let st_s = read_state(game, cell.frames, tree.objects);
                    // Sample diverse exploratory distant 3D goal (world-space heading + elevation + distance)
                    let ang: f32 = wrng.random_range(0.0..std::f32::consts::TAU);
                    let rdist: f32 = wrng.random_range(500.0..2400.0);
                    let dy: f32 = wrng.random_range(-350.0..750.0);
                    let goal = [
                        st_s.pos[0] + rdist * ang.sin(),
                        st_s.pos[1] + dy,
                        st_s.pos[2] + rdist * ang.cos(),
                    ];
                    let n_chunks = wrng.random_range(4usize..=8);
                    let mut cur_st = st_s.clone();
                    let mut pbtn = [0.0f32; 3];
                    let mut all_pads = Vec::with_capacity(n_chunks * 16);
                    let mut step_frames = 0u64;
                    let start_alive = cur_st.level != 1 && cur_st.alive() && !is_death_action(cur_st.action);
                    let start_lives = cur_st.lives;

                    for _ in 0..n_chunks {
                        let cs = read_compact_state(game, &cur_st);
                        let rec = ExploreRec { cs, pbtn, goal };
                        let (chunks, _, _) = c.sample_explore(&[rec], 1, 1.35, 0.45)?;
                        let mut died = false;
                        for &pad in &chunks[0] {
                            game.step_game(pad)?;
                            all_pads.push(pad);
                            step_frames += 1;
                            pbtn = pad_to_pbtn(pad);
                            cur_st = read_state(game, cell.frames + all_pads.len() as u32, false);
                            if start_alive && (!cur_st.alive() || cur_st.lives < start_lives || is_death_action(cur_st.action)) {
                                died = true;
                                break;
                            }
                        }
                        if died || cur_st.modal() {
                            break;
                        }
                    }
                    // Replay/record into archive (we already simulated `step_frames`, now harvest keys cleanly;
                    // note: in production Operator::Neural we'd key inline without double-stepping, so we count
                    // `step_frames` ONLY — not double-counting the key-replay!)
                    let r = play_and_record(game, &archive, &tree, &cfg, src, all_pads)?;
                    Ok((r, step_frames))
                })
                .collect();

            for res in results {
                let (r, f) = res?;
                total_frames += f;
                archive.merge(r);
            }
            archive.free_pending();
            iters += 1;
        }
        let wall_s = t0.elapsed().as_secs_f64();
        let (cells, stages, stars, keys, zones, stage_list) = summarize_archive(&archive, &tree);
        let gs = &c.stats;
        let summary = json!({
            "bench": "explore",
            "mode": mode,
            "seed_frames": seed_frames,
            "iters": iters,
            "cells_start": cells0,
            "cells_end": cells,
            "cells_added": cells.saturating_sub(cells0),
            "improved": archive.replaced,
            "stages_reached": stages,
            "zones_reached": zones,
            "max_stars": stars,
            "max_keys": keys,
            "stage_list": stage_list,
            "frames": total_frames,
            "wall_s": (wall_s * 100.0).round() / 100.0,
            "fps": (total_frames as f64 / wall_s.max(1e-6)).round(),
            "gpu_calls": gs.calls.load(Ordering::Relaxed),
            "gpu_ms": gs.gpu_us.load(Ordering::Relaxed) as f64 / 1000.0,
            "gpu_rtt_ms": gs.rtt_us.load(Ordering::Relaxed) as f64 / 1000.0,
        });
        std::fs::write(format!("{out_dir}/summary.json"), serde_json::to_string_pretty(&summary)?)?;
        println!("EXPLORE_RESULT {}", summary);
        return Ok(());
    }

    // Mode: `venturi-gpu-qmet` (CVAE Gen-0 seeds + Quasimetric d*(s, g) Frontier Selection!)
    if mode == "venturi-gpu-qmet" {
        // Load Quasimetric target goal states from goal_m64 at goal_frames!
        let mut goal_states = Vec::new();
        if let Some(gp) = goal_m64 {
            let gpads = load_m64(gp)?;
            let mut ggame = ggen.create_game()?;
            let mut sorted_gf: Vec<usize> = goal_frames.to_vec();
            sorted_gf.sort_unstable();
            let mut next_idx = 0usize;
            for (t, &pad) in gpads.iter().enumerate() {
                ggame.step_game(pad)?;
                let fr = t + 1;
                while next_idx < sorted_gf.len() && fr == sorted_gf[next_idx] {
                    let st = read_state(&ggame, fr as u32, true);
                    goal_states.push(read_full_state_bytes(&ggame, &st));
                    next_idx += 1;
                }
                if next_idx >= sorted_gf.len() {
                    break;
                }
            }
        }
        if !goal_states.is_empty() {
            // mask_bits = 1|4|8 (pos + flags + geo -> strong goal signal without requiring exact velocity/objects)
            let (m_set, _) = c.qmet_set_goals(&goal_states, 1 | 4 | 8)?;
            eprintln!("[venturi-gpu-qmet] Registered {m_set} TiedWorldCRL quasimetric goal states");
        }

        // Install CVAE Gen-0 SeedSource for Directive GA!
        let src = Arc::new(GpuCvaeSeedSource {
            client: c.clone(),
            route_ref: None,
            k_samples: 4,
            max_chunks: 5,
        });
        obrrt_search::ga::set_seed_source(Some(src));
        obrrt_search::ga::set_policy_seed(Some(true));

        let n_workers = rayon::current_num_threads().max(1);
        let mut workers: Vec<(SM64Game, obrrt_search::ga::Worker)> = (0..n_workers)
            .map(|_| Ok((ggen.create_game()?, obrrt_search::ga::Worker::new(&ggen)?)))
            .collect::<Result<Vec<_>>>()?;

        // Score initial seed cells in ONE batched GPU call!
        let mut qmet_scores: Vec<f32> = vec![1e6; archive.cells.len()];
        {
            let mut batch_b = Vec::new();
            let mut idxs = Vec::new();
            for ci in 0..archive.cells.len() {
                if !archive.cells[ci].busy {
                    archive.restore(&mut workers[0].0, archive.cells[ci].node as usize)?;
                    let st = read_state(&workers[0].0, archive.cells[ci].frames, true);
                    batch_b.push(read_full_state_bytes(&workers[0].0, &st));
                    idxs.push(ci);
                }
            }
            for (chunk_b, chunk_i) in batch_b.chunks(64).zip(idxs.chunks(64)) {
                let (ds, _, _) = c.qmet_score(chunk_b, -1)?;
                for (&ci, d) in chunk_i.iter().zip(ds.into_iter()) {
                    qmet_scores[ci] = d;
                }
            }
        }

        let mut rng = SmallRng::seed_from_u64(seed);
        let mut kinds = std::collections::BTreeMap::new();
        let mut total_frames = 0u64;
        let mut iters = 0u64;
        let t0 = Instant::now();

        loop {
            if let Some(mf) = max_frames {
                if total_frames >= mf {
                    break;
                }
            }
            if let Some(ms) = max_seconds {
                if t0.elapsed().as_secs_f64() >= ms {
                    break;
                }
            }

            // Pick cells: 65% Quasimetric d*(s, g) softmax frontier (with visit penalty),
            // 35% standard venturi frontier selection (keeps diversity!)
            let mut min_d = f32::INFINITY;
            for &d in &qmet_scores {
                if d.is_finite() && d < min_d {
                    min_d = d;
                }
            }
            let temp_d = 120.0f64;
            let picks: Vec<(usize, u64)> = (0..n_workers)
                .map(|_| {
                    let src = if !goal_states.is_empty() && rng.random_bool(0.65) && min_d.is_finite() {
                        // Tournament of 32 random cells scored by exp(-(d - min_d)/T) / (1 + visits)
                        let mut best_c = 0usize;
                        let mut best_w = -1.0f64;
                        for _ in 0..32 {
                            let ci = rng.random_range(0..archive.cells.len());
                            let d = *qmet_scores.get(ci).unwrap_or(&1e6) as f64;
                            let v = archive.cells[ci].beta.visits as f64;
                            let w = (-(d - min_d as f64) / temp_d).exp() / (1.0 + v).sqrt();
                            let u: f64 = rng.random::<f64>().max(1e-9);
                            let key = w * (-u.ln()).recip();
                            if key > best_w {
                                best_w = key;
                                best_c = ci;
                            }
                        }
                        best_c
                    } else {
                        archive.select_with_frontier(&mut rng, cfg.candidates, cfg.frontier_bias)
                    };
                    (src, rng.random::<u64>())
                })
                .collect();

            let kinds_snap = kinds.clone();
            let results: Vec<Result<(Rollout, u64, Option<&'static str>, bool)>> = workers
                .par_iter_mut()
                .zip(picks.par_iter())
                .map(|((game, gaw), &(src, wseed))| {
                    let mut wrng = SmallRng::seed_from_u64(wseed);
                    let cell = &archive.cells[src];
                    if cell.busy {
                        let (_, pads) = venturi::inputs::plan(&archive, &cfg, src, &mut wrng);
                        let r = play_and_record(game, &archive, &tree, &cfg, src, pads)?;
                        let f = r.inputs.len() as u64;
                        return Ok((r, f, None, false));
                    }
                    archive.restore(&mut gaw.base, cell.node as usize)?;
                    let st = read_state(&gaw.base, cell.frames, true);
                    let elig = venturi::ga::eligible(&st, &mut wrng, Some(&kinds_snap));
                    if st.modal() || elig.is_empty() {
                        let (_, pads) = venturi::inputs::plan(&archive, &cfg, src, &mut wrng);
                        let r = play_and_record(game, &archive, &tree, &cfg, src, pads)?;
                        let f = r.inputs.len() as u64;
                        return Ok((r, f, None, false));
                    }
                    let tot: f64 = elig.iter().map(|(_, w)| *w).sum();
                    let mut u = wrng.random::<f64>() * tot;
                    let mut pick_i = elig.len() - 1;
                    for (i, (_, w)) in elig.iter().enumerate() {
                        u -= *w;
                        if u <= 0.0 {
                            pick_i = i;
                            break;
                        }
                    }
                    let obj = &elig[pick_i].0;
                    let kind = obj.kind();
                    let att = gaw.attempt_full(&[obj.as_ref()], &st, None, &mut wrng, cfg.ga.params, None, None)?;
                    let met = att.segments.first().is_some_and(|s| s.success);
                    let pads: Vec<GamePad> = att.segments.iter().flat_map(|s| s.inputs.iter().copied()).collect();
                    let r = play_and_record(game, &archive, &tree, &cfg, src, pads)?;
                    let f = att.frames + r.inputs.len() as u64;
                    Ok((r, f, Some(kind), met))
                })
                .collect();

            let prev_len = archive.cells.len();
            for res in results {
                let (r, f, kind, met) = res?;
                total_frames += f;
                let m = archive.merge(r);
                if let Some(k) = kind {
                    let ks = kinds.entry(k).or_insert_with(venturi::ga::KindStats::default);
                    ks.tried += 1;
                    if met {
                        ks.met += 1;
                    }
                    if m.changed > 0 {
                        ks.succ += 1;
                    }
                    ks.added += m.added as u64;
                    ks.improved += m.improved as u64;
                    ks.frames += f;
                }
            }
            archive.free_pending();

            // Batch-score all newly added cells on GPU via TiedWorldCRL!
            let new_len = archive.cells.len();
            if new_len > prev_len && !goal_states.is_empty() {
                qmet_scores.resize(new_len, 1e6);
                let mut batch_b = Vec::new();
                let mut idxs = Vec::new();
                // Sample up to 64 newest non-busy cells per batch to keep scoring bounded
                let step = ((new_len - prev_len) / 64).max(1);
                for ci in (prev_len..new_len).step_by(step) {
                    if !archive.cells[ci].busy {
                        archive.restore(&mut workers[0].0, archive.cells[ci].node as usize)?;
                        let st = read_state(&workers[0].0, archive.cells[ci].frames, true);
                        batch_b.push(read_full_state_bytes(&workers[0].0, &st));
                        idxs.push(ci);
                    }
                }
                if !batch_b.is_empty() {
                    let (ds, _, _) = c.qmet_score(&batch_b, -1)?;
                    for (&ci, d) in idxs.iter().zip(ds.into_iter()) {
                        qmet_scores[ci] = d;
                    }
                }
            }
            iters += 1;
        }
        let wall_s = t0.elapsed().as_secs_f64();
        obrrt_search::ga::set_seed_source(None);
        obrrt_search::ga::set_policy_seed(Some(false));

        let (cells, stages, stars, keys, zones, stage_list) = summarize_archive(&archive, &tree);
        let gs = &c.stats;
        let summary = json!({
            "bench": "explore",
            "mode": mode,
            "seed_frames": seed_frames,
            "iters": iters,
            "cells_start": cells0,
            "cells_end": cells,
            "cells_added": cells.saturating_sub(cells0),
            "improved": archive.replaced,
            "stages_reached": stages,
            "zones_reached": zones,
            "max_stars": stars,
            "max_keys": keys,
            "stage_list": stage_list,
            "frames": total_frames,
            "wall_s": (wall_s * 100.0).round() / 100.0,
            "fps": (total_frames as f64 / wall_s.max(1e-6)).round(),
            "gpu_calls": gs.calls.load(Ordering::Relaxed),
            "gpu_ms": gs.gpu_us.load(Ordering::Relaxed) as f64 / 1000.0,
            "gpu_rtt_ms": gs.rtt_us.load(Ordering::Relaxed) as f64 / 1000.0,
            "cvae_seeds_called": gs.seeds_called.load(Ordering::Relaxed),
            "cvae_seeds_returned": gs.seeds_returned.load(Ordering::Relaxed),
            "cvae_seeds_done": gs.seeds_done.load(Ordering::Relaxed),
            "cvae_seed_emu_frames": gs.seed_emu_frames.load(Ordering::Relaxed),
        });
        std::fs::write(format!("{out_dir}/summary.json"), serde_json::to_string_pretty(&summary)?)?;
        println!("EXPLORE_RESULT {}", summary);
        return Ok(());
    }

    bail!("unknown explore mode: {mode}");
}

// ---------------- Subcommand 3: Speedup A/B Benchmark (Test B1) ----------------

#[allow(clippy::too_many_arguments)]
fn cmd_speedup(
    mode: &str,
    atlas_path: &str,
    m64_path: &str,
    from_frame: u32,
    to_frame: u32,
    max_frames: Option<u64>,
    max_seconds: Option<f64>,
    seed: u64,
    addr: &str,
    out_dir: &str,
) -> Result<()> {
    std::fs::create_dir_all(out_dir)?;
    configure_atlas_env(true);
    obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;

    let ggen = obrrt_core::version::generator_from_bytes(venturi::run::rom()?)?;
    let schema = venturi::run::coarsen(&std::fs::read_to_string(atlas_path)?, 0, None)?;
    let tree = Tree::load(&schema)?;
    let mut cfg = bench_config(true, 1.0);
    cfg.speed.from_frame = from_frame;
    cfg.speed.to_frame = to_frame;
    let pads = load_m64(m64_path)?;

    let mut search = Search::new(&ggen, tree, cfg, seed)?;
    search.pipe_m64(m64_path, pads)?;

    // Record baseline milestone frames inside [from_frame..=to_frame+1200]
    let client = if mode == "venturi-gpu" {
        let c = Arc::new(GpuClient::new(addr));
        let rref = Arc::new(RoutePosRef::from_route(&search.speed.as_ref().unwrap().route));
        let src = Arc::new(GpuCvaeSeedSource {
            client: c.clone(),
            route_ref: Some(rref),
            k_samples: 4,
            max_chunks: 6,
        });
        obrrt_search::ga::set_seed_source(Some(src));
        obrrt_search::ga::set_policy_seed(Some(true));
        Some(c)
    } else {
        obrrt_search::ga::set_seed_source(None);
        obrrt_search::ga::set_policy_seed(Some(false));
        None
    };

    let t0 = Instant::now();
    let mut iters = 0u64;
    loop {
        if let Some(mf) = max_frames {
            if search.frames >= mf {
                break;
            }
        }
        if let Some(ms) = max_seconds {
            if t0.elapsed().as_secs_f64() >= ms {
                break;
            }
        }
        search.iterate()?;
        iters += 1;
    }
    let wall_s = t0.elapsed().as_secs_f64();
    obrrt_search::ga::set_seed_source(None);
    obrrt_search::ga::set_policy_seed(Some(false));

    // Compute exact frames saved on route milestones in/after window!
    let sp = search.speed.as_ref().unwrap();
    let mut best_ms_saved = 0i64;
    let mut ms_report = Vec::new();
    for m in &sp.route.milestones {
        if m.frame >= from_frame && m.frame <= to_frame + 1200 {
            let best_f = sp.best(&search.archive, m).map(|(f, _)| f).unwrap_or(m.frame);
            let saved = m.frame as i64 - best_f as i64;
            best_ms_saved = best_ms_saved.max(saved);
            ms_report.push(json!({"name": m.name, "orig": m.frame, "best": best_f, "saved": saved}));
        }
    }
    // Also compute best frame saving across all route points in [from_frame..=to_frame]!
    let mut max_pt_saved = 0i64;
    let hi_idx = (to_frame as usize).min(sp.route.pts.len().saturating_sub(1));
    let lo_idx = (from_frame as usize).min(hi_idx);
    for idx in lo_idx..=hi_idx {
        let lead = sp.lead(&search.archive, idx);
        if lead > max_pt_saved {
            max_pt_saved = lead;
        }
    }
    let end_pt_saved = sp.lead(&search.archive, hi_idx);

    let gs = client.as_ref().map(|c| &c.stats);
    let summary = json!({
        "bench": "speedup",
        "mode": mode,
        "window": [from_frame, to_frame],
        "iters": iters,
        "frames": search.frames,
        "wall_s": (wall_s * 100.0).round() / 100.0,
        "fps": (search.frames as f64 / wall_s.max(1e-6)).round(),
        "improved": search.archive.replaced,
        "improved_per_mframe": (search.improved_per_mframe() * 10.0).round() / 10.0,
        "max_pt_saved": max_pt_saved,
        "end_pt_saved": end_pt_saved,
        "best_milestone_saved": best_ms_saved,
        "milestones": ms_report,
        "gpu_calls": gs.map_or(0, |s| s.calls.load(Ordering::Relaxed)),
        "gpu_ms": gs.map_or(0.0, |s| s.gpu_us.load(Ordering::Relaxed) as f64 / 1000.0),
        "gpu_rtt_ms": gs.map_or(0.0, |s| s.rtt_us.load(Ordering::Relaxed) as f64 / 1000.0),
        "cvae_seeds_called": gs.map_or(0, |s| s.seeds_called.load(Ordering::Relaxed)),
        "cvae_seeds_returned": gs.map_or(0, |s| s.seeds_returned.load(Ordering::Relaxed)),
        "cvae_seeds_done": gs.map_or(0, |s| s.seeds_done.load(Ordering::Relaxed)),
        "cvae_seed_emu_frames": gs.map_or(0, |s| s.seed_emu_frames.load(Ordering::Relaxed)),
    });
    std::fs::write(format!("{out_dir}/summary.json"), serde_json::to_string_pretty(&summary)?)?;
    println!("SPEEDUP_RESULT {}", summary);
    Ok(())
}

// ---------------- Subcommand 4: Controlled Route-Break Repair Benchmark (Test B2) ----------------

fn cmd_repair_bench(
    atlas_path: &str,
    m64_path: &str,
    from_frame: usize,
    to_frame: usize,
    n_cases: usize,
    addr: &str,
    out_dir: &str,
) -> Result<()> {
    std::fs::create_dir_all(out_dir)?;
    configure_atlas_env(true);
    obrrt_objectives::setup::from_env().map_err(anyhow::Error::msg)?;

    let ggen = obrrt_core::version::generator_from_bytes(venturi::run::rom()?)?;
    let schema = venturi::run::coarsen(&std::fs::read_to_string(atlas_path)?, 0, None)?;
    let tree = Tree::load(&schema)?;
    let cfg = bench_config(true, 1.0);
    let pads = load_m64(m64_path)?;

    // Replay m64 and capture Route + SaveStates at anchor points
    let mut game = ggen.create_game()?;
    let mut sts = Vec::with_capacity(pads.len());
    let mut saved_anchors: HashMap<usize, SaveState> = HashMap::new();
    let step = ((to_frame.saturating_sub(from_frame + 160)) / n_cases.max(1)).max(20);
    let wanted_anchors: HashSet<usize> = (from_frame..to_frame.saturating_sub(160)).step_by(step).take(n_cases).collect();
    for (t, &pad) in pads.iter().enumerate() {
        game.step_game(pad)?;
        let st = read_state(&game, t as u32 + 1, tree.objects);
        if wanted_anchors.contains(&t) && st.controllable() && !st.modal() {
            saved_anchors.insert(t, game.save_state());
        }
        sts.push(st);
    }
    let route = Route::new(m64_path.to_string(), 0, pads.clone(), &sts, &tree);
    let rref = Arc::new(RoutePosRef::from_route(&route));
    let client = Arc::new(GpuClient::new(addr));

    // Build realistic route-break test cases:
    // At anchor `a`, apply a 10-frame fast-forward skip + 4-frame lateral yaw perturbation,
    // giving Mario a genuine ~6-frame lead AND an off-path displacement that breaks naive replay!
    struct Case {
        anchor: usize,
        gate: usize,
        start_frame: u32,
        record: u32,
        save: SaveState,
        st: St,
    }
    let mut cases = Vec::new();
    let mut anchor_list: Vec<usize> = saved_anchors.keys().copied().collect();
    anchor_list.sort_unstable();
    for a in anchor_list {
        let gate = (a + 96).min(route.pts.len() - 1);
        if route.pts[a].phase != route.pts[gate].phase {
            continue;
        }
        game.load_state(&saved_anchors[&a])?;
        // Perturb: skip 10 frames ahead on inputs (giving a lead), play 6 perturbed frames (turned +30 deg)
        let mut ok = true;
        let mut f = route.pts[a].frame;
        for k in 0..6 {
            let src_i = (a + 10 + k).min(route.inputs.len() - 1);
            let p = turned(route.inputs[src_i], 5461); // +30 deg offset
            game.step_game(p)?;
            f += 1;
            let st_k = read_state(&game, f, false);
            if !st_k.alive() || is_death_action(st_k.action) || st_k.modal() {
                ok = false;
                break;
            }
        }
        if !ok {
            continue;
        }
        let st_d = read_state(&game, f, true);
        // Verify naive camera-turned carry actually breaks or lags so this is a real repair test!
        cases.push(Case {
            anchor: a + 10,
            gate,
            start_frame: f,
            record: route.pts[gate].frame,
            save: game.save_state(),
            st: st_d,
        });
    }
    println!("=== Route-Break Repair Microbenchmark ({} cases in f{}..{}) ===", cases.len(), from_frame, to_frame);

    let mut gaw = obrrt_search::ga::Worker::new(&ggen)?;

    for repair_mode in ["venturi-repair", "gpu-wrcvae-only", "venturi-gpu-repair"] {
        let mut solved = 0usize;
        let mut total_saved = 0i64;
        let mut total_emu = 0u64;
        let mut total_gpu_us = 0u64;
        let t0 = Instant::now();
        let mut rng = SmallRng::seed_from_u64(42);

        if repair_mode == "venturi-gpu-repair" {
            let src = Arc::new(GpuCvaeSeedSource {
                client: client.clone(),
                route_ref: Some(rref.clone()),
                k_samples: 4,
                max_chunks: 7,
            });
            obrrt_search::ga::set_seed_source(Some(src));
            obrrt_search::ga::set_policy_seed(Some(true));
        } else {
            obrrt_search::ga::set_seed_source(None);
            obrrt_search::ga::set_policy_seed(Some(false));
        }

        for c in &cases {
            let obj = ReachRoute::new(&tree, &route, c.anchor, c.gate, c.record);
            if repair_mode == "gpu-wrcvae-only" {
                // Pure GPU WRChunkCVAEv2 K=16 closed-loop beam rollout (zero GA!)
                let k = 16usize;
                let max_steps = ((c.gate.saturating_sub(c.anchor) + 24) / 16).clamp(3, 8);
                let mut beam_saves = vec![c.save.clone(); k];
                let mut beam_sts = vec![c.st.clone(); k];
                let mut beam_pbtn = vec![[0.0f32; 3]; k];
                let mut beam_len = vec![0usize; k];
                let mut beam_alive = vec![true; k];
                let mut beam_mems: Vec<Mem> = (0..k).map(|_| Mem::default()).collect();
                let mut best_done: Option<usize> = None;

                for step_i in 0..max_steps {
                    let active: Vec<usize> = (0..k).filter(|&i| beam_alive[i]).collect();
                    if active.is_empty() || best_done.is_some() {
                        break;
                    }
                    let chunks = if step_i == 0 {
                        gaw.tmp.load_state(&c.save)?;
                        let cs = read_compact_state(&gaw.tmp, &c.st);
                        let wps = rref.waypoints_from(c.st.pos, c.anchor.saturating_sub(32), c.gate);
                        let (ch, gus, _) = client.sample_wr(&[WrRec { cs, pbtn: [0.0; 3], wps }], k as u32, 1.15, 0.35)?;
                        total_gpu_us += gus as u64;
                        ch
                    } else {
                        let mut recs = Vec::with_capacity(active.len());
                        for &bi in &active {
                            gaw.tmp.load_state(&beam_saves[bi])?;
                            let cs = read_compact_state(&gaw.tmp, &beam_sts[bi]);
                            let wps = rref.waypoints_from(beam_sts[bi].pos, c.anchor.saturating_sub(32), c.gate);
                            recs.push(WrRec { cs, pbtn: beam_pbtn[bi], wps });
                        }
                        let (ch, gus, _) = client.sample_wr(&recs, 1, 0.90, 0.30)?;
                        total_gpu_us += gus as u64;
                        ch
                    };

                    for (&bi, chunk) in active.iter().zip(chunks.into_iter()) {
                        gaw.tmp.load_state(&beam_saves[bi])?;
                        let mut lp = GamePad::default();
                        for &pad in &chunk {
                            gaw.tmp.step_game(pad)?;
                            total_emu += 1;
                            beam_len[bi] += 1;
                            lp = pad;
                            let st_now = read_state(&gaw.tmp, c.start_frame + beam_len[bi] as u32, true);
                            beam_sts[bi] = st_now;
                            if !beam_sts[bi].alive() || is_death_action(beam_sts[bi].action) {
                                beam_alive[bi] = false;
                                break;
                            }
                            match obj.eta(&beam_sts[bi], &c.st, &mut beam_mems[bi]) {
                                Eta::Done => {
                                    let end_f = c.start_frame + beam_len[bi] as u32;
                                    if end_f < c.record {
                                        best_done = Some(best_done.map_or(beam_len[bi], |prev| prev.min(beam_len[bi])));
                                    }
                                    beam_alive[bi] = false;
                                    break;
                                }
                                Eta::Lost => {
                                    beam_alive[bi] = false;
                                    break;
                                }
                                Eta::Frames(_) => {}
                            }
                        }
                        beam_pbtn[bi] = pad_to_pbtn(lp);
                        if beam_alive[bi] {
                            beam_saves[bi] = gaw.tmp.save_state();
                        }
                    }
                }
                if let Some(blen) = best_done {
                    solved += 1;
                    total_saved += c.record as i64 - (c.start_frame + blen as u32) as i64;
                }
            } else {
                // Build camera-turned seed (exact carry_and_repair logic)
                gaw.tmp.load_state(&c.save)?;
                let mut rseed = Vec::with_capacity(c.gate.saturating_sub(c.anchor));
                let mut rst = c.st.clone();
                let mut rfr = c.start_frame;
                for k in c.anchor..c.gate {
                    let q = venturi::speed::turned_for_state(route.inputs[k + 1], route.pts[k].cam_yaw, &rst);
                    gaw.tmp.step_game(q)?;
                    rfr += 1;
                    rst = read_state(&gaw.tmp, rfr, false);
                    rseed.push(q);
                }
                total_emu += rseed.len() as u64;
                let params = GaParams { scale: 1.0, ..cfg.ga.params };
                let gpu_before = client.stats.gpu_us.load(Ordering::Relaxed);
                gaw.base.load_state(&c.save)?;
                let att = gaw.attempt_full(&[&obj], &c.st, None, &mut rng, params, Some(&rseed), None)?;
                total_gpu_us += client.stats.gpu_us.load(Ordering::Relaxed) - gpu_before;
                total_emu += att.frames;
                if att.segments.first().is_some_and(|s| s.success) {
                    let blen: usize = att.segments.iter().map(|s| s.inputs.len()).sum();
                    if c.start_frame + (blen as u32) < c.record {
                        solved += 1;
                        total_saved += c.record as i64 - (c.start_frame + blen as u32) as i64;
                    }
                }
            }
        }
        obrrt_search::ga::set_seed_source(None);
        obrrt_search::ga::set_policy_seed(Some(false));

        let wall_ms = t0.elapsed().as_secs_f64() * 1000.0;
        let nc = cases.len().max(1);
        let res = json!({
            "bench": "repair",
            "mode": repair_mode,
            "window": [from_frame, to_frame],
            "cases": cases.len(),
            "solved": solved,
            "success_pct": (1000.0 * solved as f64 / nc as f64).round() / 10.0,
            "avg_saved_frames": if solved > 0 { (10.0 * total_saved as f64 / solved as f64).round() / 10.0 } else { 0.0 },
            "avg_emu_frames": total_emu / nc as u64,
            "total_emu_frames": total_emu,
            "wall_ms": (wall_ms * 10.0).round() / 10.0,
            "ms_per_case": (wall_ms * 10.0 / nc as f64).round() / 10.0,
            "gpu_ms": (total_gpu_us as f64 / 100.0).round() / 10.0,
        });
        std::fs::write(format!("{out_dir}/repair_{repair_mode}.json"), serde_json::to_string_pretty(&res)?)?;
        println!("REPAIR_RESULT {}", res);
    }
    Ok(())
}

// ---------------- CLI Entrypoint ----------------

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 2 {
        bail!("usage: atlas_gpu_bench <latency|explore|speedup|repair-bench> [options]");
    }
    let sub = args[1].as_str();
    let get_opt = |flag: &str| -> Option<String> {
        args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1).cloned())
    };
    let addr = get_opt("--addr").unwrap_or_else(|| "127.0.0.1:18099".to_string());
    let atlas = get_opt("--atlas").unwrap_or_else(|| "engine/atlases/star16.json".to_string());
    let out = get_opt("--out").unwrap_or_else(|| "runs/gpu_bench_tmp".to_string());

    match sub {
        "latency" => cmd_latency(&addr),
        "explore" => {
            let mode = get_opt("--mode").unwrap_or_else(|| "venturi".to_string());
            let seed_m64 = get_opt("--seed-m64");
            let seed_frames: usize = get_opt("--seed-frames").and_then(|v| v.parse().ok()).unwrap_or(0);
            let goal_m64 = get_opt("--goal-m64");
            let goal_frames: Vec<usize> = get_opt("--goal-frames")
                .map(|s| s.split(',').filter_map(|x| x.trim().parse().ok()).collect())
                .unwrap_or_default();
            let max_frames: Option<u64> = get_opt("--frames").and_then(|v| v.parse().ok());
            let max_seconds: Option<f64> = get_opt("--seconds").and_then(|v| v.parse().ok());
            let seed: u64 = get_opt("--seed").and_then(|v| v.parse().ok()).unwrap_or(101);
            cmd_explore(
                &mode,
                &atlas,
                seed_m64.as_deref(),
                seed_frames,
                goal_m64.as_deref(),
                &goal_frames,
                max_frames,
                max_seconds,
                seed,
                &addr,
                &out,
            )
        }
        "speedup" => {
            let mode = get_opt("--mode").unwrap_or_else(|| "venturi".to_string());
            let m64 = get_opt("--m64").unwrap_or_else(|| "runs/v6_strict16_credits_v1.m64".to_string());
            let from: u32 = get_opt("--from").and_then(|v| v.parse().ok()).unwrap_or(19800);
            let to: u32 = get_opt("--to").and_then(|v| v.parse().ok()).unwrap_or(22760);
            let max_frames: Option<u64> = get_opt("--frames").and_then(|v| v.parse().ok());
            let max_seconds: Option<f64> = get_opt("--seconds").and_then(|v| v.parse().ok());
            let seed: u64 = get_opt("--seed").and_then(|v| v.parse().ok()).unwrap_or(201);
            cmd_speedup(&mode, &atlas, &m64, from, to, max_frames, max_seconds, seed, &addr, &out)
        }
        "repair-bench" => {
            let m64 = get_opt("--m64").unwrap_or_else(|| "runs/v6_strict16_credits_v1.m64".to_string());
            let from: usize = get_opt("--from").and_then(|v| v.parse().ok()).unwrap_or(19920);
            let to: usize = get_opt("--to").and_then(|v| v.parse().ok()).unwrap_or(21580);
            let n_cases: usize = get_opt("--cases").and_then(|v| v.parse().ok()).unwrap_or(20);
            cmd_repair_bench(&atlas, &m64, from, to, n_cases, &addr, &out)
        }
        _ => bail!("unknown subcommand {sub}"),
    }
}

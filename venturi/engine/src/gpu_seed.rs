//! Batched GPU Triton Sidecar client (Ops 8 & 9) + `obrrt_search::ga::SeedSource`.
//!
//! Wire protocol matches `engine/tools/venturi_gpu_sidecar.py` (`#82`):
//! - Request framing:  `<II` `(op: u32, payload_len: u32)` + `payload`
//! - Reply framing:    `<I`  `(reply_len: u32)` + `reply`
//! - **Op 8 (`GPU_RNG_SCREEN`)**: screens up to 65,536 RNG seeds on RTX GPU in `< 1 ms`.
//! - **Op 9 (`GPU_MARIO_SCATTERSHOT`)**: screens 65,536 × H Mario trajectories on GPU in
//!   `~0.08 ms` and returns top `K` ready-to-step `GamePad` action sequences as GA Gen-0
//!   seeds (zero per-pellet TCP calls!).

use std::cell::RefCell;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use anyhow::{Context, Result, bail};
use obrrt_core::{Objective, St};
use obrrt_search::ga::SeedSource;
use rand::Rng;
use rand::rngs::SmallRng;
use sm64_binds::{GamePad, SM64Game, SaveState};

pub const OP_INFO: u32 = 1;
pub const OP_STATS: u32 = 6;
pub const OP_GPU_RNG_SCREEN: u32 = 8;
pub const OP_GPU_MARIO_SCATTERSHOT: u32 = 9;
pub const OP_GPU_THOMPSON_BATCH: u32 = 10;

/// Incremental cell state delta sent to Op 10 (`GPU_THOMPSON_BATCH`, 32 B packed).
#[derive(Clone, Copy, Debug)]
pub struct ThompsonDelta {
    pub cell_id: u32,
    pub a: f32,
    pub b: f32,
    pub visits: f32,
    pub frames: u32,
    pub lane_hash: u32,
    /// `bit 0 = eligible (!dominated && !busy && !sp.dominated)`, `bit 1 = off_route`.
    /// Bits 2..6 = observed cost weight (0..16), 7..30 = mean simulated frames.
    pub flags: u32,
    /// Reserved word. Zero for v139, tagged discounted lane gain for v140.
    pub prog: f32,
}

#[inline]
pub fn unpack_pad(w: u32) -> GamePad {
    let button = (w >> 16) as u16;
    let sx = ((w >> 8) & 0xFF) as u8 as i8;
    let sy = (w & 0xFF) as u8 as i8;
    GamePad::new(button, sx, sy)
}

#[derive(Clone, Debug)]
pub struct RngScreenEntry {
    pub start_rng: u32,
    pub end_rng: u32,
    pub obj_sig: u32,
    pub scores: [f32; 5],
}

#[derive(Clone, Debug)]
pub struct ScattershotTraj {
    pub best_dist: f32,
    pub best_frame: u32,
    pub prng_seed: u32,
    pub pads: Vec<GamePad>,
}

#[derive(Default)]
pub struct GpuSidecarStats {
    pub op8_calls: AtomicU64,
    pub op9_calls: AtomicU64,
    pub op9_seeds: AtomicU64,
    pub gpu_us: AtomicU64,
    pub errors: AtomicU64,
}

thread_local! {
    static TL_STREAM: RefCell<Option<(String, TcpStream)>> = const { RefCell::new(None) };
}

/// v107: upper bound on one sidecar TCP connect attempt.
pub const SIDECAR_CONNECT_TIMEOUT: Duration = Duration::from_secs(2);

/// `TcpStream::connect_timeout` over every resolved address of `addr`.
fn connect_bounded(addr: &str, timeout: Duration) -> std::io::Result<TcpStream> {
    use std::net::ToSocketAddrs;
    let mut last = std::io::Error::new(std::io::ErrorKind::AddrNotAvailable, format!("{addr}: no address"));
    for sa in addr.to_socket_addrs()? {
        match TcpStream::connect_timeout(&sa, timeout) {
            Ok(s) => return Ok(s),
            Err(e) => last = e,
        }
    }
    Err(last)
}

pub struct GpuSidecarClient {
    addr: String,
    supports_resend: bool,
    pub stats: Arc<GpuSidecarStats>,
}

impl GpuSidecarClient {
    pub fn new(addr: impl Into<String>) -> Self {
        Self { addr: addr.into(), supports_resend: false, stats: Arc::new(GpuSidecarStats::default()) }
    }

    pub fn call(&self, op: u32, payload: &[u8]) -> Result<Vec<u8>> {
        TL_STREAM.with(|cell| -> Result<Vec<u8>> {
            let mut slot = cell.borrow_mut();
            let need_connect = match slot.as_ref() {
                Some((a, _)) if a == &self.addr => false,
                _ => true,
            };
            if need_connect {
                // v107: bounded connect. A plain `connect` to a wedged/half-open
                // sidecar can block for the kernel SYN timeout (minutes) on a worker
                // or at shutdown, after the search deadline already fired.
                let s = connect_bounded(&self.addr, SIDECAR_CONNECT_TIMEOUT)
                    .with_context(|| format!("connect GPU sidecar {}", self.addr))?;
                let _ = s.set_nodelay(true);
                let _ = s.set_read_timeout(Some(Duration::from_secs(5)));
                let _ = s.set_write_timeout(Some(Duration::from_secs(5)));
                *slot = Some((self.addr.clone(), s));
            }
            let res = (|| -> Result<Vec<u8>> {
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
            })();
            if res.is_err() {
                *slot = None;
            }
            res
        })
    }

    /// **Op 8 (`GPU_RNG_SCREEN`)**: screens `seeds` (or all `0..65535` when empty)
    /// over `horizon` frames and returns `(gpu_us, entries)`.
    pub fn rng_screen(
        &self,
        course_id: u32,
        horizon: u32,
        top_k: u32,
        seeds: &[u32],
    ) -> Result<(u32, Vec<RngScreenEntry>)> {
        let mut req = Vec::with_capacity(16 + seeds.len() * 4);
        req.extend_from_slice(&course_id.to_le_bytes());
        req.extend_from_slice(&horizon.to_le_bytes());
        req.extend_from_slice(&top_k.to_le_bytes());
        req.extend_from_slice(&(seeds.len() as u32).to_le_bytes());
        for &s in seeds {
            req.extend_from_slice(&s.to_le_bytes());
        }
        let rep = self.call(OP_GPU_RNG_SCREEN, &req)?;
        if rep.len() < 8 {
            bail!("Op 8 reply too short ({} B)", rep.len());
        }
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into().unwrap());
        let m_out = u32::from_le_bytes(rep[4..8].try_into().unwrap()) as usize;
        if rep.len() < 8 + m_out * 32 {
            bail!("Op 8 truncated reply: {} < {}", rep.len(), 8 + m_out * 32);
        }
        let mut out = Vec::with_capacity(m_out);
        for i in 0..m_out {
            let b = &rep[8 + i * 32..8 + (i + 1) * 32];
            out.push(RngScreenEntry {
                start_rng: u32::from_le_bytes(b[0..4].try_into().unwrap()),
                end_rng: u32::from_le_bytes(b[4..8].try_into().unwrap()),
                obj_sig: u32::from_le_bytes(b[8..12].try_into().unwrap()),
                scores: [
                    f32::from_le_bytes(b[12..16].try_into().unwrap()),
                    f32::from_le_bytes(b[16..20].try_into().unwrap()),
                    f32::from_le_bytes(b[20..24].try_into().unwrap()),
                    f32::from_le_bytes(b[24..28].try_into().unwrap()),
                    f32::from_le_bytes(b[28..32].try_into().unwrap()),
                ],
            });
        }
        self.stats.op8_calls.fetch_add(1, Ordering::Relaxed);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        Ok((gpu_us, out))
    }

    /// **Op 9 (`GPU_MARIO_SCATTERSHOT`)**: runs `n_trajectories` × `horizon`
    /// physics rollouts on GPU and returns `(gpu_us, top_k trajectories)`.
    #[allow(clippy::too_many_arguments)]
    pub fn mario_scattershot(
        &self,
        init_pos: [f32; 3],
        init_vel: [f32; 3],
        goal_pos: [f32; 3],
        floor_y: f32,
        wall_lim: f32,
        cam_yaw_rad: f32,
        goal_radius: f32,
        n_trajectories: u32,
        horizon: u32,
        top_k: u32,
        seed: u32,
    ) -> Result<(u32, Vec<ScattershotTraj>)> {
        let mut req = [0u8; 68];
        let floats = [
            init_pos[0], init_pos[1], init_pos[2],
            init_vel[0], init_vel[1], init_vel[2],
            goal_pos[0], goal_pos[1], goal_pos[2],
            floor_y, wall_lim, cam_yaw_rad, goal_radius,
        ];
        for (i, f) in floats.iter().enumerate() {
            req[i * 4..i * 4 + 4].copy_from_slice(&f.to_le_bytes());
        }
        req[52..56].copy_from_slice(&n_trajectories.to_le_bytes());
        req[56..60].copy_from_slice(&horizon.to_le_bytes());
        req[60..64].copy_from_slice(&top_k.to_le_bytes());
        req[64..68].copy_from_slice(&seed.to_le_bytes());

        let rep = self.call(OP_GPU_MARIO_SCATTERSHOT, &req)?;
        if rep.len() < 12 {
            bail!("Op 9 reply too short ({} B)", rep.len());
        }
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into().unwrap());
        let k_out = u32::from_le_bytes(rep[4..8].try_into().unwrap()) as usize;
        let h_out = u32::from_le_bytes(rep[8..12].try_into().unwrap()) as usize;
        let stride = 12 + 4 * h_out;
        if rep.len() < 12 + k_out * stride {
            bail!("Op 9 truncated reply: {} < {}", rep.len(), 12 + k_out * stride);
        }
        let mut out = Vec::with_capacity(k_out);
        for i in 0..k_out {
            let b = &rep[12 + i * stride..12 + (i + 1) * stride];
            let best_dist = f32::from_le_bytes(b[0..4].try_into().unwrap());
            let best_frame = u32::from_le_bytes(b[4..8].try_into().unwrap());
            let prng_seed = u32::from_le_bytes(b[8..12].try_into().unwrap());
            let mut pads = Vec::with_capacity(h_out);
            for t in 0..h_out {
                let w = u32::from_le_bytes(b[12 + t * 4..16 + t * 4].try_into().unwrap());
                pads.push(unpack_pad(w));
            }
            out.push(ScattershotTraj { best_dist, best_frame, prng_seed, pads });
        }
        self.stats.op9_calls.fetch_add(1, Ordering::Relaxed);
        self.stats.op9_seeds.fetch_add(out.len() as u64, Ordering::Relaxed);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        Ok((gpu_us, out))
    }
}

/// Installs batched Op 9 GPU scattershot screening into `obrrt_search::ga::SeedSource`.
/// Called once per GA Gen-0 (zero per-pellet TCP calls); falls back cleanly on errors.
pub struct GpuScattershotSeedSource {
    pub client: Arc<GpuSidecarClient>,
    pub n_trajectories: u32,
    pub horizon: u32,
    pub top_k: u32,
}

impl GpuScattershotSeedSource {
    /// Sidecar tuning from the host env (`OSS_GPU_N_TRAJ`, `OSS_GPU_HORIZON`,
    /// `OSS_GPU_TOP_K`); a malformed value is an error, never a silent default.
    pub fn new(addr: impl Into<String>) -> anyhow::Result<Self> {
        use crate::config::env_parse;
        let n_trajectories = env_parse("OSS_GPU_N_TRAJ")?.unwrap_or(65_536);
        let horizon = env_parse("OSS_GPU_HORIZON")?.unwrap_or(64);
        let top_k = env_parse("OSS_GPU_TOP_K")?.unwrap_or(8);
        Ok(Self { client: Arc::new(GpuSidecarClient::new(addr)), n_trajectories, horizon, top_k })
    }
}

impl SeedSource for GpuScattershotSeedSource {
    fn seeds(
        &self,
        _base: &mut SM64Game,
        start: &St,
        _save: &SaveState,
        stage: &dyn Objective,
        rng: &mut SmallRng,
    ) -> Vec<(Vec<GamePad>, u64)> {
        let Some(goal) = stage.steer_target(start) else {
            return Vec::new();
        };
        let cam_yaw_rad = start.cam_yaw as f32 * std::f32::consts::PI / 32768.0;
        let seed: u32 = rng.random();
        match self.client.mario_scattershot(
            start.pos,
            start.vel,
            goal,
            start.floor_y,
            8192.0,
            cam_yaw_rad,
            120.0,
            self.n_trajectories,
            self.horizon,
            self.top_k,
            seed,
        ) {
            Ok((_, trajs)) => trajs.into_iter().map(|t| (t.pads, 0u64)).collect(),
            Err(_) => {
                self.client.stats.errors.fetch_add(1, Ordering::Relaxed);
                Vec::new()
            }
        }
    }
}

/// Checks `OSS_GPU_SIDECAR=<host:port>` and returns a client if reachable and
/// advertising Op 10 (`GPU_THOMPSON_BATCH`), else `None` (clean CPU fallback).
pub fn connect_thompson_from_env() -> Option<Arc<GpuSidecarClient>> {
    let addr = obrrt_core::flags::var("OSS_GPU_SIDECAR").ok().filter(|s| !s.is_empty())?;
    let mut client = GpuSidecarClient::new(addr.clone());
    let info: serde_json::Value = serde_json::from_slice(&client.call(OP_INFO, &[]).ok()?).ok()?;
    if !info["ops"].as_array()?.iter().any(|op| op == OP_GPU_THOMPSON_BATCH) {
        return None;
    }
    client.supports_resend = info["op10_need_full"] == true;
    let supports_frontier = info["op10_discounted_lane_gain"] == true;
    println!("GPU Thompson Op 10 connected at {addr} supports_frontier={supports_frontier} incremental={}", client.supports_resend);
    Some(Arc::new(client))
}

impl GpuSidecarClient {
    /// Older servers cannot detect an evicted mirror, so always reset there.
    /// A v143 miss retries once, keeping the original sampling parameters.
    pub(crate) fn thompson_refill(
        &self,
        mut send: impl FnMut(bool) -> Result<(u32, u32, Vec<usize>)>,
    ) -> Result<(u32, u32, Vec<usize>)> {
        let mut full = !self.supports_resend;
        loop {
            let reply = send(full)?;
            if reply.0 != u32::MAX {
                return Ok(reply);
            }
            if full || reply.1 != 0 || !reply.2.is_empty() {
                bail!("invalid Op 10 resend request");
            }
            full = true;
        }
    }

    /// v131 Op 10 (`GPU_THOMPSON_BATCH`): incrementally sync dirty cells (32 B each) into
    /// VRAM and run cost-aware CUDA Beta sampling (50% global top-K
    /// + 50% true 2-level hierarchical GPU Lens Thompson across all active `(group, lane)`).
    #[allow(clippy::too_many_arguments)]
    pub fn thompson_batch(
        &self,
        session_id: u64,
        reset: bool,
        n_total: u32,
        deltas: &[ThompsonDelta],
        from_frame: u32,
        to_frame: u32,
        batch_k: u32,
        mode: u32,
        seed: u32,
    ) -> Result<(u32, u32, Vec<usize>)> {
        let mut req = Vec::with_capacity(40 + deltas.len() * 32);
        req.extend_from_slice(&session_id.to_le_bytes());
        req.extend_from_slice(&(u32::from(reset)).to_le_bytes());
        req.extend_from_slice(&n_total.to_le_bytes());
        req.extend_from_slice(&(deltas.len() as u32).to_le_bytes());
        req.extend_from_slice(&from_frame.to_le_bytes());
        req.extend_from_slice(&to_frame.to_le_bytes());
        req.extend_from_slice(&batch_k.to_le_bytes());
        req.extend_from_slice(&mode.to_le_bytes());
        req.extend_from_slice(&seed.to_le_bytes());
        for d in deltas {
            req.extend_from_slice(&d.cell_id.to_le_bytes());
            req.extend_from_slice(&d.a.to_le_bytes());
            req.extend_from_slice(&d.b.to_le_bytes());
            req.extend_from_slice(&d.visits.to_le_bytes());
            req.extend_from_slice(&d.frames.to_le_bytes());
            req.extend_from_slice(&d.lane_hash.to_le_bytes());
            req.extend_from_slice(&d.flags.to_le_bytes());
            req.extend_from_slice(&d.prog.to_le_bytes());
        }
        let rep = self.call(OP_GPU_THOMPSON_BATCH, &req)?;
        if rep.len() < 12 {
            bail!("Op 10 reply too short: {} B", rep.len());
        }
        let gpu_us = u32::from_le_bytes(rep[0..4].try_into().unwrap());
        let k_out = u32::from_le_bytes(rep[4..8].try_into().unwrap()) as usize;
        let n_elig = u32::from_le_bytes(rep[8..12].try_into().unwrap());
        // OP10_NEED_FULL is exactly (UINT32_MAX, 0, 0), never valid on reset.
        if gpu_us == u32::MAX && (reset || rep.len() != 12 || k_out != 0 || n_elig != 0) {
            bail!("unexpected Op 10 resend reply");
        }
        if rep.len() < 12 + k_out * 4 {
            bail!("Op 10 reply truncated: {} < {}", rep.len(), 12 + k_out * 4);
        }
        let mut ids = Vec::with_capacity(k_out);
        for j in 0..k_out {
            let o = 12 + j * 4;
            ids.push(u32::from_le_bytes(rep[o..o + 4].try_into().unwrap()) as usize);
        }
        Ok((gpu_us, n_elig, ids))
    }
}

/// Checks `OSS_GPU_SIDECAR=<host:port>` and installs [`GpuScattershotSeedSource`]
/// into `obrrt_search::ga` if reachable (logs once; an unreachable sidecar
/// never fails a run, a malformed `OSS_GPU_*` value does).
pub fn maybe_install_from_env() -> anyhow::Result<Option<Arc<GpuSidecarClient>>> {
    let Some(addr) = obrrt_core::flags::var("OSS_GPU_SIDECAR").ok().filter(|s| !s.is_empty()) else {
        return Ok(None);
    };
    let src = Arc::new(GpuScattershotSeedSource::new(addr.clone())?);
    match src.client.call(OP_INFO, &[]) {
        Ok(_) => {
            let client = src.client.clone();
            obrrt_search::ga::set_seed_source(Some(src));
            obrrt_search::ga::set_policy_seed(Some(true));
            println!("GPU sidecar connected at {addr} (Op 9 Gen-0 SeedSource active)");
            Ok(Some(client))
        }
        Err(e) => {
            eprintln!("warning: OSS_GPU_SIDECAR={addr} unreachable ({e}); running CPU-only");
            Ok(None)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn thompson_evicted_delta_retries_full_on_loopback() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let mut client = GpuSidecarClient::new(listener.local_addr().unwrap().to_string());
        client.supports_resend = true;
        let server = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            for reset in [0, 1] {
                let mut header = [0; 8];
                socket.read_exact(&mut header).unwrap();
                let word = |buf: &[u8], i: usize| u32::from_le_bytes(buf[i..i + 4].try_into().unwrap());
                assert_eq!(word(&header, 0), OP_GPU_THOMPSON_BATCH);
                let mut req = vec![0; word(&header, 4) as usize];
                socket.read_exact(&mut req).unwrap();
                assert_eq!((word(&req, 8), word(&req, 12), word(&req, 16)), (reset, 2, 1 + reset));
                assert_eq!(word(&req, 36), 42);
                let reply = if reset == 0 {
                    vec![12, u32::MAX, 0, 0]
                } else {
                    assert_eq!((word(&req, 40), word(&req, 72)), (0, 1));
                    vec![16, 321, 1, 1, 1]
                };
                for w in reply {
                    socket.write_all(&w.to_le_bytes()).unwrap();
                }
            }
        });
        let row = ThompsonDelta { cell_id: 0, a: 1., b: 1., visits: 0., frames: 0, lane_hash: 0, flags: 0, prog: 0. };
        let rows = [row, ThompsonDelta { cell_id: 1, flags: 1, ..row }];
        let result = client.thompson_refill(|full| {
            client.thompson_batch(17, full, 2, &rows[..1 + usize::from(full)], 0, 0, 1, 0, 42)
        }).unwrap();
        assert_eq!(result, (321, 1, vec![1]));
        server.join().unwrap();
    }

    #[test]
    fn thompson_resend_is_bounded_and_legacy_starts_full() {
        let mut client = GpuSidecarClient::new("unused");
        for incremental in [false, true] {
            client.supports_resend = incremental;
            let mut attempts = vec![];
            let result = client.thompson_refill(|full| {
                attempts.push(full);
                Ok((u32::MAX, 0, vec![]))
            });
            assert!(result.is_err());
            assert_eq!(attempts, if incremental { vec![false, true] } else { vec![true] });
        }
    }

    #[test]
    fn v107_sidecar_connect_is_bounded() {
        // 192.0.2.1 (TEST-NET-1) is unroutable: an unbounded connect would sit in
        // the kernel SYN timeout; a refused/unreachable error is also fine.
        let t0 = std::time::Instant::now();
        let r = connect_bounded("192.0.2.1:9", Duration::from_millis(300));
        assert!(r.is_err());
        assert!(t0.elapsed() < Duration::from_secs(5), "connect took {:?}", t0.elapsed());
        assert!(connect_bounded("not a host:port", Duration::from_millis(50)).is_err());
    }

    #[test]
    fn unpack_pad_matches_sidecar_wire_encoding() {
        // A_BUTTON (0x8000), stick_x = -64 (0xC0), stick_y = 127 (0x7F)
        let w: u32 = (0x8000u32 << 16) | (0xC0u32 << 8) | 0x7Fu32;
        let p = unpack_pad(w);
        assert_eq!((p.button, p.stick_x, p.stick_y), (0x8000, -64, 127));
    }
}

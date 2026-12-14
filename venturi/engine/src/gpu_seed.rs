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
pub const OP_GPU_QSTEP_GEO_SCREEN: u32 = 11;

pub const OP11_HDR_BYTES: usize = 88;

/// Bitflags for Op 11 (`qstep_geo_screen`) matching `tools/gpu_matrix/gpu_kernels.py`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct QStepScreenFlags(pub u32);

impl QStepScreenFlags {
    pub const PU_CELLS: Self = Self(1 << 0);
    pub const SNAP_78U: Self = Self(1 << 1);
    pub const POCKET_207: Self = Self(1 << 2);
    pub const STEEP_GAP: Self = Self(1 << 3);
    pub const SEAM_200U: Self = Self(1 << 4);
    pub const CLIFF_CROSS: Self = Self(1 << 5);
    pub const FLAG_VEL_FROM_YAW: Self = Self(1 << 6);

    #[inline]
    pub const fn empty() -> Self {
        Self(0)
    }

    #[inline]
    pub const fn bits(self) -> u32 {
        self.0
    }

    #[inline]
    pub const fn from_bits_truncate(bits: u32) -> Self {
        Self(bits & 0x7F)
    }

    #[inline]
    pub const fn contains(self, other: Self) -> bool {
        (self.0 & other.0) == other.0
    }
}

impl std::ops::BitOr for QStepScreenFlags {
    type Output = Self;
    #[inline]
    fn bitor(self, rhs: Self) -> Self {
        Self(self.0 | rhs.0)
    }
}

impl std::ops::BitOrAssign for QStepScreenFlags {
    #[inline]
    fn bitor_assign(&mut self, rhs: Self) {
        self.0 |= rhs.0;
    }
}

impl std::ops::BitAnd for QStepScreenFlags {
    type Output = Self;
    #[inline]
    fn bitand(self, rhs: Self) -> Self {
        Self(self.0 & rhs.0)
    }
}

impl std::ops::BitAndAssign for QStepScreenFlags {
    #[inline]
    fn bitand_assign(&mut self, rhs: Self) {
        self.0 &= rhs.0;
    }
}

/// Geometry screening parameters packed into Op 11's `<2I20f` (88 B) header.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct QStepScreenSpec {
    pub check_mask: QStepScreenFlags,
    pub pu_ix_bounds: [f32; 2],
    pub pu_iz_bounds: [f32; 2],
    pub floor_y: f32,
    /// `[px_min, px_max, pz_min, pz_max]`
    pub pocket_bounds: [f32; 4],
    /// `[gap_x, gap_y, gap_z, gap_hw]`
    pub gap_target: [f32; 4],
    /// `[seam_x, seam_z, seam_r, seam_top_y]`
    pub seam_target: [f32; 4],
    /// `[cliff_nx, cliff_nz, cliff_d]`
    pub cliff_plane: [f32; 3],
}

impl Default for QStepScreenSpec {
    fn default() -> Self {
        Self {
            check_mask: QStepScreenFlags::PU_CELLS
                | QStepScreenFlags::SNAP_78U
                | QStepScreenFlags::POCKET_207,
            pu_ix_bounds: [-8191.0, 8191.0],
            pu_iz_bounds: [-8191.0, 8191.0],
            floor_y: 0.0,
            pocket_bounds: [-1.0, 1.0, -1.0, 1.0],
            gap_target: [0.0, 0.0, 0.0, 0.5],
            seam_target: [0.0, 0.0, 8.0, 100.0],
            cliff_plane: [0.0, 1.0, 0.0],
        }
    }
}

/// Result returned by [`GpuSidecarClient::qstep_geo_screen`].
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct QStepScreenResult {
    pub gpu_us: u32,
    pub n_hits: u32,
    pub hit_mask: Vec<u32>,
    pub hit_q: Vec<i32>,
}

/// Pack Op 11 header (`<2I20f`, 88 bytes) into `dst[..88]`.
#[inline]
pub fn pack_op11_header(n_candidates: u32, spec: &QStepScreenSpec, dst: &mut [u8; OP11_HDR_BYTES]) {
    dst[0..4].copy_from_slice(&n_candidates.to_le_bytes());
    dst[4..8].copy_from_slice(&spec.check_mask.bits().to_le_bytes());
    let floats = [
        spec.pu_ix_bounds[0],
        spec.pu_ix_bounds[1],
        spec.pu_iz_bounds[0],
        spec.pu_iz_bounds[1],
        spec.floor_y,
        spec.pocket_bounds[0],
        spec.pocket_bounds[1],
        spec.pocket_bounds[2],
        spec.pocket_bounds[3],
        spec.gap_target[0],
        spec.gap_target[1],
        spec.gap_target[2],
        spec.gap_target[3],
        spec.seam_target[0],
        spec.seam_target[1],
        spec.seam_target[2],
        spec.seam_target[3],
        spec.cliff_plane[0],
        spec.cliff_plane[1],
        spec.cliff_plane[2],
    ];
    for (i, f) in floats.iter().enumerate() {
        let o = 8 + i * 4;
        dst[o..o + 4].copy_from_slice(&f.to_le_bytes());
    }
}

/// Exact CPU reference matching `gpu_kernels.py::cpu_qstep_geo_screen` and Triton Op 11.
pub fn cpu_qstep_geo_screen(
    spec: &QStepScreenSpec,
    px: &[f32],
    py: &[f32],
    pz: &[f32],
    vx: &[f32],
    vy: &[f32],
    vz: &[f32],
    yaw: &[i32],
) -> Result<(Vec<u32>, Vec<i32>)> {
    let n = px.len();
    if py.len() != n || pz.len() != n || vx.len() != n || vy.len() != n || vz.len() != n || yaw.len() != n {
        bail!("cpu_qstep_geo_screen: mismatched SoA slice lengths");
    }
    let mut hit_mask = Vec::with_capacity(n);
    let mut hit_q = Vec::with_capacity(n);
    let req = spec.check_mask.bits() & 0x3F;
    let vel_from_yaw = spec.check_mask.contains(QStepScreenFlags::FLAG_VEL_FROM_YAW);
    let [pu_ix_min, pu_ix_max] = spec.pu_ix_bounds;
    let [pu_iz_min, pu_iz_max] = spec.pu_iz_bounds;
    let fy = spec.floor_y;
    let [px_min, px_max, pz_min, pz_max] = spec.pocket_bounds;
    let [gx, gy, gz, ghw] = spec.gap_target;
    let [sx, sz, sr, stop_y] = spec.seam_target;
    let [cnx, cnz, cd] = spec.cliff_plane;

    for i in 0..n {
        let (vx_i, vz_i) = if vel_from_yaw {
            let idx = ((yaw[i] & 0xFFFF) >> 4) as f32;
            let ang = idx * (2.0f32 * std::f32::consts::PI / 4096.0f32);
            let fv = vx[i];
            (fv * ang.sin(), fv * ang.cos())
        } else {
            (vx[i], vz[i])
        };
        let dx = vx_i * 0.25f32;
        let dy = vy[i] * 0.25f32;
        let dz = vz_i * 0.25f32;

        let mut cells_ok_all = true;
        let mut out_m = 0u32;
        let mut out_q = -1i32;

        for q in 0..4i32 {
            let sk = (q + 1) as f32;
            let pk = q as f32;
            let qx = px[i] + dx * sk;
            let qy = py[i] + dy * sk;
            let qz = pz[i] + dz * sk;
            let prev_x = px[i] + dx * pk;
            let prev_z = pz[i] + dz * pk;

            let ix = ((qx as i32) as i16) as i32;
            let iz = ((qz as i32) as i16) as i32;
            let in_sm64 = ix > -8192 && ix < 8192 && iz > -8192 && iz < 8192;
            let in_pu_box = (ix as f32) >= pu_ix_min
                && (ix as f32) <= pu_ix_max
                && (iz as f32) >= pu_iz_min
                && (iz as f32) <= pu_iz_max;
            cells_ok_all &= in_sm64;
            let b_pu = cells_ok_all && in_pu_box;

            let b_snap = qy >= (fy - 78.0f32) && qy <= fy;
            let b_pocket = qx >= px_min && qx <= px_max && qz >= pz_min && qz <= pz_max;
            let b_gap = (qx - gx).abs() <= ghw && (qz - gz).abs() <= ghw && (qy - gy).abs() <= 40.0f32;
            let b_seam = (qx - sx).abs() <= sr
                && (qz - sz).abs() <= sr
                && (qy + 30.0f32) <= stop_y
                && (qy + 150.0f32) > stop_y;
            let prev_proj = prev_x * cnx + prev_z * cnz;
            let curr_proj = qx * cnx + qz * cnz;
            let b_cliff = prev_proj <= cd && curr_proj > cd;

            let q_bits = u32::from(b_pu)
                | (u32::from(b_snap) << 1)
                | (u32::from(b_pocket) << 2)
                | (u32::from(b_gap) << 3)
                | (u32::from(b_seam) << 4)
                | (u32::from(b_cliff) << 5);
            let is_hit = if req != 0 { (q_bits & req) == req } else { q_bits != 0 };
            if is_hit && out_q < 0 {
                out_q = q;
                out_m = q_bits;
            }
        }
        hit_mask.push(out_m);
        hit_q.push(out_q);
    }
    Ok((hit_mask, hit_q))
}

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
    pub op11_calls: AtomicU64,
    pub op11_candidates: AtomicU64,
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
        let mut out = Vec::new();
        self.call_into(op, payload, &mut out)?;
        Ok(out)
    }

    /// Zero-allocation-friendly TCP RPC writing the reply bytes into `out_rep`.
    pub fn call_into(&self, op: u32, payload: &[u8], out_rep: &mut Vec<u8>) -> Result<()> {
        TL_STREAM.with(|cell| -> Result<()> {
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
            let res = (|| -> Result<()> {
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
                out_rep.resize(rlen, 0);
                if rlen > 0 {
                    stream.read_exact(out_rep)?;
                }
                Ok(())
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

    /// **Op 11 (`GPU_QSTEP_GEO_SCREEN`)**: zero-allocation-friendly unrolled 4-quarter-step
    /// geometry screen (`q = 0..=3`) using caller-owned scratch and output buffers.
    ///
    /// Wire format (`OP11_HDR_FMT = "<2I20f"`, 88 B header + 28 B/candidate SoA body):
    /// - Req: `(n_cand, check_mask, pu_ix[2], pu_iz[2], floor_y, pocket[4], gap[4], seam[4], cliff[3])`
    ///        `+ px[N] + py[N] + pz[N] + vx[N] + vy[N] + vz[N] + yaw[N]`
    /// - Rep: `<III (gpu_us, n_out, n_hits)` `+ hit_mask: u32[n_out]` `+ hit_q: i32[n_out]`
    /// Returns `(gpu_us, n_hits)`.
    #[allow(clippy::too_many_arguments)]
    pub fn qstep_geo_screen_into(
        &self,
        spec: &QStepScreenSpec,
        px: &[f32],
        py: &[f32],
        pz: &[f32],
        vx: &[f32],
        vy: &[f32],
        vz: &[f32],
        yaw: &[i32],
        scratch_req: &mut Vec<u8>,
        scratch_rep: &mut Vec<u8>,
        out_mask: &mut Vec<u32>,
        out_q: &mut Vec<i32>,
    ) -> Result<(u32, u32)> {
        let n = px.len();
        if py.len() != n || pz.len() != n || vx.len() != n || vy.len() != n || vz.len() != n || yaw.len() != n {
            bail!(
                "Op 11 SoA length mismatch: px={n} py={} pz={} vx={} vy={} vz={} yaw={}",
                py.len(),
                pz.len(),
                vx.len(),
                vy.len(),
                vz.len(),
                yaw.len()
            );
        }
        let n_u32 = u32::try_from(n).context("Op 11 candidate count exceeds u32")?;
        let need_req = OP11_HDR_BYTES + n * 28;
        scratch_req.clear();
        if scratch_req.capacity() < need_req {
            scratch_req.reserve(need_req - scratch_req.capacity());
        }
        let mut hdr = [0u8; OP11_HDR_BYTES];
        pack_op11_header(n_u32, spec, &mut hdr);
        scratch_req.extend_from_slice(&hdr);
        for arr in [px, py, pz, vx, vy, vz] {
            for &v in arr {
                scratch_req.extend_from_slice(&v.to_le_bytes());
            }
        }
        for &y in yaw {
            scratch_req.extend_from_slice(&y.to_le_bytes());
        }

        self.call_into(OP_GPU_QSTEP_GEO_SCREEN, scratch_req, scratch_rep)?;
        if scratch_rep.len() < 12 {
            bail!("Op 11 reply too short ({} B)", scratch_rep.len());
        }
        let gpu_us = u32::from_le_bytes(scratch_rep[0..4].try_into().unwrap());
        let n_out = u32::from_le_bytes(scratch_rep[4..8].try_into().unwrap()) as usize;
        let n_hits = u32::from_le_bytes(scratch_rep[8..12].try_into().unwrap());
        if n_out != n {
            bail!("Op 11 reply count mismatch: got {n_out}, expected {n}");
        }
        let expect_rep = 12 + n_out * 8;
        if scratch_rep.len() < expect_rep {
            bail!("Op 11 truncated reply: {} < {expect_rep}", scratch_rep.len());
        }
        out_mask.clear();
        out_q.clear();
        if out_mask.capacity() < n_out {
            out_mask.reserve(n_out - out_mask.capacity());
        }
        if out_q.capacity() < n_out {
            out_q.reserve(n_out - out_q.capacity());
        }
        let mask_off = 12;
        let q_off = 12 + n_out * 4;
        for i in 0..n_out {
            let mo = mask_off + i * 4;
            let qo = q_off + i * 4;
            out_mask.push(u32::from_le_bytes(scratch_rep[mo..mo + 4].try_into().unwrap()));
            out_q.push(i32::from_le_bytes(scratch_rep[qo..qo + 4].try_into().unwrap()));
        }
        self.stats.op11_calls.fetch_add(1, Ordering::Relaxed);
        self.stats.op11_candidates.fetch_add(n as u64, Ordering::Relaxed);
        self.stats.gpu_us.fetch_add(gpu_us as u64, Ordering::Relaxed);
        Ok((gpu_us, n_hits))
    }

    /// **Op 11 (`GPU_QSTEP_GEO_SCREEN`)**: screens `N` SoA trajectories across all 4
    /// SM64 quarter-steps on RTX GPU sidecar.
    #[allow(clippy::too_many_arguments)]
    pub fn qstep_geo_screen(
        &self,
        spec: &QStepScreenSpec,
        px: &[f32],
        py: &[f32],
        pz: &[f32],
        vx: &[f32],
        vy: &[f32],
        vz: &[f32],
        yaw: &[i32],
    ) -> Result<QStepScreenResult> {
        let mut req = Vec::new();
        let mut rep = Vec::new();
        let mut hit_mask = Vec::new();
        let mut hit_q = Vec::new();
        let (gpu_us, n_hits) = self.qstep_geo_screen_into(
            spec,
            px,
            py,
            pz,
            vx,
            vy,
            vz,
            yaw,
            &mut req,
            &mut rep,
            &mut hit_mask,
            &mut hit_q,
        )?;
        Ok(QStepScreenResult { gpu_us, n_hits, hit_mask, hit_q })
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

    #[test]
    fn op11_wire_pack_unpack_and_zero_alloc_roundtrip() {
        assert_eq!(OP11_HDR_BYTES, 88);
        let flags = QStepScreenFlags::PU_CELLS
            | QStepScreenFlags::SNAP_78U
            | QStepScreenFlags::CLIFF_CROSS
            | QStepScreenFlags::FLAG_VEL_FROM_YAW;
        assert_eq!(flags.bits(), (1 << 0) | (1 << 1) | (1 << 5) | (1 << 6));

        let spec = QStepScreenSpec {
            check_mask: flags,
            pu_ix_bounds: [-100.0, 200.0],
            pu_iz_bounds: [-300.0, 400.0],
            floor_y: 150.0,
            pocket_bounds: [10.0, 11.0, 20.0, 21.0],
            gap_target: [1.0, 2.0, 3.0, 0.5],
            seam_target: [4.0, 5.0, 8.0, 100.0],
            cliff_plane: [0.0, 1.0, 5.0],
        };

        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let client = GpuSidecarClient::new(listener.local_addr().unwrap().to_string());
        let server = std::thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            for expected_n in [3usize, 0usize, 3usize] {
                let mut hdr = [0u8; 8];
                socket.read_exact(&mut hdr).unwrap();
                let op = u32::from_le_bytes(hdr[0..4].try_into().unwrap());
                let plen = u32::from_le_bytes(hdr[4..8].try_into().unwrap()) as usize;
                assert_eq!(op, OP_GPU_QSTEP_GEO_SCREEN);
                assert_eq!(plen, OP11_HDR_BYTES + expected_n * 28);
                let mut payload = vec![0u8; plen];
                socket.read_exact(&mut payload).unwrap();

                let n_cand = u32::from_le_bytes(payload[0..4].try_into().unwrap()) as usize;
                let mask = u32::from_le_bytes(payload[4..8].try_into().unwrap());
                assert_eq!(n_cand, expected_n);
                assert_eq!(mask, flags.bits());
                let f = |idx: usize| f32::from_le_bytes(payload[8 + idx * 4..12 + idx * 4].try_into().unwrap());
                assert_eq!((f(0), f(1), f(2), f(3), f(4)), (-100.0, 200.0, -300.0, 400.0, 150.0));
                assert_eq!((f(5), f(6), f(7), f(8)), (10.0, 11.0, 20.0, 21.0));
                assert_eq!((f(9), f(10), f(11), f(12)), (1.0, 2.0, 3.0, 0.5));
                assert_eq!((f(13), f(14), f(15), f(16)), (4.0, 5.0, 8.0, 100.0));
                assert_eq!((f(17), f(18), f(19)), (0.0, 1.0, 5.0));

                if expected_n == 3 {
                    // Verify SoA layout: px[0..3], ..., yaw[0..3]
                    let px0 = f32::from_le_bytes(payload[88..92].try_into().unwrap());
                    let yaw2 = i32::from_le_bytes(payload[88 + 6 * 12 + 8..88 + 6 * 12 + 12].try_into().unwrap());
                    assert_eq!(px0, 1.5);
                    assert_eq!(yaw2, -16384);
                }

                let n_hits = if expected_n == 3 { 2u32 } else { 0u32 };
                let mut rep = Vec::with_capacity(12 + expected_n * 8);
                rep.extend_from_slice(&42u32.to_le_bytes());
                rep.extend_from_slice(&(expected_n as u32).to_le_bytes());
                rep.extend_from_slice(&n_hits.to_le_bytes());
                if expected_n == 3 {
                    for m in [0b100011u32, 0u32, 0b100011u32] {
                        rep.extend_from_slice(&m.to_le_bytes());
                    }
                    for q in [0i32, -1i32, 3i32] {
                        rep.extend_from_slice(&q.to_le_bytes());
                    }
                }
                socket.write_all(&(rep.len() as u32).to_le_bytes()).unwrap();
                socket.write_all(&rep).unwrap();
            }
        });

        let px = [1.5f32, 2.5, 3.5];
        let py = [80.0f32, 80.0, 80.0];
        let pz = [0.0f32, 0.0, 0.0];
        let vx = [40.0f32, 0.0, 80.0];
        let vy = [0.0f32, 0.0, 0.0];
        let vz = [0.0f32, 0.0, 0.0];
        let yaw = [0i32, 8192, -16384];

        let r1 = client.qstep_geo_screen(&spec, &px, &py, &pz, &vx, &vy, &vz, &yaw).unwrap();
        assert_eq!(r1.gpu_us, 42);
        assert_eq!(r1.n_hits, 2);
        assert_eq!(r1.hit_mask, vec![0b100011, 0, 0b100011]);
        assert_eq!(r1.hit_q, vec![0, -1, 3]);

        // Empty batch check
        let r0 = client.qstep_geo_screen(&spec, &[], &[], &[], &[], &[], &[], &[]).unwrap();
        assert_eq!((r0.n_hits, r0.hit_mask.len(), r0.hit_q.len()), (0, 0, 0));

        // Zero-allocation reuse check on `qstep_geo_screen_into`
        let mut s_req = Vec::with_capacity(OP11_HDR_BYTES + 3 * 28);
        let mut s_rep = Vec::with_capacity(12 + 3 * 8);
        let mut out_m = Vec::with_capacity(3);
        let mut out_q = Vec::with_capacity(3);
        let caps0 = (s_req.capacity(), s_rep.capacity(), out_m.capacity(), out_q.capacity());
        let (_, nh) = client
            .qstep_geo_screen_into(&spec, &px, &py, &pz, &vx, &vy, &vz, &yaw, &mut s_req, &mut s_rep, &mut out_m, &mut out_q)
            .unwrap();
        assert_eq!(nh, 2);
        assert_eq!((s_req.capacity(), s_rep.capacity(), out_m.capacity(), out_q.capacity()), caps0);

        // Mismatched SoA lengths must error cleanly
        assert!(client.qstep_geo_screen(&spec, &px[..2], &py, &pz, &vx, &vy, &vz, &yaw).is_err());
        server.join().unwrap();
    }

    #[test]
    fn op11_live_18099_triton_roundtrip_parity() {
        let client = GpuSidecarClient::new("127.0.0.1:18099");
        let Ok(info_bytes) = client.call(OP_INFO, &[]) else {
            eprintln!("SKIP op11_live_18099_triton_roundtrip_parity: 127.0.0.1:18099 unreachable");
            return;
        };
        let info: serde_json::Value = serde_json::from_slice(&info_bytes).unwrap();
        assert!(
            info["ops"].as_array().is_some_and(|ops| ops.iter().any(|op| op == OP_GPU_QSTEP_GEO_SCREEN)),
            "live :18099 missing Op 11 in {info}"
        );

        let px = [100.5f32, 0.0, 0.0, -100.5, -100.5, 0.0, 65536.0 + 100.5, 8190.0, 0.0, 0.0, 0.0, 0.0];
        let py = [80.0f32, 50.0, 0.0, 80.0, 80.0, 0.0, 80.0, 80.0, 50.0, 0.0, 0.0, 0.0];
        let pz = [120.5f32, 4.0, -30.0, -200.5, -200.5, -10.0, 120.5, 120.5, 4.0, -30.0, -10.0, 0.0];
        let vx = [0.0f32, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 40.0, 0.0, 0.0, 0.0, 0.0];
        let vy = [0.0f32; 12];
        let vz = [100.0f32, 32.0, 80.0, 100.0, -100.0, 40.0, 100.0, 0.0, 32.0, 80.0, 40.0, 0.0];
        let yaw = [0i32, 4096, 8192, 16384, -16384, -8192, 32767, -32768, 1234, -5678, 0, 2048];

        let specs = [
            QStepScreenSpec {
                check_mask: QStepScreenFlags::PU_CELLS | QStepScreenFlags::SNAP_78U | QStepScreenFlags::POCKET_207,
                floor_y: 150.0,
                pocket_bounds: [100.0, 101.0, 195.0, 201.0],
                ..Default::default()
            },
            QStepScreenSpec {
                check_mask: QStepScreenFlags::PU_CELLS | QStepScreenFlags::STEEP_GAP,
                floor_y: 150.0,
                gap_target: [0.0, 50.0, 20.0, 0.5],
                ..Default::default()
            },
            QStepScreenSpec {
                check_mask: QStepScreenFlags::PU_CELLS | QStepScreenFlags::SEAM_200U,
                floor_y: 150.0,
                seam_target: [0.0, 30.0, 8.0, 100.0],
                ..Default::default()
            },
            QStepScreenSpec {
                check_mask: QStepScreenFlags::PU_CELLS | QStepScreenFlags::CLIFF_CROSS | QStepScreenFlags::FLAG_VEL_FROM_YAW,
                floor_y: 150.0,
                cliff_plane: [0.0, 1.0, 5.0],
                ..Default::default()
            },
        ];

        for spec in specs {
            let gpu = client.qstep_geo_screen(&spec, &px, &py, &pz, &vx, &vy, &vz, &yaw).unwrap();
            let (cpu_mask, cpu_q) = cpu_qstep_geo_screen(&spec, &px, &py, &pz, &vx, &vy, &vz, &yaw).unwrap();
            assert_eq!(gpu.hit_mask, cpu_mask, "hit_mask parity mismatch for {:?}", spec.check_mask);
            assert_eq!(gpu.hit_q, cpu_q, "hit_q parity mismatch for {:?}", spec.check_mask);
            let cpu_hits = cpu_q.iter().filter(|&&q| q >= 0).count() as u32;
            assert_eq!(gpu.n_hits, cpu_hits);
        }
    }
}

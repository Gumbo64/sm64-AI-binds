//! ULTRA-FINE (1-degree + 1-unit exact refinement) REAL-SM64 physics scanner for
//! EVERY C-Up braking (`ACT_BRAKING`) speed-building spot across ALL of PSS!

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS};
use obrrt_core::layout::*;
use obrrt_core::read_state;
use rayon::prelude::*;
use sm64_binds::{GamePad, SM64Game};
use std::collections::{HashMap, HashSet};

const ACT_BRAKING: u32 = 0x0400_0445;

fn read_m64_pads(path: &str) -> Result<Vec<GamePad>> {
    let data = std::fs::read(path)?;
    let body = &data[1024..];
    let mut pads = Vec::with_capacity(body.len() / 4);
    for ch in body.chunks_exact(4) {
        let btn = u16::from_be_bytes([ch[0], ch[1]]);
        pads.push(GamePad::new(btn, ch[2] as i8, ch[3] as i8));
    }
    Ok(pads)
}

fn set_mario_braking(g: &mut SM64Game, pos: [f32; 3], yaw: i16, fv: f32) {
    let base = obrrt_core::layout::addrs().gMarioStates as u64;
    let rad = (yaw as f32) * std::f32::consts::TAU / 65536.0;
    let vx = fv * rad.sin();
    let vz = fv * rad.cos();
    let (store, _inst, mem) = g.wasm_parts();
    let view = mem.view(store);
    let _ = view.write(base + MARIO_action as u64, &ACT_BRAKING.to_le_bytes());
    let _ = view.write(base + MARIO_actionState as u64, &0u16.to_le_bytes());
    let _ = view.write(base + MARIO_actionTimer as u64, &0u16.to_le_bytes());
    let _ = view.write(base + MARIO_pos as u64, &pos[0].to_le_bytes());
    let _ = view.write(base + (MARIO_pos + 4) as u64, &pos[1].to_le_bytes());
    let _ = view.write(base + (MARIO_pos + 8) as u64, &pos[2].to_le_bytes());
    let _ = view.write(base + MARIO_vel as u64, &vx.to_le_bytes());
    let _ = view.write(base + (MARIO_vel + 4) as u64, &0.0f32.to_le_bytes());
    let _ = view.write(base + (MARIO_vel + 8) as u64, &vz.to_le_bytes());
    let _ = view.write(base + MARIO_forwardVel as u64, &fv.to_le_bytes());
    let _ = view.write(base + MARIO_slideVelX as u64, &vx.to_le_bytes());
    let _ = view.write(base + MARIO_slideVelZ as u64, &vz.to_le_bytes());
    let _ = view.write(base + (MARIO_faceAngle + 2) as u64, &yaw.to_le_bytes());
    let _ = view.write(base + MARIO_slideYaw as u64, &yaw.to_le_bytes());
}

#[derive(Clone)]
struct Tri {
    v: [[f32; 3]; 3],
    n: [f32; 3],
}

fn parse_pss_collision() -> Result<(Vec<Tri>, Vec<Tri>)> {
    let txt = std::fs::read_to_string(
        "/workspaces/sm64-combined/sm64-binds/sm64-port/levels/pss/areas/1/collision.inc.c",
    )?;
    let mut verts = Vec::new();
    let mut tris = Vec::new();
    for line in txt.lines() {
        let l = line.trim();
        if let Some(rest) = l.strip_prefix("COL_VERTEX(") {
            if let Some(inner) = rest.split(')').next() {
                let nums: Vec<f32> = inner.split(',').filter_map(|s| s.trim().parse::<f32>().ok()).collect();
                if nums.len() == 3 { verts.push([nums[0], nums[1], nums[2]]); }
            }
        } else if let Some(rest) = l.strip_prefix("COL_TRI(") {
            if let Some(inner) = rest.split(')').next() {
                let nums: Vec<usize> = inner.split(',').filter_map(|s| s.trim().parse::<usize>().ok()).collect();
                if nums.len() == 3 { tris.push((nums[0], nums[1], nums[2])); }
            }
        }
    }
    let mut walls = Vec::new();
    let mut floors = Vec::new();
    for (a, b, c) in tris {
        let (v0, v1, v2) = (verts[a], verts[b], verts[c]);
        let (ux, uy, uz) = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]);
        let (wx, wy, wz) = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]);
        let (nx, ny, nz) = (uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx);
        let len = (nx * nx + ny * ny + nz * nz).sqrt();
        if len < 1e-6 { continue; }
        let n = [nx / len, ny / len, nz / len];
        let tri = Tri { v: [v0, v1, v2], n };
        if n[1].abs() < 0.05 { walls.push(tri); } else if n[1] > 0.5 { floors.push(tri); }
    }
    Ok((walls, floors))
}

fn pt_in_tri_xz(px: f32, pz: f32, v: &[[f32; 3]; 3]) -> bool {
    let sign = |p1: (f32, f32), p2: [f32; 3], p3: [f32; 3]| {
        (p1.0 - p3[0]) * (p2[2] - p3[2]) - (p2[0] - p3[0]) * (p1.1 - p3[2])
    };
    let d1 = sign((px, pz), v[0], v[1]);
    let d2 = sign((px, pz), v[1], v[2]);
    let d3 = sign((px, pz), v[2], v[0]);
    !(((d1 < 0.0) || (d2 < 0.0) || (d3 < 0.0)) && ((d1 > 0.0) || (d2 > 0.0) || (d3 > 0.0)))
}

fn find_steep_floors_at(px: f32, pz: f32, y_min: f32, y_max: f32, floors: &[Tri]) -> Vec<f32> {
    let mut ys = Vec::new();
    for f in floors {
        let steep = (f.n[0] * f.n[0] + f.n[2] * f.n[2]).sqrt();
        if steep < 0.06 { continue; }
        if pt_in_tri_xz(px, pz, &f.v) {
            let py = f.v[0][1] - (f.n[0] * (px - f.v[0][0]) + f.n[2] * (pz - f.v[0][2])) / f.n[1];
            if py >= y_min - 80.0 && py <= y_max + 80.0 { ys.push(py); }
        }
    }
    ys
}

fn wall_seg(w: &Tri) -> ([f32; 2], [f32; 2], f32, f32) {
    let pts = [[w.v[0][0], w.v[0][2]], [w.v[1][0], w.v[1][2]], [w.v[2][0], w.v[2][2]]];
    let mut best = (pts[0], pts[1], -1.0f32);
    for i in 0..3 {
        for j in (i + 1)..3 {
            let d = (pts[i][0] - pts[j][0]).hypot(pts[i][1] - pts[j][1]);
            if d > best.2 { best = (pts[i], pts[j], d); }
        }
    }
    let y0 = w.v[0][1].min(w.v[1][1]).min(w.v[2][1]);
    let y1 = w.v[0][1].max(w.v[1][1]).max(w.v[2][1]);
    (best.0, best.1, y0, y1)
}

fn eval_pin(
    g: &mut SM64Game,
    sv_base: &sm64_binds::SaveState,
    pos: [f32; 3],
    yaw: i16,
    fv0: f32,
    max_steps: u32,
) -> (u32, f32, [f32; 3], [f32; 3], u32) {
    let _ = g.load_state(sv_base);
    set_mario_braking(g, pos, yaw, fv0);
    let mut p_ref = pos;
    let mut max_fv = fv0;
    let mut last_pin_pos = pos;
    for step in 0..max_steps {
        let _ = g.step_game(GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0));
        let s = read_state(g, 0, false);
        if s.action != ACT_BRAKING {
            return (step, max_fv, last_pin_pos, s.pos, s.action);
        }
        if step == 3 { p_ref = s.pos; }
        if step > 5 && (s.pos[0] - p_ref[0]).hypot(s.pos[2] - p_ref[2]) > 140.0 {
            // Drifted away (not pinned!)
            return (step, max_fv, last_pin_pos, s.pos, 0xDEAD_0001);
        }
        if s.forward_vel.abs() > max_fv.abs() {
            max_fv = s.forward_vel;
            last_pin_pos = s.pos;
        }
    }
    (max_steps, max_fv, last_pin_pos, last_pin_pos, ACT_BRAKING)
}

fn main() -> Result<()> {
    let (walls, floors) = parse_pss_collision()?;
    let mut cands_map: HashMap<(i32, i32, i32), [f32; 3]> = HashMap::new();

    for w in &walls {
        let (a, b, y0, y1) = wall_seg(w);
        let len = (b[0] - a[0]).hypot(b[1] - a[1]);
        if len < 5.0 { continue; }
        let tx = (b[0] - a[0]) / len;
        let tz = (b[1] - a[1]) / len;
        let (nx, nz) = (w.n[0], w.n[2]);
        for &(pt, sgn) in &[(a, -1.0f32), (b, 1.0f32), ([(a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5], 0.0f32)] {
            for &r in &[24.0f32, 50.0f32] {
                for &ts in &[0.0f32, 1.0f32] {
                    if sgn == 0.0 && ts != 0.0 { continue; }
                    let px = pt[0] + r * nx + ts * r * sgn * tx;
                    let pz = pt[1] + r * nz + ts * r * sgn * tz;
                    for fy in find_steep_floors_at(px, pz, y0, y1, &floors) {
                        let key = ((px / 25.0).round() as i32, (fy / 50.0).round() as i32, (pz / 25.0).round() as i32);
                        cands_map.entry(key).or_insert([px, fy, pz]);
                    }
                }
            }
        }
    }
    cands_map.insert((1480 / 25, -1828 / 50, -1644 / 25), [1480.0, -1828.6625, -1644.0]);
    let cands: Vec<[f32; 3]> = cands_map.into_values().collect();
    println!("Scanning {} wall-adjacent steep spots at 2-deg resolution + exact-1-unit yaw refinement...", cands.len());

    let base_pads = read_m64_pads(
        "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_pin_base.m64",
    )?;
    let game_gen = obrrt_core::version::generator_from_bytes(oss2::run::rom()?)?;
    let mut g0 = game_gen.create_game()?;
    for &p in &base_pads { g0.step_game(p)?; }
    let sv_base = g0.save_state();

    #[derive(Debug, Clone)]
    struct Hit {
        pin_pos: [f32; 3],
        yaw: i16,
        fv_sign: f32,
        accel: f32,
        max_fv: f32,
        steps: u32,
        rel_pos: [f32; 3],
        rel_act: u32,
        min_dc: f32,
        min_db: f32,
    }

    let hits: Vec<Hit> = cands
        .par_iter()
        .map_init(
            || game_gen.create_game().expect("create_game"),
            |g, &pos| {
                // Pass 1: 180 yaws (2 deg = 364 units) x 2 signs x 20 frames (fast!)
                let mut best_cand: Option<(i16, f32, u32, f32)> = None;
                for k in 0..180 {
                    let yaw = (k * 364 - 32768) as i16;
                    for &fv0 in &[-55.0f32, 55.0f32] {
                        let (st, mfv, _, _, act) = eval_pin(g, &sv_base, pos, yaw, fv0, 22);
                        if st >= 18 && act == ACT_BRAKING && mfv.abs() > 56.0 {
                            if best_cand.map_or(true, |b| mfv.abs() > b.3) {
                                best_cand = Some((yaw, fv0, st, mfv.abs()));
                            }
                        }
                    }
                }
                let Some((coarse_yaw, fv0, _, _)) = best_cand else { return Vec::new(); };

                // Pass 2: Fine yaw refinement around coarse_yaw: +/- 400 step 25, then +/- 30 step 3, then +/- 4 step 1!
                let mut best_yaw = coarse_yaw;
                let mut best_mfv = 0.0f32;
                for off in (-400i32..=400).step_by(25) {
                    let y = coarse_yaw.wrapping_add(off as i16);
                    let (_, mfv, _, _, _) = eval_pin(g, &sv_base, pos, y, fv0, 400);
                    if mfv.abs() > best_mfv { best_mfv = mfv.abs(); best_yaw = y; }
                }
                let mid_yaw = best_yaw;
                for off in (-30i32..=30).step_by(3) {
                    let y = mid_yaw.wrapping_add(off as i16);
                    let (_, mfv, _, _, _) = eval_pin(g, &sv_base, pos, y, fv0, 1200);
                    if mfv.abs() > best_mfv { best_mfv = mfv.abs(); best_yaw = y; }
                }
                let fine_yaw = best_yaw;
                for off in -4i32..=4 {
                    let y = fine_yaw.wrapping_add(off as i16);
                    let (_, mfv, _, _, _) = eval_pin(g, &sv_base, pos, y, fv0, 2500);
                    if mfv.abs() > best_mfv { best_mfv = mfv.abs(); best_yaw = y; }
                }

                // Final full evaluation up to 3500 frames!
                let (steps, max_fv, pin_pos, rel_pos, rel_act) = eval_pin(g, &sv_base, pos, best_yaw, fv0, 3500);
                if max_fv.abs() < 80.0 { return Vec::new(); }
                let accel = (max_fv.abs() - 55.0) / (steps.max(1) as f32);

                // Trace 60f of flight after release (if it released into air)
                let mut min_dc = (rel_pos[0] + 6819.0).hypot(rel_pos[2] + 1542.8);
                let mut min_db = (rel_pos[0] + 6385.0).hypot(rel_pos[2] - 5770.0);
                if (rel_act & 0x0000_0800) != 0 {
                    for _ in 0..60 {
                        let _ = g.step_game(GamePad::new(A_BUTTON, 0, 0));
                        let sf = read_state(g, 0, false);
                        min_dc = min_dc.min((sf.pos[0] + 6819.0).hypot(sf.pos[2] + 1542.8));
                        min_db = min_db.min((sf.pos[0] + 6385.0).hypot(sf.pos[2] - 5770.0));
                        if sf.pos[1] < -5500.0 { break; }
                    }
                }
                vec![Hit {
                    pin_pos,
                    yaw: best_yaw,
                    fv_sign: fv0.signum(),
                    accel,
                    max_fv,
                    steps,
                    rel_pos,
                    rel_act,
                    min_dc,
                    min_db,
                }]
            },
        )
        .flatten()
        .collect();

    let mut seen: HashSet<(i32, i32, i32)> = HashSet::new();
    let mut uniq = Vec::new();
    let mut sorted = hits;
    sorted.sort_by(|a, b| b.max_fv.abs().partial_cmp(&a.max_fv.abs()).unwrap());
    for h in sorted {
        let k = (
            (h.pin_pos[0] / 100.0).round() as i32,
            (h.pin_pos[1] / 100.0).round() as i32,
            (h.pin_pos[2] / 100.0).round() as i32,
        );
        if seen.insert(k) {
            uniq.push(h);
        }
    }

    println!("\n=== ALL {} FINE-REFINED c^ BRAKING PIN SPOTS IN PSS (|max_fv| >= 80) ===", uniq.len());
    for h in &uniq {
        println!(
            "  pin=({:7.1},{:7.1},{:7.1}) yaw={:6} sgn={:+.0} accel={:.3} max_fv={:8.2} ({:4}f) rel=({:7.1},{:7.1},{:7.1}) act={:#010x} | d_corner={:5.0} d_box={:5.0}",
            h.pin_pos[0], h.pin_pos[1], h.pin_pos[2], h.yaw, h.fv_sign, h.accel, h.max_fv, h.steps,
            h.rel_pos[0], h.rel_pos[1], h.rel_pos[2], h.rel_act, h.min_dc, h.min_db
        );
    }
    Ok(())
}

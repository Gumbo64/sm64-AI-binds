//! Experiment A: Exact 1-unit yaw sweep on the 4 newly discovered curved-wall c^ braking pins
//!   (to find whether they cap at ~140 or charge to -273 / -568 / unbounded!).
//! Experiment B: Ultra-dense 0.5-deg (90-unit) yaw scan on EVERY wall vertex on the final turn
//!   (x < -3000, y < -3000) right upstream of psscorner (-6819, -3821.2, -1542.79)!

use anyhow::Result;
use obrrt_core::buttons::{A_BUTTON, U_CBUTTONS};
use obrrt_core::layout::*;
use obrrt_core::read_state;
use rayon::prelude::*;
use sm64_binds::{GamePad, SM64Game};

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

fn eval(
    g: &mut SM64Game,
    sv: &sm64_binds::SaveState,
    pos: [f32; 3],
    yaw: i16,
    fv0: f32,
    max_f: u32,
) -> (u32, f32, [f32; 3], u32) {
    let _ = g.load_state(sv);
    set_mario_braking(g, pos, yaw, fv0);
    let mut mfv = fv0;
    let mut p_ref = pos;
    for f in 0..max_f {
        let _ = g.step_game(GamePad::new(A_BUTTON | U_CBUTTONS, 0, 0));
        let s = read_state(g, 0, false);
        if s.action != ACT_BRAKING {
            return (f, mfv, s.pos, s.action);
        }
        if f == 3 { p_ref = s.pos; }
        if f > 5 && (s.pos[0] - p_ref[0]).hypot(s.pos[2] - p_ref[2]) > 200.0 {
            return (f, mfv, s.pos, 0xDEAD);
        }
        if s.forward_vel.abs() > mfv.abs() { mfv = s.forward_vel; }
    }
    let s = read_state(g, 0, false);
    (max_f, mfv, s.pos, s.action)
}

fn main() -> Result<()> {
    let base_pads = read_m64_pads(
        "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_05a_pin_base.m64",
    )?;
    let game_gen = obrrt_core::version::generator_from_bytes(oss2::run::rom()?)?;
    let mut g0 = game_gen.create_game()?;
    for &p in &base_pads { g0.step_game(p)?; }
    let sv_base = g0.save_state();

    println!("=== EXPERIMENT A: EXACT 1-UNIT YAW SWEEP ON 4 CURVED-WALL SEAM PINS ===");
    let spots = [
        ("LowerTurn (-1910,-3097,-4090)", [-1910.5f32, -3097.5, -4090.7], -22965i16, 55.0f32),
        ("LowerU (1017,-2367,-5622)", [1017.4, -2367.0, -5622.2], -9102, 55.0),
        ("UpperU (-5128,4298,-4686)", [-5128.0, 4298.4, -4686.5], -23957, -55.0),
        ("UpperTurn2 (-5258,3301,1170)", [-5258.0, 3301.0, 1170.0], -10225, -55.0),
    ];

    for (name, pos, yaw0, fv0) in spots {
        let offs: Vec<i32> = (-250..=250).collect();
        let best = offs
            .par_iter()
            .map_init(
                || game_gen.create_game().expect("create_game"),
                |g, &off| {
                    let y = yaw0.wrapping_add(off as i16);
                    let (f, mfv, ep, ea) = eval(g, &sv_base, pos, y, fv0, 2000);
                    (mfv.abs(), y, f, mfv, ep, ea)
                },
            )
            .reduce(|| (0.0, 0, 0, 0.0, [0.0; 3], 0), |a, b| if b.0 > a.0 { b } else { a });
        println!(
            "  {name}: BEST yaw={} -> max_fv={:.2} ({}f) end_act={:#010x} end_pos=({:.1},{:.1},{:.1})",
            best.1, best.3, best.2, best.5, best.4[0], best.4[1], best.4[2]
        );
    }

    // Experiment B: Scan EVERY wall-adjacent steep point on the FINAL TURN (x < -3000, y < -3000)
    // at 0.5-deg (90-unit) yaw resolution!
    println!("\n=== EXPERIMENT B: ULTRA-DENSE 0.5-DEG SCAN OF FINAL TURN (x < -3000, y < -3000) ===");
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
    let mut floors = Vec::new();
    let mut walls = Vec::new();
    for (a, b, c) in tris {
        let (v0, v1, v2) = (verts[a], verts[b], verts[c]);
        let (ux, uy, uz) = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]);
        let (wx, wy, wz) = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]);
        let (nx, ny, nz) = (uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx);
        let len = (nx * nx + ny * ny + nz * nz).sqrt();
        if len < 1e-6 { continue; }
        let n = [nx / len, ny / len, nz / len];
        if n[1] > 0.5 { floors.push(([v0, v1, v2], n)); }
        else if n[1].abs() < 0.05 { walls.push(([v0, v1, v2], n)); }
    }
    let pt_in = |px: f32, pz: f32, v: &[[f32; 3]; 3]| {
        let s = |p1: (f32, f32), p2: [f32; 3], p3: [f32; 3]| (p1.0 - p3[0]) * (p2[2] - p3[2]) - (p2[0] - p3[0]) * (p1.1 - p3[2]);
        let (d1, d2, d3) = (s((px, pz), v[0], v[1]), s((px, pz), v[1], v[2]), s((px, pz), v[2], v[0]));
        !(((d1 < 0.0) || (d2 < 0.0) || (d3 < 0.0)) && ((d1 > 0.0) || (d2 > 0.0) || (d3 > 0.0)))
    };

    let mut ft_cands = std::collections::HashMap::new();
    for (v, n) in &walls {
        let y0 = v[0][1].min(v[1][1]).min(v[2][1]);
        let y1 = v[0][1].max(v[1][1]).max(v[2][1]);
        if y0 > -2800.0 || y1 < -4600.0 { continue; }
        for vi in v {
            if vi[0] > -2800.0 { continue; }
            for &r in &[24.0f32, 50.0f32] {
                let px = vi[0] + r * n[0];
                let pz = vi[2] + r * n[2];
                for (fv, fnrm) in &floors {
                    if (fnrm[0] * fnrm[0] + fnrm[2] * fnrm[2]).sqrt() < 0.06 { continue; }
                    if pt_in(px, pz, fv) {
                        let fy = fv[0][1] - (fnrm[0] * (px - fv[0][0]) + fnrm[2] * (pz - fv[0][2])) / fnrm[1];
                        if fy >= y0 - 60.0 && fy <= y1 + 60.0 && fy < -2800.0 {
                            ft_cands.entry(((px / 25.0).round() as i32, (pz / 25.0).round() as i32)).or_insert([px, fy, pz]);
                        }
                    }
                }
            }
        }
    }
    let ft_list: Vec<[f32; 3]> = ft_cands.into_values().collect();
    println!("Final-turn wall-adjacent spots: {}", ft_list.len());

    let ft_hits: Vec<(f32, [f32; 3], i16, f32, u32, u32, [f32; 3])> = ft_list
        .par_iter()
        .map_init(
            || game_gen.create_game().expect("create_game"),
            |g, &pos| {
                let mut best = (0.0f32, pos, 0i16, 0.0f32, 0u32, 0u32, pos);
                for k in 0..720 {
                    let yaw = (k * 91 - 32768) as i16;
                    for &fv0 in &[-55.0f32, 55.0f32] {
                        let (f, mfv, ep, ea) = eval(g, &sv_base, pos, yaw, fv0, 25);
                        if f >= 20 && ea == ACT_BRAKING && mfv.abs() > 56.5 {
                            // Refine & charge up to 1500f!
                            let (f2, mfv2, ep2, ea2) = eval(g, &sv_base, pos, yaw, fv0, 1500);
                            if mfv2.abs() > best.0 {
                                best = (mfv2.abs(), pos, yaw, mfv2, f2, ea2, ep2);
                            }
                        }
                    }
                }
                if best.0 > 70.0 { Some(best) } else { None }
            },
        )
        .flatten()
        .collect();

    println!("Final-turn hits (|max_fv| > 70): {}", ft_hits.len());
    for h in &ft_hits {
        println!(
            "  pos=({:7.1},{:7.1},{:7.1}) yaw={:6} max_fv={:7.2} ({:4}f) end_act={:#010x} end=({:7.1},{:7.1},{:7.1})",
            h.1[0], h.1[1], h.1[2], h.2, h.3, h.4, h.5, h.6[0], h.6[1], h.6[2]
        );
    }
    Ok(())
}

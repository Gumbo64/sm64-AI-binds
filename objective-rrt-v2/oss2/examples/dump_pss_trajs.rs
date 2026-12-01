use std::fs::File;
use std::io::{BufWriter, Write};
use anyhow::Result;
use obrrt_core::buttons::A_BUTTON;
use obrrt_core::layout::LEVEL_PSS;
use obrrt_core::read_state;
use obrrt_objectives::extra::tech::pssabc::{ACT_BUTT_SLIDE_AIR, PSS_BOX_POS};
use sm64_binds::{GamePad, SM64GameGenerator};

fn main() -> Result<()> {
    let dir = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_explore";
    let out_path = "/home/vscode/.gemini/antigravity-cli/brain/0be66a9c-c97a-4852-916f-af55a55e2201/scratch/pss_trajs.jsonl";

    let bin = std::fs::read(format!("{dir}/tree.bin"))?;
    let u32_at = |i: usize| u32::from_le_bytes(bin[i..i + 4].try_into().unwrap());
    let mut records: Vec<(i32, Vec<GamePad>)> = Vec::new();
    let mut i = 4;
    for _ in 0..u32_at(0) {
        let (parent, len) = (u32_at(i) as i32, u32_at(i + 4) as usize);
        let pads = bin[i + 8..i + 8 + 4 * len]
            .chunks(4)
            .map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8))
            .collect();
        records.push((parent, pads));
        i += 8 + 4 * len;
    }

    let text = std::fs::read_to_string(format!("{dir}/cells.jsonl"))?;
    let mut box_cells: Vec<(usize, usize, u64)> = Vec::new(); // (cell_id, node, frames)
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_u64().unwrap() as usize;
        let node = v["node"].as_u64().unwrap() as usize;
        let frames = v["frames"].as_u64().unwrap();
        let has_box_lens = v["key"]
            .as_array()
            .is_some_and(|arr| arr.iter().any(|k| k[0].as_u64() == Some(6)));
        if has_box_lens && frames > 22800 {
            box_cells.push((id, node, frames));
        }
    }
    box_cells.sort_by_key(|x| x.2);
    // Pick up to 24 evenly spaced trajectories reaching the box lens after frame 22800
    let mut chosen = Vec::new();
    if !box_cells.is_empty() {
        let step = (box_cells.len() / 24).max(1);
        for idx in (0..box_cells.len()).step_by(step).take(24) {
            chosen.push(box_cells[idx]);
        }
        if let Some(&last) = box_cells.last() {
            if chosen.last() != Some(&last) {
                chosen.push(last);
            }
        }
    }
    println!("Found {} late box-lens cells, replaying {} trajectories...", box_cells.len(), chosen.len());

    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    // Replay common prefix up to frame 22320 once!
    let mut out = BufWriter::new(File::create(out_path)?);
    let mut total_bounces = 0u32;
    let mut max_new_a = 0u32;
    let mut best_min_box = f32::INFINITY;
    let mut max_air_y_in_room = -10000.0f32;

    let mut prefix_save = None;
    let mut prefix_len = 0usize;

    for (cid, node_id, _frames) in chosen {
        let mut node = node_id as i32;
        let mut parts = Vec::new();
        while node >= 0 {
            parts.push(&records[node as usize].1);
            node = records[node as usize].0;
        }
        let path: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();

        let mut g = game_gen.create_game()?;
        let start_idx = if let Some(ref sv) = prefix_save {
            if path.len() >= prefix_len {
                g.load_state(sv)?;
                prefix_len
            } else {
                0
            }
        } else {
            let p_len = 22320.min(path.len());
            for &p in &path[..p_len] {
                g.step_game(p)?;
            }
            prefix_save = Some(g.save_state());
            prefix_len = p_len;
            p_len
        };

        let mut pts = Vec::new();
        let mut prev_a = true;
        let mut new_a = 0u32;
        let mut prev_act = 0u32;
        let mut prev_vy = 0.0f32;
        let mut bounces = 0u32;
        for (idx, &p) in path[start_idx..].iter().enumerate() {
            let f = start_idx + idx + 1;
            let a_now = (p.button & A_BUTTON) != 0;
            g.step_game(p)?;
            let st = read_state(&g, f as u32, false);
            if st.level as u32 == LEVEL_PSS {
                if f > 22325 && a_now && !prev_a {
                    new_a += 1;
                }
                let bounced = prev_act == ACT_BUTT_SLIDE_AIR
                    && st.action == ACT_BUTT_SLIDE_AIR
                    && prev_vy < -5.0
                    && st.vel[1] > 5.0;
                if bounced {
                    bounces += 1;
                    total_bounces += 1;
                }
                if st.pos[2] > 1000.0 && st.pos[1] < -2000.0 {
                    let d = st.dist(PSS_BOX_POS);
                    if d < best_min_box { best_min_box = d; }
                    if st.pos[2] > 3000.0 && st.pos[1] > max_air_y_in_room && st.pos[1] < -2500.0 {
                        max_air_y_in_room = st.pos[1];
                    }
                    pts.push(serde_json::json!([
                        f,
                        (st.pos[0] * 10.0).round() / 10.0,
                        (st.pos[1] * 10.0).round() / 10.0,
                        (st.pos[2] * 10.0).round() / 10.0,
                        (st.vel[1] * 10.0).round() / 10.0,
                        (st.forward_vel * 10.0).round() / 10.0,
                        st.action,
                        (st.floor_y * 10.0).round() / 10.0,
                        if bounced { 1 } else { 0 }
                    ]));
                }
                prev_act = st.action;
                prev_vy = st.vel[1];
            }
            prev_a = a_now;
        }
        if new_a > max_new_a { max_new_a = new_a; }
        if !pts.is_empty() {
            let rec = serde_json::json!({
                "cell": cid,
                "new_a": new_a,
                "bounces": bounces,
                "pts": pts
            });
            writeln!(out, "{}", rec)?;
        }
    }
    println!("Done! max_new_a={max_new_a} total_bounces={total_bounces} best_min_box={best_min_box:.1} max_room_y={max_air_y_in_room:.1}");
    Ok(())
}

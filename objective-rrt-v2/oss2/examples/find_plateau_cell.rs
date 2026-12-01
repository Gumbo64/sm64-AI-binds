use anyhow::Result;
use obrrt_core::read_state;
use sm64_binds::{GamePad, SM64GameGenerator};

fn main() -> Result<()> {
    let dir = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/pss_abc_hsg_explore";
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
    // Pick cells in Facet 5 (PSS_HsgPillarLens) with lowest speed bucket (k[1]==1 -> k[2] == 0 or 1)!
    let mut cands = Vec::new();
    for line in text.lines() {
        let v: serde_json::Value = serde_json::from_str(line)?;
        let id = v["id"].as_u64().unwrap() as usize;
        let node = v["node"].as_u64().unwrap() as usize;
        let frames = v["frames"].as_u64().unwrap();
        let mut spd_b = None;
        if let Some(arr) = v["key"].as_array() {
            for k in arr {
                if k[0].as_u64() == Some(5) && k[1].as_u64() == Some(1) {
                    spd_b = k[2].as_u64();
                }
            }
        }
        if let Some(sb) = spd_b {
            if sb <= 1 && frames > 22600 {
                cands.push((sb, frames, id, node));
            }
        }
    }
    cands.sort();
    println!("Found {} low-speed Facet-5 cells", cands.len());

    let game_gen = SM64GameGenerator::new(oss2::run::rom()?)?;
    for &(sb, frames, id, node_id) in cands.iter().take(25) {
        let mut node = node_id as i32;
        let mut parts = Vec::new();
        while node >= 0 {
            parts.push(&records[node as usize].1);
            node = records[node as usize].0;
        }
        let path: Vec<GamePad> = parts.into_iter().rev().flatten().copied().collect();
        let mut g = game_gen.create_game()?;
        for &p in &path {
            g.step_game(p)?;
        }
        let st = read_state(&g, path.len() as u32, false);
        if (1450.0..2300.0).contains(&st.pos[0]) && (-1520.0..-1460.0).contains(&st.pos[1]) {
            println!(
                "  MATCH cell={id} f={frames} sb={sb} pos=({:.1},{:.1},{:.1}) fv={:.1} yaw={} act={:#010x} ctrl={}",
                st.pos[0], st.pos[1], st.pos[2], st.forward_vel, st.yaw, st.action, st.controllable()
            );
        }
    }
    Ok(())
}

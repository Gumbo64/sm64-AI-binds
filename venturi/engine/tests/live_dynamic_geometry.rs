//! Controller-only US replay. Run all native collision calls on a disposable copy.
use obrrt_core::{geo::*, read_state, version};
use sm64_binds::{SM64Game, SM64GameGenerator};

fn leb(bytes: &[u8], p: &mut usize) -> usize {
    let x = bytes[*p] as usize;
    *p += 1;
    if x < 128 {
        x
    } else {
        (x & 127) + 128 * leb(bytes, p)
    }
}

// US headless sm64-binds 2.4.0, from the surface_collision.o linker map.
// Export the existing functions without changing any code or data section.
fn oracle_wasm(mut wasm: Vec<u8>) -> Vec<u8> {
    let mut p = 8;
    loop {
        let id = leb(&wasm, &mut p);
        let start = p;
        let len = leb(&wasm, &mut p);
        let end = p + len;
        if id == 7 {
            let mut exports = wasm[p..end].to_vec();
            assert_eq!(exports[0], 13);
            exports[0] += 3;
            for (name, index) in [("walls", 233u8), ("ceil", 234), ("floor", 236)] {
                exports.push(name.len() as u8);
                exports.extend(name.as_bytes());
                exports.extend([0, index, 1]);
            }
            let n = exports.len();
            assert!((128..16384).contains(&n));
            wasm.splice(
                start..end,
                [(n as u8) | 128, (n >> 7) as u8].into_iter().chain(exports),
            );
            return wasm;
        }
        p = end;
    }
}
#[test]
fn live_partitions_and_checkerboard_motion() -> anyhow::Result<()> {
    let root = std::env::var("VENTURI_INVERSE_ASSETS")
        .unwrap_or_else(|_| "/workspaces/sm64-combined".into());
    let root = format!("{root}/sm64-AI-binds");
    version::set(version::Version::Us);
    let wasm =
        SM64GameGenerator::rom_to_wasm_bytes(std::fs::read(format!("{root}/baserom.us.z64"))?);
    let generator = SM64GameGenerator::from_wasm(oracle_wasm(wasm))?;
    let mut game = generator.create_game()?;
    let pads = venturi::util::load_m64(&format!("{root}/venturi/ref/tas/full-120star-2026-U.m64"))?;
    let mut oracle = generator.create_game()?;
    let mut previous = std::collections::HashMap::new();
    let mut compared = 0;
    let mut coverage = [[0; 3]; 2];
    for (i, &pad) in pads[..16400].iter().enumerate() {
        game.step_game(pad)?;
        let f = i + 1;
        if ![2250, 2300, 2350, 2351, 16100, 16250, 16400].contains(&f) {
            continue;
        }
        let st = read_state(&game, f as u32, true);
        assert_eq!(st.zone(), (if f < 3000 { 18 } else { 24 }, 1));
        oracle.copy_from(&game)?;
        let faces = game.with_memory(|m| live_faces_in_aabb(m, [-8191.; 3], [8191.; 3]));
        let hits = &mut coverage[usize::from(f > 3000)];
        // Only the disposable copy receives a C output buffer and query counters.
        let (store, instance, _) = oracle.wasm_parts();
        let buf = instance
            .exports
            .get_typed_function::<i32, i32>(store, "malloc")?
            .call(store, 40)?;
        assert_ne!(buf, 0);
        for face in faces
            .iter()
            .filter(|f| f.source != SurfaceSource::Static)
            .chain(
                faces
                    .iter()
                    .filter(|f| f.source == SurfaceSource::Static)
                    .step_by(17),
            )
        {
            let center = std::array::from_fn(|j| face.tri.v.iter().map(|p| p[j]).sum::<f32>() / 3.);
            check(&game, &mut oracle, buf, center, hits)?;
            let [x, y, z] = center;
            check(&game, &mut oracle, buf, [x + 65536., y, z], hits)?;
            check(&game, &mut oracle, buf, face.tri.v[0], hits)?;
        }
        check(&game, &mut oracle, buf, st.pos, hits)?;
        if f == 2350 || f == 2351 {
            for o in st
                .objects()
                .iter()
                .filter(|o| o.bhv_name() == "bhvCheckerboardPlatformSub")
            {
                let mesh = game.with_memory(|m| live_surfaces_for_object(m, o.slot as usize));
                if mesh.is_empty() {
                    continue;
                }
                if f == 2350 {
                    previous.insert(o.slot, (o.pos, mesh));
                    continue;
                }
                let (before, old) = previous.get(&o.slot).unwrap();
                let dy = o.pos[1] - before[1];
                assert_eq!(dy.abs(), 10.);
                let model = DynKinematicModel::Linear1D {
                    axis: [0., 1., 0.],
                    min_offset: -10.,
                    max_offset: 10.,
                };
                let predicted = transform_faces(
                    old,
                    RigidPose::IDENTITY,
                    model.pose(Phase::Offset(dy)).unwrap(),
                );
                assert_eq!(predicted.len(), mesh.len());
                for p in predicted {
                    let actual = mesh
                        .iter()
                        .find(|a| {
                            a.tri
                                .v
                                .iter()
                                .flatten()
                                .zip(p.tri.v.iter().flatten())
                                .all(|(x, y)| (x - y).abs() < 0.5)
                        })
                        .expect("translated checkerboard triangle");
                    assert_eq!(actual.source, p.source);
                    assert_eq!(actual.tri.n, p.tri.n);
                    assert_eq!(actual.origin_offset, p.origin_offset);
                    assert_eq!((actual.lower_y, actual.upper_y), (p.lower_y, p.upper_y));
                    compared += 1;
                }
            }
        }
    }
    assert_eq!(compared, 36);
    assert!(coverage.iter().flatten().all(|&n| n > 0), "{coverage:?}");
    println!("dynamic floor, ceiling and wall hits {coverage:?}, translated triangles {compared}");
    Ok(())
}

fn check(
    game: &SM64Game,
    oracle: &mut SM64Game,
    buf: i32,
    [x, y, z]: [f32; 3],
    hits: &mut [usize; 3],
) -> anyhow::Result<()> {
    let (store, instance, memory) = oracle.wasm_parts();
    let ex = &instance.exports;
    for (i, name) in ["floor", "ceil"].into_iter().enumerate() {
        let h = ex
            .get_typed_function::<(f32, f32, f32, i32), f32>(store, name)?
            .call(store, x, y, z, buf)?;
        let addr = word(&memory.view(store), buf as u64)?;
        let result = game.with_memory(|m| {
            if i == 0 {
                find_floor_live(m, x, y, z)
            } else {
                find_ceil_live(m, x, y, z)
            }
        });
        assert_eq!(
            result.map(|v| (v.hit.addr, v.hit.y)),
            (addr != 0).then_some((addr, h)),
            "{name} {x} {y} {z}"
        );
        if result.is_some_and(|v| v.source != SurfaceSource::Static) {
            hits[i] += 1;
        }
    }
    for (offset, radius) in [(0., 50.), (60., 24.), (30., 250.)] {
        let data = [x, y, z, offset, radius].map(f32::to_le_bytes).concat();
        memory.view(store).write(buf as u64, &data)?;
        let count = ex
            .get_typed_function::<i32, i32>(store, "walls")?
            .call(store, buf)?;
        let result = game.with_memory(|m| find_walls_live(m, [x, y, z], offset, radius));
        assert_eq!(
            result.count, count as usize,
            "wall count at {x} {y} {z}, offset {offset}, radius {radius}"
        );
        let view = memory.view(store);
        assert_eq!(
            result.walls.iter().flatten().count(),
            (word(&view, buf as u64 + 20)? >> 16) as usize
        );
        for i in 0..3 {
            assert_eq!(
                result.pos[i].to_bits(),
                word(&view, buf as u64 + 4 * i as u64)?
            );
        }
        for (i, w) in result.walls.iter().flatten().enumerate() {
            assert_eq!(w.addr, word(&view, buf as u64 + 24 + 4 * i as u64)?);
            if w.source != SurfaceSource::Static {
                hits[2] += 1
            }
        }
    }
    Ok(())
}
fn word(view: &sm64_binds::wasmer::MemoryView<'_>, addr: u64) -> anyhow::Result<u32> {
    let mut bytes = [0; 4];
    view.read(addr, &mut bytes)?;
    Ok(u32::from_le_bytes(bytes))
}

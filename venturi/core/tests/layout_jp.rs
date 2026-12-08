//! The JP memory layout (core/src/layout/jp.rs): boot the JP ROM, warp into
//! BoB, read Mario and the object pool.

mod common;

#[test]
fn jp_layout_reads_bob() {
    common::boot_into_bob(obrrt_core::Version::Jp);
}

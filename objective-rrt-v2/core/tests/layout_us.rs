//! The US memory layout: boot, warp into BoB, read Mario and the object pool.

mod common;

#[test]
fn us_layout_reads_bob() {
    common::boot_into_bob(obrrt_core::Version::Us);
}

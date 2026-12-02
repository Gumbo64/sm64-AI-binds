//! The policy reader's named globals on US (sense/fields.tsv) against core's
//! layout reads (tests/common). Skipped without baserom.us.z64.

mod common;

#[test]
fn us_reader_globals_match_core() {
    common::reader_globals_match_core(obrrt_core::Version::Us);
}

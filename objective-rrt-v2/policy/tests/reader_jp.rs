//! The policy reader's named globals on JP (sense/fields_jp.tsv) against
//! core's layout reads (tests/common). Skipped without baserom.jp.z64.

mod common;

#[test]
fn jp_reader_globals_match_core() {
    common::reader_globals_match_core(obrrt_core::Version::Jp);
}

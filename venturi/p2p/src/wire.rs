//! What goes over the network.
//!
//! - Gossip (topic per `--topic`): a signed [`Announce`] of one fresh replay,
//!   with the author's address so anyone can dial them. Light sampling only.
//! - Direct requests on [`ALPN`], one bi stream each: [`Req::Feed`], a
//!   peer's newer signed announces (its own replays and the others' replays it
//!   relays) plus its best peers. Polling it is the "tune in" knob.
//! - Replays are iroh-blobs (`iroh_blobs::ALPN`), fetched from their author or
//!   from any peer that relayed them.
//!
//! A replay is its pads as `.m64` frames (4 bytes, big-endian buttons then
//! stick x, y), lz4-compressed; its hash is the BLAKE3 of the compressed bytes
//! (the iroh-blobs hash), so it is checked on arrival whoever served it.

use anyhow::{Context, Result, bail, ensure};
use iroh::{EndpointAddr, PublicKey, SecretKey, Signature};
use serde::{Deserialize, Serialize};
use sm64_binds::GamePad;

pub const ALPN: &[u8] = b"venturi-p2p/3";

/// What an [`Entry`] is. Only `NEW` claims to be news (and is scored as such).
pub const KIND_NEW: u8 = 0;
/// A peer's periodic refresh: its fastest replay to one stage, sent again and
/// again in rotation whether or not anything changed. Not scored.
pub const KIND_REFRESH: u8 = 1;
/// In a [`Resp::Best`]: the fastest replay that completes the atlas's goal.
pub const KIND_COMPLETION: u8 = 2;
/// In a [`Resp::Best`]: the furthest replay (the ranking `--export-m64` uses).
pub const KIND_FRONTIER: u8 = 3;
pub type Hash = [u8; 32];
/// Hard cap on a serialized signed [`Announce`] (gossip or feed item).
pub const MAX_ANNOUNCE_BYTES: usize = 4096;
/// Hard cap on the number of transport addresses in an announced [`EndpointAddr`].
pub const MAX_ENDPOINT_ADDRS: usize = 16;

/// One published replay.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Default)]
pub struct Entry {
    /// The author's sequence number (increasing).
    pub seq: u64,
    /// BLAKE3 of the compressed replay.
    pub hash: Hash,
    pub frames: u32,
    /// The author's own estimate of what it is worth (see `bridge`); only a
    /// hint for ordering, never trusted for scoring.
    pub novelty: f32,
    /// The zone (level * 256 + area) the replay ends in, and the frame it
    /// entered that zone: a peer that got there another way can play just
    /// the part from there on (see `bridge::ingest_pads`).
    pub zone: u32,
    pub entry_at: u32,
    /// `KIND_*`.
    pub kind: u8,
    /// A hint, never trusted. Best entries: how far the replay is
    /// (`Archive::progress_rank`). Refreshes: the atlas group it is the fastest to.
    pub rank: u64,
}

#[derive(Serialize, Deserialize, Debug)]
pub struct Announce {
    pub addr: EndpointAddr,
    pub entry: Entry,
    /// Gossip drops repeats of the same bytes.
    pub nonce: u64,
}

#[derive(Serialize, Deserialize, Debug)]
pub enum Req {
    /// Up to `max` of the server's announces after its position `since`,
    /// newest last.
    Feed { since: u64, max: u32 },
    /// The server's best completion and furthest replay (once per connection).
    Best,
}

#[derive(Serialize, Deserialize, Debug)]
pub enum Resp {
    /// `items`: signed announces (see [`sign`]), the server's own and those it
    /// relays (it holds those replays too). `next`: the `since` to ask for next.
    /// `refer`: the server's best peers (peer exchange).
    Feed { items: Vec<Vec<u8>>, next: u64, refer: Vec<EndpointAddr> },
    /// Signed announces (see [`sign`]; the author's own signature if the server
    /// is passing on a replay it played), `KIND_COMPLETION` and `KIND_FRONTIER`.
    Best { completion: Option<Vec<u8>>, frontier: Option<Vec<u8>> },
    /// Best is off, or asked too often.
    Unavailable,
}

#[derive(Serialize, Deserialize)]
struct Signed {
    from: PublicKey,
    data: Vec<u8>,
    sig: Vec<u8>,
}

pub fn sign(key: &SecretKey, a: &Announce) -> Result<Vec<u8>> {
    let data = postcard::to_stdvec(a)?;
    let sig = key.sign(&data).to_bytes().to_vec();
    Ok(postcard::to_stdvec(&Signed { from: key.public(), data, sig })?)
}

/// The announce and its author, if the signature holds and the author is the
/// announced address.
pub fn verify(bytes: &[u8]) -> Result<(PublicKey, Announce)> {
    ensure!(bytes.len() <= MAX_ANNOUNCE_BYTES, "announce too large: {} bytes", bytes.len());
    let (s, rest): (Signed, _) = postcard::take_from_bytes(bytes)?;
    ensure!(rest.is_empty(), "trailing bytes in signed announce");
    let sig: [u8; Signature::LENGTH] = s.sig.as_slice().try_into().context("signature length")?;
    s.from.verify(&s.data, &Signature::from_bytes(&sig))?;
    let (a, rest): (Announce, _) = postcard::take_from_bytes(&s.data)?;
    ensure!(rest.is_empty(), "trailing bytes in announce");
    ensure!(a.addr.id == s.from, "announce for another endpoint");
    ensure!(a.addr.addrs.len() <= MAX_ENDPOINT_ADDRS, "too many endpoint addresses: {}", a.addr.addrs.len());
    Ok((s.from, a))
}

pub fn frames_bytes(pads: &[GamePad]) -> Vec<u8> {
    pads.iter().flat_map(|p| {
        let b = p.button.to_be_bytes();
        [b[0], b[1], p.stick_x as u8, p.stick_y as u8]
    }).collect()
}

/// (hash, compressed) of a replay.
pub fn pack(pads: &[GamePad]) -> (Hash, Vec<u8>) {
    let z = lz4_flex::compress_prepend_size(&frames_bytes(pads));
    (*blake3::hash(&z).as_bytes(), z)
}

/// The most bytes a compressed replay of `frames` frames can take (lz4's
/// worst case plus the size prefix).
pub fn max_packed(frames: u32) -> u64 {
    let raw = frames as u64 * 4;
    raw + raw / 255 + 16 + 4
}

/// The pads of a compressed replay, if it is `hash` and at most `max_frames` long.
pub fn unpack(hash: &Hash, z: &[u8], max_frames: u32) -> Result<Vec<GamePad>> {
    ensure!(z.len() >= 4, "short replay");
    ensure!(blake3::hash(z).as_bytes() == hash, "hash mismatch");
    let n = u32::from_le_bytes(z[..4].try_into().unwrap());
    if n == 0 || n % 4 != 0 || n / 4 > max_frames {
        bail!("replay of {} bytes (limit {max_frames} frames)", n);
    }
    let raw = lz4_flex::decompress_size_prepended(z)?;
    ensure!(raw.len() == n as usize && raw.len() % 4 == 0, "replay decompressed to {} bytes (header {n})", raw.len());
    Ok(raw.chunks_exact(4).map(|c| GamePad::new(u16::from_be_bytes([c[0], c[1]]), c[2] as i8, c[3] as i8)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::TransportAddr;
    use std::net::{IpAddr, Ipv4Addr, SocketAddr};

    #[test]
    fn replay_round_trip_and_tamper() {
        let pads: Vec<GamePad> = (0..500).map(|i| GamePad::new(i as u16 * 7, (i % 120) as i8, (i * 3) as i8)).collect();
        let (h, z) = pack(&pads);
        assert_eq!(unpack(&h, &z, 500).unwrap(), pads);
        assert!(unpack(&h, &z, 499).is_err(), "over the frame limit");
        let (h2, _) = pack(&pads[1..]);
        assert!(unpack(&h2, &z, 500).is_err(), "served under another hash");
    }

    #[test]
    fn announce_signature() {
        let k = SecretKey::generate();
        let a = Announce { addr: EndpointAddr::new(k.public()), entry: Entry { seq: 3, hash: [1; 32], frames: 9, novelty: 1.0, ..Default::default() }, nonce: 5 };
        let b = sign(&k, &a).unwrap();
        assert!(b.len() < 256, "typical signed announce was {} bytes", b.len());
        let (from, got) = verify(&b).unwrap();
        assert_eq!((from, got.entry), (k.public(), a.entry.clone()));
        // Someone else's key, announcing k's address: rejected.
        let other = SecretKey::generate();
        assert!(verify(&sign(&other, &a).unwrap()).is_err());
        let mut bad = b.clone();
        let n = bad.len();
        bad[n - 70] ^= 1;
        assert!(verify(&bad).is_err());
    }

    #[test]
    fn announce_rejects_oversized_trailing_and_many_addrs() {
        let k = SecretKey::generate();
        let entry = Entry { seq: 1, hash: [2; 32], frames: 100, novelty: 1.0, ..Default::default() };

        // 16 addresses fits comfortably inside MAX_ANNOUNCE_BYTES and verifies cleanly.
        let mut addr16 = EndpointAddr::new(k.public());
        for i in 0..MAX_ENDPOINT_ADDRS as u16 {
            addr16.addrs.insert(TransportAddr::Ip(SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), 10_000 + i)));
        }
        let ok16 = sign(&k, &Announce { addr: addr16.clone(), entry: entry.clone(), nonce: 1 }).unwrap();
        assert!(ok16.len() <= MAX_ANNOUNCE_BYTES);
        assert!(verify(&ok16).is_ok());

        // 17 addresses is rejected.
        let mut addr17 = addr16;
        addr17.addrs.insert(TransportAddr::Ip(SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), 20_000)));
        let bad17 = sign(&k, &Announce { addr: addr17, entry: entry.clone(), nonce: 2 }).unwrap();
        assert!(verify(&bad17).is_err(), "more than MAX_ENDPOINT_ADDRS must be rejected");

        // Outer trailing bytes are rejected.
        let mut outer_trailing = ok16.clone();
        outer_trailing.push(0);
        assert!(verify(&outer_trailing).is_err(), "outer trailing bytes must be rejected");

        // Inner trailing bytes (even validly signed) are rejected.
        let a = Announce { addr: EndpointAddr::new(k.public()), entry, nonce: 3 };
        let mut data = postcard::to_stdvec(&a).unwrap();
        data.push(0xAA);
        let sig = k.sign(&data).to_bytes().to_vec();
        let inner_trailing = postcard::to_stdvec(&Signed { from: k.public(), data, sig }).unwrap();
        assert!(verify(&inner_trailing).is_err(), "inner trailing bytes must be rejected");

        // Oversized payload is rejected before decoding.
        let oversized = vec![0u8; MAX_ANNOUNCE_BYTES + 1];
        assert!(verify(&oversized).is_err(), "oversized announce must be rejected");
    }
}

//! A node with a fixed key keeps its endpoint id across restarts, and a
//! ticket made before the restart still gets a peer to it.

use std::time::Duration;

use anyhow::Result;
use venturi_p2p::bridge::{Publish, Round};
use venturi_p2p::keyfile;
use venturi_p2p::node::{self, Config, Node};
use sm64_binds::GamePad;
use tokio::time::timeout;

fn cfg(key: Option<iroh::SecretKey>, port: u16, join: Vec<iroh::EndpointAddr>) -> Config {
    let mut c = Config { local: true, port, join, verbose: false, topic: "identity-test".into(), status_every: Duration::from_secs(3600), ..Default::default() };
    if let Some(k) = key {
        c.key = k;
    }
    c
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn restart_keeps_endpoint_id_and_old_ticket_works() -> Result<()> {
    let dir = std::env::temp_dir().join(format!("venturi-identity-{}", std::process::id()));
    std::fs::create_dir_all(&dir)?;
    let keyf = dir.join("seed.key");
    // A free port to keep across the restart (local tickets carry addresses).
    let port = std::net::UdpSocket::bind("0.0.0.0:0")?.local_addr()?.port();

    let (a1, _e1) = Node::start(cfg(Some(keyfile::load_or_create(&keyf)?), port, vec![])).await?;
    let (id1, ticket1) = (a1.addr.id, node::ticket(&a1.addr));
    a1.shutdown().await?;

    let (a2, ea2) = Node::start(cfg(Some(keyfile::load_or_create(&keyf)?), port, vec![])).await?;
    assert_eq!(a2.addr.id, id1, "same EndpointId after restart");
    assert_eq!(node::parse_ticket(&ticket1)?.id, a2.addr.id);
    // The stable form of the ticket keeps the id too, and a bare id parses.
    assert_eq!(node::parse_ticket(&node::stable_ticket(&a2.addr))?.id, id1);
    assert_eq!(node::parse_ticket(&id1.to_string())?.id, id1);

    let pads: Vec<GamePad> = (0..200).map(|i| GamePad::new(i as u16, (i % 50) as i8, 0)).collect();
    ea2.out.send(Round { refresh: None, reannounce: false, batch: vec![Publish { pads: pads.clone(), novelty: 1.0, zone: 0, entry_at: 0 }], own_gain: 0.0, own_frames: 0 })?;
    // A newcomer using the ticket from before the restart.
    let (_b, mut eb) = Node::start(cfg(None, 0, vec![node::parse_ticket(&ticket1)?])).await?;
    let r = timeout(Duration::from_secs(30), eb.rx.recv()).await?.expect("fetched from the restarted seed");
    assert_eq!((r.from, &r.pads), (id1, &pads));
    std::fs::remove_dir_all(&dir)?;
    Ok(())
}

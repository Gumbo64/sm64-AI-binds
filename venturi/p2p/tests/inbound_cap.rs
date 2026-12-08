//! Inbound connections beyond `Config::max_inbound` are closed after the handshake.

use std::time::Duration;

use anyhow::Result;
use venturi_p2p::node::{Config, Node};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn inbound_connections_are_capped() -> Result<()> {
    let cfg = Config { local: true, max_inbound: 2, verbose: false, topic: "cap-test".into(), status_every: Duration::from_secs(3600), ..Default::default() };
    let (a, _ea) = Node::start(cfg).await?;
    let mut held = Vec::new();
    for _ in 0..4 {
        let ep = iroh::Endpoint::builder(iroh::endpoint::presets::Minimal).relay_mode(iroh::RelayMode::Disabled).bind().await?;
        if let Ok(c) = ep.connect(a.addr.clone(), venturi_p2p::wire::ALPN).await {
            held.push((ep, c));
        }
    }
    tokio::time::sleep(Duration::from_secs(2)).await;
    let open = held.iter().filter(|(_, c)| c.close_reason().is_none()).count();
    assert_eq!(open, 2, "exactly the cap stays open");
    // A slot frees up when one closes.
    let (ep, c) = held.iter().find(|(_, c)| c.close_reason().is_none()).unwrap();
    c.close(0u32.into(), b"bye");
    tokio::time::sleep(Duration::from_millis(500)).await;
    let c2 = ep.connect(a.addr.clone(), venturi_p2p::wire::ALPN).await?;
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert!(c2.close_reason().is_none(), "a freed slot is usable again");
    Ok(())
}

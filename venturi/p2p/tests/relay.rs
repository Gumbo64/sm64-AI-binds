//! Fan-out without the emulator: a replay that helped B is relayed by B, so a
//! peer that knows only B still gets it after its author has gone, credited
//! to the author.

use std::time::Duration;

use anyhow::Result;
use iroh::EndpointAddr;
use venturi_p2p::bridge::{Feedback, Publish, Round};
use venturi_p2p::node::{Config, Node};
use venturi_p2p::score::Delta;
use sm64_binds::GamePad;
use tokio::time::timeout;

fn cfg(join: Vec<EndpointAddr>) -> Config {
    Config { local: true, join, verbose: false, topic: "relay-test".into(), status_every: Duration::from_secs(3600), ..Default::default() }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn relayed_replays_outlive_their_author() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    let pads: Vec<GamePad> = (0..300).map(|i| GamePad::new(i as u16, (i % 50) as i8, -((i % 60) as i8))).collect();
    ea.out.send(Round { refresh: None, reannounce: false, batch: vec![Publish { pads: pads.clone(), novelty: 1.0, zone: 0, entry_at: 0 }], own_gain: 0.0, own_frames: 0 })?;

    let r = timeout(Duration::from_secs(30), eb.rx.recv()).await?.expect("B fetched");
    assert_eq!((r.from, &r.pads), (a.addr.id, &pads));
    // It reached a stage for B: worth relaying.
    let delta = Delta { reached: 1, ..Default::default() };
    eb.fb.send(Feedback { from: r.from, hash: r.hash, delta, frames: 300, groups: vec![1], slice: false, class: venturi_p2p::bridge::Class::Feed })?;
    timeout(Duration::from_secs(10), async {
        while b.stats().relayed == 0 {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    })
    .await?;
    let a_id = a.addr.id;
    a.shutdown().await?;

    let (c, mut ec) = Node::start(cfg(vec![b.addr.clone()])).await?;
    let r = timeout(Duration::from_secs(30), ec.rx.recv()).await?.expect("C fetched from B");
    assert_eq!((r.from, &r.pads), (a_id, &pads), "credited to its author");
    assert_eq!(c.stats().via_relay, 1);
    Ok(())
}

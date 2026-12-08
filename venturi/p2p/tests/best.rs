//! Best and refresh without the emulator: the node side of the protocol with
//! the test standing in for the search (it hands over replays and gives the
//! feedback the bridge would).

use std::time::Duration;

use anyhow::Result;
use iroh::EndpointAddr;
use venturi_p2p::bridge::{BestOffer, Class, Feedback, Inbound, Publish, Round};
use venturi_p2p::node::{Config, Ends, Node};
use venturi_p2p::score::Delta;
use venturi_p2p::wire::{KIND_COMPLETION, KIND_FRONTIER};
use sm64_binds::GamePad;
use tokio::time::{sleep, timeout};

fn cfg(join: Vec<EndpointAddr>) -> Config {
    Config {
        local: true,
        join,
        verbose: false,
        topic: "best-test".into(),
        status_every: Duration::from_secs(3600),
        refresh_every: Duration::from_secs(1),
        ..Default::default()
    }
}

fn pads(n: usize, seed: u16) -> Vec<GamePad> {
    (0..n).map(|i| GamePad::new(seed.wrapping_add(i as u16), (i % 50) as i8, -((i % 60) as i8))).collect()
}

fn best(kind: u8, pads: Vec<GamePad>, rank: u64) -> BestOffer {
    BestOffer { kind, pads, zone: 0, entry_at: 0, rank, origin: None }
}

async fn until(what: &str, f: impl Fn() -> bool) {
    timeout(Duration::from_secs(30), async {
        while !f() {
            sleep(Duration::from_millis(50)).await;
        }
    })
    .await
    .unwrap_or_else(|_| panic!("timed out: {what}"));
}

async fn side(e: &mut Ends) -> Inbound {
    timeout(Duration::from_secs(30), e.side.recv()).await.expect("a best/refresh replay").expect("channel open")
}

fn played(e: &Ends, i: &Inbound, frames: u64, delta: Delta) {
    e.fb.send(Feedback { from: i.from, hash: i.hash, delta, frames, groups: vec![], slice: false, class: i.class }).unwrap();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_fresh_peer_gets_a_loaded_best_that_was_never_in_the_feed_and_it_outlives_its_author() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    let run = pads(2000, 7);
    ea.best.send(best(KIND_COMPLETION, run.clone(), 10))?;
    until("A's slot", || a.stats().slots_built == 1).await;
    assert_eq!(a.stats().published, 0, "never published: a loaded run is not news in the feed");

    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    let r = side(&mut eb).await;
    assert_eq!((r.class, r.from, &r.pads), (Class::Best, a.addr.id, &run));
    assert_eq!(a.stats().published, 0);
    // B plays it; it gave B a lot. B then holds the same replay as its own best: served under A's signature.
    played(&eb, &r, 2000, Delta { added: 50.0, added_raw: 50, ..Default::default() });
    until("B's best-played count", || b.stats().best_played == 1).await;
    eb.best.send(BestOffer { origin: Some(r.hash), ..best(KIND_COMPLETION, run.clone(), 10) })?;
    until("B's slot", || b.stats().slots_built == 1).await;

    let a_id = a.addr.id;
    a.shutdown().await?;
    let (c, mut ec) = Node::start(cfg(vec![b.addr.clone()])).await?;
    let r = side(&mut ec).await;
    assert_eq!((r.class, r.from, &r.pads), (Class::Best, a_id, &run), "credited to A, the author, not to B");
    assert_eq!(c.stats().best_fetched, 1);
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_lying_peer_costs_a_bounded_amount_and_is_tuned_out() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    // Claims the furthest run there is; the replay is 120000 frames of nothing.
    let junk = vec![GamePad::new(0, 0, 0); 120_000];
    ea.best.send(best(KIND_FRONTIER, junk.clone(), u64::MAX >> 4))?;
    until("A's slot", || a.stats().slots_built == 1).await;
    // An honest peer that gave B something: the bar a liar falls short of.
    let (g, eg) = Node::start(cfg(vec![])).await?;
    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone(), g.addr.clone()])).await?;
    eg.out.send(Round { refresh: None, reannounce: false, batch: vec![Publish { pads: pads(600, 21), novelty: 3.0, zone: 0, entry_at: 0 }], own_gain: 0.0, own_frames: 0 })?;
    let good = timeout(Duration::from_secs(30), eb.rx.recv()).await?.expect("G's replay");
    assert_eq!(good.from, g.addr.id);
    eb.fb.send(Feedback { from: good.from, hash: good.hash, delta: Delta { added: 100.0, added_raw: 100, ..Default::default() }, frames: 6000, groups: vec![1], slice: false, class: Class::Feed })?;
    let r = side(&mut eb).await;
    assert_eq!(r.pads.len(), 120_000);
    played(&eb, &r, 120_000, Delta::default());
    until("scored", || b.stats().best_played == 1).await;
    let (_, tuned_out, _) = b.peer_state(&a.addr.id).unwrap();
    assert!(tuned_out, "120000 frames for nothing");
    assert_eq!(b.stats().best_fetched, 1);
    // A lies again with another replay: nothing more is fetched (asked once per connection; tuned out anyway).
    ea.best.send(best(KIND_FRONTIER, vec![GamePad::new(1, 1, 1); 90_000], u64::MAX >> 4))?;
    sleep(Duration::from_secs(3)).await;
    assert!(eb.side.try_recv().is_err());
    assert_eq!(b.stats().best_fetched, 1);
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn no_best_neither_asks_nor_serves() -> Result<()> {
    let off = |join| Config { best: false, ..cfg(join) };
    let (a, ea) = Node::start(off(vec![])).await?;
    ea.best.send(best(KIND_COMPLETION, pads(500, 1), 1))?;
    // B has best on: it asks, and A does not serve.
    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    sleep(Duration::from_secs(4)).await;
    assert!(eb.side.try_recv().is_err());
    assert_eq!((b.stats().best_asked, b.stats().best_fetched, a.stats().best_served), (0, 0, 0));
    // Both off: nobody asks.
    let (c, _ec) = Node::start(off(vec![a.addr.clone()])).await?;
    sleep(Duration::from_secs(2)).await;
    assert_eq!((c.stats().best_asked, a.stats().best_asked), (0, 0));
    // And a peer with best on, that has something: A (off) does not ask it either.
    let (d, ed) = Node::start(cfg(vec![])).await?;
    ed.best.send(best(KIND_COMPLETION, pads(500, 2), 1))?;
    until("D's slot", || d.stats().slots_built == 1).await;
    let (a2, mut ea2) = Node::start(off(vec![d.addr.clone()])).await?;
    sleep(Duration::from_secs(3)).await;
    assert!(ea2.side.try_recv().is_err());
    assert_eq!((a2.stats().best_asked, d.stats().best_served), (0, 0));
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_record_over_the_probation_limit_from_an_unproven_peer_arrives_through_best() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    // The route's record: 30000 frames, longer than the 20000 an unproven peer may send in the feed.
    let long = pads(30_000, 3);
    ea.out.send(Round { refresh: None, reannounce: false, batch: vec![Publish { pads: long.clone(), novelty: 5.0, zone: 0, entry_at: 0 }], own_gain: 0.0, own_frames: 0 })?;
    let r = side(&mut eb).await;
    assert_eq!((r.class, r.from, &r.pads), (Class::Best, a.addr.id, &long));
    assert!(b.stats().best_over_probation >= 1);
    assert!(eb.rx.try_recv().is_err(), "not also through the feed path");
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn refreshes_do_not_displace_the_batch_and_never_score() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    let (b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    let (p1, p2, r1) = (pads(400, 11), pads(500, 12), pads(600, 13));
    let batch = vec![Publish { pads: p1.clone(), novelty: 3.0, zone: 0, entry_at: 0 }, Publish { pads: p2.clone(), novelty: 2.0, zone: 0, entry_at: 0 }];
    ea.out.send(Round { refresh: Some(Publish { pads: r1.clone(), novelty: 0.0, zone: 0, entry_at: 0 }), reannounce: false, batch, own_gain: 0.0, own_frames: 0 })?;
    let mut got = Vec::new();
    for _ in 0..2 {
        let r = timeout(Duration::from_secs(30), eb.rx.recv()).await?.expect("batch replay");
        assert_eq!(r.class, Class::Feed);
        got.push(r.pads.clone());
        eb.fb.send(Feedback { from: r.from, hash: r.hash, delta: Delta { added: 10.0, added_raw: 10, ..Default::default() }, frames: 400, groups: vec![1], slice: false, class: Class::Feed })?;
    }
    got.sort_by_key(|p| p.len());
    assert_eq!(got, vec![p1, p2], "the whole batch arrives, refresh or not");
    let rf = side(&mut eb).await;
    assert_eq!((rf.class, &rf.pads), (Class::Refresh, &r1));
    until("batch scored", || b.stats().played == 2).await;
    let before = b.peer_state(&a.addr.id).unwrap();
    // Useless: costs the author nothing and changes nothing.
    played(&eb, &rf, 600, Delta::default());
    until("refresh counted", || b.stats().refresh_played == 1).await;
    assert_eq!(b.peer_state(&a.addr.id).unwrap(), before);
    assert_eq!((b.stats().played, b.stats().refresh_helped, b.stats().refresh_frames), (2, 0, 600));
    assert_eq!(a.stats().refresh_sent, 1);
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_late_joiner_gets_a_quiet_peers_replays_over_time() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    // A finds nothing new; every interval it shares one off-route replay and its best again.
    ea.best.send(best(KIND_COMPLETION, pads(800, 5), 3))?;
    until("A's slot", || a.stats().slots_built == 1).await;
    let (c, mut ec) = Node::start(Config { best: false, ..cfg(vec![a.addr.clone()]) }).await?;
    let mut seen = std::collections::HashSet::new();
    for i in 0..6u16 {
        ea.out.send(Round { refresh: Some(Publish { pads: pads(300 + i as usize, 100 + i), novelty: 0.0, zone: 0, entry_at: 0 }), reannounce: true, batch: vec![], own_gain: 0.0, own_frames: 0 })?;
        sleep(Duration::from_millis(1300)).await;
        while let Ok(r) = ec.side.try_recv() {
            assert_eq!(r.class, Class::Refresh, "best is off on C: only refreshes come");
            played(&ec, &r, 300, Delta::default());
            seen.insert(r.hash);
        }
    }
    assert!(seen.len() >= 3, "C got {} of A's refreshes", seen.len());
    assert!(a.stats().best_reannounced >= 3);
    assert_eq!(c.stats().best_fetched, 0);
    Ok(())
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_completion_slot_never_takes_a_slower_run_or_a_frontier() -> Result<()> {
    let (a, ea) = Node::start(cfg(vec![])).await?;
    ea.best.send(best(KIND_COMPLETION, pads(2000, 1), 10))?;
    until("first slot", || a.stats().slots_built == 1).await;
    // Slower, equal-length-other, and the same run cut short (it is a frontier by kind): none replaces it.
    ea.best.send(best(KIND_COMPLETION, pads(3000, 2), 10))?;
    ea.best.send(best(KIND_COMPLETION, pads(2000, 3), 10))?;
    ea.best.send(best(KIND_FRONTIER, pads(1000, 1), 5))?;
    until("frontier slot", || a.stats().slots_built == 2).await;
    sleep(Duration::from_millis(500)).await;
    assert_eq!(a.stats().slots_built, 2, "only the frontier slot was added; the completion slot is untouched");
    // A faster completion does replace it.
    ea.best.send(best(KIND_COMPLETION, pads(1500, 4), 10))?;
    until("faster completion", || a.stats().slots_built == 3).await;
    let (_b, mut eb) = Node::start(cfg(vec![a.addr.clone()])).await?;
    let got = side(&mut eb).await;
    assert_eq!(got.pads.len(), 1500, "the completion served is the fastest one");
    Ok(())
}

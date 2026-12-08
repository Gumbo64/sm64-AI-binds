//! `--join-url` and `--atlas-url`: small http(s) documents, fetched with a
//! timeout and a size limit and parsed strictly. What comes back is untrusted
//! data: it is never a path, a command or a URL we did not check.

use std::time::Duration;

use anyhow::{Context, Result, bail, ensure};
use iroh::EndpointAddr;
use serde::Deserialize;

use crate::node;

pub const MAX_JOIN_BYTES: usize = 16 * 1024;
pub const MAX_ATLAS_BYTES: usize = 8 * 1024 * 1024;
const TIMEOUT: Duration = Duration::from_secs(20);

/// `url` as an http or https URL, nothing else.
pub fn check_url(url: &str) -> Result<reqwest::Url> {
    let u = reqwest::Url::parse(url.trim()).with_context(|| format!("not a URL: {url:?}"))?;
    ensure!(matches!(u.scheme(), "http" | "https"), "only http(s) URLs are accepted, got {}://", u.scheme());
    ensure!(u.host_str().is_some_and(|h| !h.is_empty()), "URL has no host: {url:?}");
    Ok(u)
}

/// The body of `url` as UTF-8, at most `max` bytes.
pub async fn get_text(url: &str, max: usize) -> Result<String> {
    let u = check_url(url)?;
    let shown = format!("{}://{}{}{}", u.scheme(), u.host_str().unwrap_or(""), u.port().map(|p| format!(":{p}")).unwrap_or_default(), u.path());
    // reqwest is built without a TLS provider here; iroh's is `ring`. A provider
    // installed earlier (by anyone) is fine: the error then is ignored.
    let _ = rustls::crypto::ring::default_provider().install_default();
    let client = reqwest::Client::builder()
        .timeout(TIMEOUT)
        .connect_timeout(Duration::from_secs(10))
        .redirect(reqwest::redirect::Policy::limited(3))
        .user_agent("venturi-p2p")
        .build()?;
    let mut r = client.get(u).send().await.with_context(|| format!("could not reach {shown} (check the URL and your network)"))?;
    ensure!(r.status().is_success(), "{shown} answered {}", r.status());
    if let Some(n) = r.content_length() {
        ensure!(n <= max as u64, "{shown} is {n} bytes, over the {max} byte limit");
    }
    let mut body = Vec::new();
    while let Some(c) = r.chunk().await.with_context(|| format!("reading {shown}"))? {
        ensure!(body.len() + c.len() <= max, "{shown} is over the {max} byte limit");
        body.extend_from_slice(&c);
    }
    String::from_utf8(body).with_context(|| format!("{shown} is not UTF-8 text"))
}

/// What a `--join-url` page says.
#[derive(Debug)]
pub struct JoinDoc {
    pub ticket: EndpointAddr,
    pub atlas_url: Option<String>,
    pub topic: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct JoinJson {
    ticket: String,
    atlas_url: Option<String>,
    topic: Option<String>,
}

/// A topic is a short plain name (it hashes into the gossip topic).
pub fn check_topic(t: &str) -> Result<()> {
    ensure!(
        !t.is_empty() && t.len() <= 64 && t.bytes().all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c)),
        "topic must be 1-64 characters of letters, digits, . _ -"
    );
    Ok(())
}

/// Either a single-line ticket, or `{"ticket": "...", "atlas_url": "https://...", "topic": "..."}`
/// (the last two optional, no other keys).
pub fn parse_join_doc(text: &str) -> Result<JoinDoc> {
    let t = text.trim();
    if t.starts_with('{') {
        let j: JoinJson = serde_json::from_str(t).context("join page: bad JSON (expected {\"ticket\", \"atlas_url\"?, \"topic\"?})")?;
        if let Some(u) = &j.atlas_url {
            check_url(u).context("join page: atlas_url")?;
        }
        if let Some(t) = &j.topic {
            check_topic(t).context("join page: topic")?;
        }
        Ok(JoinDoc { ticket: node::parse_ticket(&j.ticket).context("join page: ticket")?, atlas_url: j.atlas_url, topic: j.topic })
    } else {
        ensure!(!t.is_empty(), "join page is empty");
        if t.contains(char::is_whitespace) {
            bail!("join page: expected one ticket on a single line, or a JSON object");
        }
        Ok(JoinDoc { ticket: node::parse_ticket(t).context("join page: ticket")?, atlas_url: None, topic: None })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::SecretKey;

    fn id() -> iroh::EndpointId {
        SecretKey::generate().public()
    }

    #[test]
    fn urls_are_http_or_https_only() {
        assert!(check_url("https://example.com/t.txt").is_ok());
        assert!(check_url("http://127.0.0.1:8000/t").is_ok());
        for bad in ["file:///etc/passwd", "ftp://x/y", "javascript:alert(1)", "example.com/t", "", "https://"] {
            assert!(check_url(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn join_page_forms() {
        let a = EndpointAddr::new(id());
        let t = node::ticket(&a);
        assert_eq!(parse_join_doc(&format!("{t}\n")).unwrap().ticket, a);
        assert_eq!(parse_join_doc(&hex(&a)).unwrap().ticket, a);
        let j = format!(r#"{{"ticket":"{t}","atlas_url":"https://x.org/a.json","topic":"sm64-jp"}}"#);
        let d = parse_join_doc(&j).unwrap();
        assert_eq!((d.atlas_url.as_deref(), d.topic.as_deref()), (Some("https://x.org/a.json"), Some("sm64-jp")));
        for bad in [
            String::new(),
            "two words".into(),
            "not a ticket".into(),
            format!("{t}ZZ"),
            format!(r#"{{"ticket":"{t}","extra":1}}"#),
            format!(r#"{{"ticket":"{t}","atlas_url":"file:///etc/passwd"}}"#),
            format!(r#"{{"ticket":"{t}","topic":"../x"}}"#),
            "<html>404</html>".into(),
        ] {
            assert!(parse_join_doc(&bad).is_err(), "{bad}");
        }
    }

    fn hex(a: &EndpointAddr) -> String {
        a.id.to_string()
    }

    #[test]
    fn bare_id_ticket_round_trips() {
        let a = EndpointAddr::new(id());
        assert_eq!(node::parse_ticket(&a.id.to_string()).unwrap(), a);
    }
}

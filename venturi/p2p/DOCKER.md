# Running a Public `venturi-p2p` Contributor Node (Docker, Zero-Trust, Pure CPU)

`venturi-p2p` exchanges **only raw 4-byte `.m64` controller inputs** aligned to native 256-frame (`1,024`-byte) BLAKE3/Bao chunks over `iroh-blobs` (`venturi-p2p/4`).
- **Zero ROM distribution:** every contributor mounts their own legally owned `baserom.{us,jp}.z64` read-only.
- **Zero savestate trust:** peers never send or accept raw RAM savestates; every inbound replay is replayed & verified locally from the deepest cached trusted prefix.
- **No GPU required:** bucket filling is ~99% CPU WASM (`sm64-binds`); dedicated Ryzen / x86-64 CPUs run at full speed.

## 1. Build the Image
From the workspace root containing `sm64-binds/` and `sm64-AI-binds/`:
```bash
docker build -f sm64-AI-binds/venturi/p2p/Dockerfile -t venturi-p2p:latest .
```

## 2. Join a Public Swarm (1 Command)
```bash
docker run --rm -it \
  -v /path/to/baserom.us.z64:/rom/baserom.us.z64:ro \
  -v venturi_state:/data \
  venturi-p2p:latest \
  --join-url https://<your-host>/venturi-us.json \
  --key /data/node.key \
  --rom /rom/baserom.us.z64 \
  --out /data/run \
  --export-m64 /data/best.m64 \
  --max-save-mb 512
```

Where `https://<your-host>/venturi-us.json` is a tiny static read-only JSON file hosted anywhere (GitHub Pages / Cloudflare R2 / read-only mirror):
```json
{
  "ticket": "<host-iroh-ticket>",
  "atlas_url": "https://<your-host>/star120_us.json",
  "topic": "sm64-us"
}
```

## 3. Running a Local / Hetzner Seed Host
```bash
docker run -d --name venturi-host --restart unless-stopped \
  -v /path/to/baserom.us.z64:/rom/baserom.us.z64:ro \
  -v venturi_host:/data \
  venturi-p2p:latest \
  --key /data/host.key \
  --ticket-out /data/host.ticket \
  --topic sm64-us \
  /atlases/star120_us.json \
  --rom /rom/baserom.us.z64 \
  --out /data/run \
  --export-m64 /data/best.m64 \
  --max-save-mb 1024
```
Host-signed `AtlasUpdate` hotfixes (`wire::sign_atlas` / `verify_atlas`) are authenticated strictly against the host's Ed25519 public key (`Config::trust_host`) and consolidate peers' archives cleanly without dropping verified progress.

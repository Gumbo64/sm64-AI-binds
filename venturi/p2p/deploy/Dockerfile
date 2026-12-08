# venturi-p2p image (linux/amd64 and linux/arm64). Builds from source; no ROM is
# copied in. Mount your own ROM when you run it.
#
# Build from the repository root (sm64-AI-binds/), because the workspace uses
# the ../rust crate:
#   docker buildx build -f venturi/p2p/deploy/Dockerfile -t venturi-p2p .
#   docker buildx build --platform linux/amd64,linux/arm64 -f venturi/p2p/deploy/Dockerfile -t venturi-p2p .
#
# Run (JP ROM, join a swarm, keep the node key so a seed's ticket survives restarts):
#   docker run --rm -v ./baserom.jp.z64:/rom.z64:ro -v venturi-data:/data \
#     venturi-p2p --rom /rom.z64 --join <ticket> --builtin-atlas star120_jp
# Seed node (always-on relay, low CPU):
#   docker run -d --restart unless-stopped -v ./baserom.jp.z64:/rom.z64:ro -v venturi-data:/data \
#     venturi-p2p --seed-only --topic sm64-jp --secret-key /data/seed.key --ticket-out /data/ticket.txt
#
# On arm64 the first start compiles the game module (the x86_64 build ships a
# precompiled one), so it is slower to start.

FROM rust:1-bookworm AS build
WORKDIR /src
COPY rust ./rust
COPY venturi ./venturi
WORKDIR /src/venturi
RUN cargo build --release -p venturi-p2p \
 && mkdir -p /out && cp target/release/venturi-p2p /out/ \
 && cp -r engine/atlases /out/atlases

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 venturi \
 && mkdir /data && chown venturi /data
COPY --from=build /out/venturi-p2p /usr/local/bin/venturi-p2p
COPY --from=build /out/atlases /opt/engine/atlases
USER venturi
WORKDIR /data
# Default ROM location; mount your ROM here or pass --rom.
ENV OSS_ROM=/rom.z64
VOLUME /data
ENTRYPOINT ["venturi-p2p"]

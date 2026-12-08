# oss2-p2p image (linux/amd64 and linux/arm64). Builds from source; no ROM is
# copied in. Mount your own ROM when you run it.
#
# Build from the repository root (sm64-AI-binds/), because the workspace uses
# the ../rust crate:
#   docker buildx build -f objective-rrt-v2/p2p/deploy/Dockerfile -t oss2-p2p .
#   docker buildx build --platform linux/amd64,linux/arm64 -f objective-rrt-v2/p2p/deploy/Dockerfile -t oss2-p2p .
#
# Run (JP ROM, join a swarm, keep the node key so a seed's ticket survives restarts):
#   docker run --rm -v ./baserom.jp.z64:/rom.z64:ro -v oss2-data:/data \
#     oss2-p2p --rom /rom.z64 --join <ticket> --builtin-atlas star120_jp
# Seed node (always-on relay, low CPU):
#   docker run -d --restart unless-stopped -v ./baserom.jp.z64:/rom.z64:ro -v oss2-data:/data \
#     oss2-p2p --seed-only --topic sm64-jp --secret-key /data/seed.key --ticket-out /data/ticket.txt
#
# On arm64 the first start compiles the game module (the x86_64 build ships a
# precompiled one), so it is slower to start.

FROM rust:1-bookworm AS build
WORKDIR /src
COPY rust ./rust
COPY objective-rrt-v2 ./objective-rrt-v2
WORKDIR /src/objective-rrt-v2
RUN cargo build --release -p oss2-p2p \
 && mkdir -p /out && cp target/release/oss2-p2p /out/ \
 && cp -r oss2/atlases /out/atlases

FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 oss2 \
 && mkdir /data && chown oss2 /data
COPY --from=build /out/oss2-p2p /usr/local/bin/oss2-p2p
COPY --from=build /out/atlases /opt/oss2/atlases
USER oss2
WORKDIR /data
# Default ROM location; mount your ROM here or pass --rom.
ENV OSS_ROM=/rom.z64
VOLUME /data
ENTRYPOINT ["oss2-p2p"]

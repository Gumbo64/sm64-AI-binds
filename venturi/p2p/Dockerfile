# Multi-stage zero-ROM container for public `venturi-p2p` CPU contributors.
#
# Build from the parent workspace root containing `sm64-binds/` and `sm64-AI-binds/`:
#   docker build -f sm64-AI-binds/venturi/p2p/Dockerfile -t venturi-p2p:latest .
#
# Run (contributor supplies their own legally owned ROM mounted read-only):
#   docker run --rm -it \
#     -v /path/to/baserom.us.z64:/rom/baserom.us.z64:ro \
#     -v venturi_state:/data \
#     venturi-p2p:latest \
#     --join-url https://your-host/venturi-us.json \
#     --key /data/node.key \
#     --rom /rom/baserom.us.z64 \
#     --out /data/run \
#     --export-m64 /data/best.m64

FROM rust:1.86-bookworm AS builder

WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy workspace sources (NEVER copy ROMs, .m64s, or keys; see .dockerignore)
COPY sm64-binds/rust ./sm64-binds/rust
COPY sm64-AI-binds/rust ./sm64-AI-binds/rust
COPY sm64-AI-binds/venturi ./sm64-AI-binds/venturi

WORKDIR /build/sm64-AI-binds/venturi
ENV CARGO_PROFILE_RELEASE_DEBUG=0
RUN cargo build --release --locked -p venturi-p2p --bin venturi-p2p

FROM debian:bookworm-slim AS runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libssl3 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 10001 venturi \
    && mkdir -p /data /rom /atlases \
    && chown -R venturi:venturi /data

COPY --from=builder /build/sm64-AI-binds/venturi/target/release/venturi-p2p /usr/local/bin/venturi-p2p
COPY sm64-AI-binds/venturi/engine/atlases/star120_us.json /atlases/star120_us.json
COPY sm64-AI-binds/venturi/engine/atlases/star120_jp.json /atlases/star120_jp.json

USER venturi
WORKDIR /data

ENTRYPOINT ["/usr/local/bin/venturi-p2p"]
CMD ["--help"]

#!/usr/bin/env python3
"""Scan v027_75c_speedup/tree.bin for the earliest 75+ coin MGR entry (y < -2000, mgr_killed == 0) and save it."""
import os
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_75c_speedup")
TREE = os.path.join(RUN, "tree.bin")
OUT_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-3/v027_75c_fastmgr.m64")

hdr, v026 = C.load_m64(os.path.join(OBRRT, "tools/jp_port/chain/v026.m64"))

with open(TREE, "rb") as f:
    raw = f.read()
count = struct.unpack_from("<I", raw, 0)[0]
pos = 4
parents = []
chunks = []
lengths = []
for i in range(count):
    par, n = struct.unpack_from("<iI", raw, pos)
    pos += 8
    data = raw[pos:pos + 4 * n]
    pos += 4 * n
    parents.append(par)
    chunks.append(data)
    tot = n + (lengths[par] if par >= 0 else 0)
    lengths.append(tot)

print(f"Loaded tree.bin: {count} nodes, max_len={max(lengths)}")

# Find nodes with total length in [54350..56100] and check their endpoints!
# Sample leaf/progress nodes in [54400..56000]
def reconstruct(idx):
    seq = []
    cur = idx
    while cur >= 0:
        seq.append(chunks[cur])
        cur = parents[cur]
    seq.reverse()
    blob = b"".join(seq)
    pads = []
    for off in range(0, len(blob), 4):
        btn, sx, sy = struct.unpack_from(">Hbb", blob, off)
        pads.append(GamePad(btn, sx, sy))
    return pads

# Wait: tree.bin also has a cells/index file? Let's inspect what files are in RUN
print("Files in RUN:", sorted(os.listdir(RUN)))

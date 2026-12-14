# Live collision and moving geometry

## Querying a frame

Pass the current WASM memory slice to `geo::find_floor_live`, `find_ceil_live` or
`find_walls_live`. These point queries allocate no heap storage. Each hit identifies
a static surface or a dynamic object pool slot. Addresses and slots belong to the
sampled frame. Reacquire objects after a despawn or area change.

Floor and ceiling tests wrap coordinates through s16, exclude both ±8192 boundaries,
take the first qualifying triangle per list and favor static geometry on ties.
Wall tests wrap the cell lookup only. All dynamic pushes precede static pushes.
The first four contacts and the total collision count are available separately.
`find_walls_live` honors the current actor. `mario_walls_live` models Mario between updates.

Use `live_faces_in_aabb` for deduplicated triangle bounds in a wrapped box and
`live_surfaces_for_object` for a single loaded object. The inverse quarter-step
probe applies both wall checks before querying support and headroom. Clip bindings
check straight skips against live probes. `lip_contact_live` applies the existing
crush and squish thresholds to the observed gap.

## Sampling phases

| Model | Phase | Reference |
| --- | --- | --- |
| Linear1D | Offset in units along a normalized axis | Identity at zero offset |
| Rotate1D | Angle in radians | Origin at pivot |
| Tilt2D | NormalXZ with positive Y | Upright at pivot, yaw zero |
| DiscreteCycle | Index | Explicit pose list |
| FreeRigid | Rigid | Orthonormal axes and bounded world position |

Pass reference faces, their pose, surrounding faces, phase samples and quarter-step
probes to `scan_kinematic_contacts`. Exclude the moving object from the surroundings.
The scan reports candidate pinches below 160 units, steep ceilings, support transitions
up to 78 units and wall crossings between clear samples. Candidates need live validation
for timing, occlusion, list priority and movement outcomes such as a BLJ.

`transform_faces` truncates transformed vertices before rebuilding planes and padded
Y bounds. It discards collapsed triangles. Use original local vertices for rotations
where possible. A rounded world snapshot has already lost subunit information.

## Verification

The US test replays controller inputs from boot. It exposes three existing functions
in the in-memory export table of the locked sm64-binds 2.4.0 headless module.
Only a disposable copy receives query buffers. Recheck the function indices against
the linker map if the module changes.

| Course | Frames | Dynamic floor hits | Ceiling hits | Wall references |
| --- | --- | ---: | ---: | ---: |
| Vanish Cap Under the Moat | 2250, 2300, 2350, 2351 | 278 | 247 | 706 |
| Whomp’s Fortress | 16100, 16250, 16400 | 174 | 201 | 357 |

Counts include repeated probes. The test compares surface addresses and heights,
wall counts, ordered references and final position bits. Across frames 2350–2351
three checkerboard platforms moved by ±10 units. All 36 predicted triangles
matched within 0.5 units, with equal normals, plane offsets and padded Y bounds.

Both requested suites passed. The library suite passed 500 tests with seven ignored.
The integration suite passed three tests, including the JP moat warp regression.

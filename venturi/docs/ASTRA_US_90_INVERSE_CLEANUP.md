# US 120-star inverse cleanup

The [Neon audit](NEON_120STAR_INVERSE_INSTANCES_AUDIT.md) numbered 90 bindings. This patch removes 17 and retains 73, including the replacements for #49, #79 and #82. The explicit ownership exclusion leaves `SLMeadowLastCoin` byte-for-byte unchanged, including #60. Its #59 GoTo inherits the resolver gate.

## Resolver

GoTo accepts any resolved shape whose nearest point is within 1,500 horizontal units and −900 to +600 vertical units. Only horizon failures report `Dist`. Missing targets still report `Other`. Paintings and guide transitions retain their existing windows. Four live ABC Trials tests failed with the unrestricted gate. Replacement BoB runway boxes therefore retain their long approaches in zone 9.1 when `VENTURI_WASM_OVERRIDE` is set.

## US atlas

- Corrected the four reversed slab normals, moved the bomb clip to the gate, and included ground height at the BBH stairs.
- Removed the pipe Wallkicks, eight SpeedBuilds, two unboarded platforms and four enemy contacts. Moved pipe Arcs, star approaches, cannons and the big bully to local scopes.
- Retargeted the HMC tunnel, THI overhang, Endless Stairs, Klepto and Wiggler. Replaced the two seesaw slots with 89 and 85. TTC uses cog 31 and rotating solid 5. The latter sits below the upper RNG lens, so both use local object gates.
- Platform scopes use Near with PlatformRide where supported and behavior-gated PosDist elsewhere. Childless Near gates emit no telemetry key. The cog scope also bounds the approach to slot 31 to avoid flickering at other cogs.

## Validation

The shared checkout at the same base revision supplied the CLI audit binary and v135 movie. The audit used this worktree's US atlas. Frame-0 verification passed at 120 stars on frame 127489 and Grand Star on frame 128777. No timesave was measured.

| v135 CLI audit | Before | After |
|---|---:|---:|
| Root fallthrough | 0f | 0f |
| Controllable loops | 741 (0.98%) | 744 (0.98%) |
| Dead lenses | 27 | 28 |
| Flickering lenses | 21 | 20 |
| Dead or flickering RNG lenses | 0 | 0 |

The CLI returned PASS under the 1% limit. The raw binary prints its stricter loop FAIL on both versions. **One new dead lens remains.** US lacked `THICannonFire`, and v135 never enters a cannon. The new scope for #47 therefore has zero replay hits. A synthetic test verifies both cannon gates open when firing nearby and close when distant or walking. No new lens flickers. `Phase4EndlessStairsBLJ` stopped flickering.

Locked Cargo tests passed with 438 objectives and 281 engine library tests (22 ignored), 12 handoff tests, 5 instance tests, 1 TTC replay test and all 11 ABC climb tests with local assets. The v135 instance test checks active bindings at all 14 retained board/seesaw contacts, the three recalibrated speed boxes and Wiggler. The unchanged #57 SL speed box did not coincide with its active lens at speed on this replay. A binding can start before arrival, so this check alone cannot establish solver success.

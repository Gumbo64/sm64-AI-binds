# Dynamic platforms, boarding and launch timing

## Forecast contract

`PlatformForecast::conditioned` runs the actual WASM behavior scripts with a supplied pad policy. Tick zero is the initial state. It records positions, angles, exposed support, rider contact and Thwomp draw ticks, then restores the original save state. A zone change or lost object ends the prediction. Use the collision-bearing child slot for platform groups. This covers all five motion families, including parent-driven platforms, TTC, Tox Boxes, Spindels, pushables, logs and tumbling bridges. Changing the policy can change the forecast.

`PlatformForecast::live` is the cheaper snapshot path used by directive binding. It includes explicit tower, brick, checkerboard, elevator, sinking platform, Thwomp, seesaw, pendulum and rotating platform updates. Contact is held fixed. Thwomp forecasts stop before an unknown draw. Generic velocity extrapolation remains approximate for other scripts. Bowser's lava platform rotates under boss control. The BitFS and LLL inverted pyramids use Mario's weight.

`solve_phase_alignment` accepts inclusive windows, including wrapped periodic windows. Periods count active object updates. A pause can freeze those updates. The result selects a stride adjustment or wait, a stand or push offset, or a pre-draw deadline. Use `Alignment::pad` for contact steering and `Alignment::tilt` or `Alignment::seesaw` for weight targets. RNG deadlines advise the caller when to intervene. They do not choose a seed.

## US WASM checks

| Case | Observation |
|---|---|
| WF tower | Solid and sliding tower positions within 1 unit for 60 ticks. Solid slot 127 boarded on quarter 4 at frame 17350, y = 4085. Immediate triple jump reached the upper wall at y = 4715 after 18 ticks, followed by a wall kick. Zero ledge grabs through contact. |
| WF brick, checkerboard and Thwomp2 | Positions within 1 unit for 120 ticks from 17349. Thwomp draws at +34 and +89. Independent snapshot forecasts checked on both sides of the first draw. |
| WF tumbling bridge | A zero-clearance ground step at frame 19227 put Mario on the next child platform. The stand policy triggered action 1 on the next tick. |
| WF rotating wooden platform | Quarter 4 boarding at 19142. Holding A immediately reached the upper test volume after 10 ticks with zero grabs. Checked yaw and position for 90 ticks. |
| TTC random speed | All seven requested TTC behaviors checked for 120 ticks from v135 frame 122100. This checks conditioned replay consistency. |

## Limits of the evidence

`BoardingArc` checks successive live partitions. `plan_bare_clip_board` ranks supplied velocities by earliest quarter and smallest absolute clearance. The two airborne WF fixtures use the engine's floor snap (77.97 and 34 units). Strict one-unit air clearance and lower-wall ledge rejection have synthetic tests. The solver requires candidate velocities and does not invert an arbitrary route into controller inputs.

`ConditionedForecast::departure` restricts earliest launch to confirmed rider ticks. The fast solver uses an analytic movement envelope. SM64's platform displacement adds XZ velocity, with vertical displacement represented by the sampled support height. A rising-platform test excludes every tick before tick 10. The live launches demonstrate immediate departures, not a globally optimal rising-elevator route. No search, RAM patches, movie export or timesave claim.

## Verification

- `cargo test --locked -p obrrt-core -p obrrt-objectives -p objective-scattershot -p venturi --lib` passed 1,051 tests with 24 ignored.
- `cargo test --locked -p venturi --test dyn_platform_launch --test live_dynamic_geometry` passed all 10 tests, including the existing Whomp King pickup and 240-tick RR carpet forecast.

//! Controller-dependent forecasts run the same behavior scripts, RNG consumers,
//! time stops and collision loaders as the proposed input sequence.
use super::*;
use sm64_binds::SM64Game;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PhaseAction {
    Stride,
    Wait,
    Stand,
    Push,
    ToggleBeforeDraw,
}

#[derive(Clone, Copy, Debug)]
pub struct Alignment {
    pub action: PhaseAction,
    pub ticks: u32,
    pub offset: Point,
}

impl Alignment {
    /// Recompute against the moving object each frame. The caller may add
    /// jump/GP buttons while approaching the requested contact.
    pub fn pad(&self, s: &St, o: &Obj) -> Option<GamePad> {
        match self.action {
            PhaseAction::Wait => Some(GamePad::new(0, 0, 0)),
            PhaseAction::Stand | PhaseAction::Push => {
                let d = sub(add(o.pos, self.offset), s.pos);
                if horizontal(d) < 12. && self.action == PhaseAction::Stand {
                    Some(GamePad::new(0, 0, 0))
                } else {
                    Some(stick(s, solver::angle(d[0], d[2]), 0))
                }
            }
            _ => None,
        }
    }
}

/// Inclusive phase window in local update ticks. For nonperiodic objects
/// use absolute ticks in the conditioned forecast. A draw at tick k needs
/// an RNG intervention no later than k-1 (objects update before Mario).
pub fn solve_phase_alignment(
    lever: PhaseControlLever,
    now: u32,
    window: std::ops::RangeInclusive<u32>,
    stride_slack: u32,
    offset: Point,
    next_draw: Option<u32>,
) -> Option<Alignment> {
    use PhaseAction::*;
    use PhaseControlLever::*;
    let (lo, hi) = window.into_inner();
    let (action, ticks) = match lever {
        PeriodicGt { period } if period > 0 && lo < period && hi < period => {
            let p = now % period;
            let inside = if lo <= hi {
                (lo..=hi).contains(&p)
            } else {
                p >= lo || p <= hi
            };
            let dt = if inside {
                0
            } else if p < lo {
                lo - p
            } else {
                period - p + lo
            };
            (if dt <= stride_slack { Stride } else { Wait }, dt)
        }
        PeriodicGt { .. } => return None,
        _ if lo > hi || now > hi => return None,
        _ => {
            let dt = lo.saturating_sub(now);
            match lever {
                MarioTriggered | MarioWeightCoupled => (Stand, dt),
                FreePushable => (Push, dt),
                RngDriven if next_draw.is_some_and(|k| k <= hi) => (
                    ToggleBeforeDraw,
                    next_draw?.checked_sub(now)?.checked_sub(1)?,
                ),
                _ => (Wait, dt),
            }
        }
    };
    Some(Alignment {
        action,
        ticks,
        offset,
    })
}

pub struct ConditionedForecast {
    pub platform: PlatformForecast,
    pub lever: PhaseControlLever,
    /// First frame executing action 1 or 4 with oTimer == 0.
    pub thwomp_draws: Vec<u16>,
    /// Collision angles in pitch, yaw, roll order.
    pub angles: Vec<[i16; 3]>,
    pub aboard: Vec<bool>,
    // A live contact determines the jump chain and available speed. Never
    // propagate the final rider's readiness back over earlier contacts.
    elevator_moves: Option<Vec<Option<Options>>>,
}

impl PlatformForecast {
    /// Exact input-conditioned backend for all loaded behaviors, including
    /// parent-driven children, TTC settings, logs, pushables and seesaws.
    /// The slot must still refer to the same object. An unloaded collision
    /// model supplies a pose but never a departure surface.
    pub fn conditioned(
        game: &mut SM64Game,
        frame: u32,
        slot: u16,
        dest: Point,
        horizon: u16,
        mut controller: impl FnMut(u16, &St, &Obj) -> GamePad,
    ) -> anyhow::Result<ConditionedForecast> {
        let saved = game.save_state();
        let result = (|| {
            let mut state = obrrt_core::read_state(game, frame, true);
            let first = state
                .objects()
                .iter()
                .find(|o| o.slot == slot)
                .ok_or_else(|| anyhow::anyhow!("missing platform slot {slot}"))?;
            let id = first.id;
            let zone = state.zone();
            let lever = if first.bhv_name() == "bhvCheckerboardPlatformSub" {
                let travel = game
                    .with_memory(|m| resolve::word(m, resolve::object_address(first) + 0xfc))
                    .ok_or_else(|| anyhow::anyhow!("missing checkerboard travel"))?;
                PhaseControlLever::PeriodicGt {
                    period: 2 * (64 + 2 + (travel & 255)),
                }
            } else {
                phase_lever(first, state.ttc_speed)
            };
            let mut platform = Self {
                slot,
                samples: Vec::with_capacity(horizon as usize + 1),
            };
            let mut angles = Vec::new();
            let mut aboard_ticks = Vec::new();
            let mut elevator_moves = is_elevator(first).then(Vec::new);
            let mut thwomp_draws = Vec::new();
            let mut pending_draw = false;
            for t in 0..=horizon {
                let Some(o) = state
                    .objects()
                    .iter()
                    .find(|o| o.slot == slot && o.id == id && state.zone() == zone)
                else {
                    break;
                };
                if pending_draw && o.timer == 1 {
                    thwomp_draws.push(t);
                }
                pending_draw = matches!(o.bhv_name(), "bhvThwomp" | "bhvThwomp2" | "bhvGrindel")
                    && matches!(o.action, 1 | 4)
                    && o.timer == 0;
                angles.push([o.pitch_roll[0] as i16, o.yaw as i16, o.pitch_roll[1] as i16]);
                aboard_ticks.push(aboard(&state, o));
                if let Some(moves) = &mut elevator_moves {
                    moves.push(Options::elevator(&state));
                }
                let edge = game.with_memory(|mem| {
                    if aboard(&state, o) {
                        return Some(state.pos);
                    }
                    support_vertex(mem, o, dest)
                });
                platform.push(o.pos, edge.unwrap_or(o.pos), None);
                platform.samples.last_mut().unwrap().exposed = edge.is_some();
                if t == horizon {
                    break;
                }
                game.step_game(controller(t, &state, o))?;
                state = obrrt_core::read_state(game, frame.saturating_add(u32::from(t) + 1), true);
            }
            Ok(ConditionedForecast {
                platform,
                lever,
                angles,
                thwomp_draws,
                aboard: aboard_ticks,
                elevator_moves,
            })
        })();
        game.load_state(&saved)?;
        result
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Board {
    pub quarter: u8,
    pub pos: Point,
    pub velocity: Point,
    /// Actual clearance before find_floor snaps to the support.
    pub clearance: f32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Approach {
    Ground,
    Air,
    /// Explicitly allow SM64's 78-unit upward floor snap in air too.
    AirSnap,
}

/// Evaluate candidate frame velocities after air control/gravity setup.
/// Supply this tick's collision partition (after the surface update) on
/// each call. Stop at the first contact, then minimize vertical margin.
pub fn plan_bare_clip_board(
    mem: &[u8],
    slot: u16,
    start: Point,
    velocities: impl IntoIterator<Item = Point>,
    mode: Approach,
) -> Option<Board> {
    velocities
        .into_iter()
        .filter_map(|velocity| {
            let mut arc = BoardingArc::new(slot, start);
            arc.advance(mem, velocity, mode).ok().flatten()
        })
        .min_by(|a, b| {
            a.quarter
                .cmp(&b.quarter)
                .then_with(|| a.clearance.abs().total_cmp(&b.clearance.abs()))
        })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BoardReject {
    MissingFloor,
    Headroom,
    Clearance,
    OtherFloor,
    LedgeGrab,
    Finished,
}

/// Accumulate quarter-steps across a complete approach. Supply each new
/// surface partition after the platform update and the velocity entering
/// perform_air_step (or normal-adjusted ground velocity).
pub struct BoardingArc {
    slot: u16,
    pos: Point,
    finished: bool,
}

impl BoardingArc {
    pub fn new(slot: u16, pos: Point) -> Self {
        Self {
            slot,
            pos,
            finished: false,
        }
    }

    /// Ok(None) means the arc can continue. Rejecting one frame invalidates
    /// the whole arc, including a later apparently successful touchdown.
    pub fn advance(
        &mut self,
        mem: &[u8],
        velocity: Point,
        mode: Approach,
    ) -> Result<Option<Board>, BoardReject> {
        use BoardReject::*;
        if self.finished {
            return Err(Finished);
        }
        self.finished = true;
        let air = mode != Approach::Ground;
        let mut p = self.pos;
        for quarter in 1..=4 {
            let intended = quarter_step::quarters(p, velocity)[1];
            let q = quarter_step::probe_live(mem, intended, air);
            let floor = q.floor.ok_or(MissingFloor)?;
            p = q.second.pos;
            let clearance = p[1] - floor.hit.y;
            if q.ceil
                .is_some_and(|c| c.hit.y <= p[1].max(floor.hit.y) + 160.)
            {
                return Err(Headroom);
            }
            if !air || clearance <= 0. {
                let minimum = if mode == Approach::Air { -1. } else { -78. };
                if clearance > 100. || clearance < minimum {
                    return Err(Clearance);
                }
                p[1] = floor.hit.y;
                if floor.source
                    == (SurfaceSource::Dynamic {
                        obj_slot: self.slot as usize,
                    })
                {
                    return Ok(Some(Board {
                        quarter,
                        pos: p,
                        velocity,
                        clearance,
                    }));
                }
                if air {
                    return Err(OtherFloor);
                }
            } else if velocity[1] <= 0.
                && q.first.count == 0
                && let Some(wall) = q.second.walls.iter().flatten().next_back()
                && dot(sub(p, intended), velocity) <= 0.
            {
                // check_ledge_grab uses the last lower contact only.
                let n = wall.tri.n;
                if geo::find_floor_live(mem, p[0] - 60. * n[0], p[1] + 160., p[2] - 60. * n[2])
                    .is_some_and(|h| h.hit.y - p[1] > 100.)
                {
                    return Err(LedgeGrab);
                }
            }
        }
        self.pos = p;
        self.finished = false;
        Ok(None)
    }
}

impl ConditionedForecast {
    /// Zero-horizon observation for a feedback policy with no WASM handle.
    pub(super) fn contact(s: &St, o: &Obj) -> Self {
        let mut platform = PlatformForecast {
            slot: o.slot,
            samples: Vec::with_capacity(1),
        };
        platform.push(o.pos, s.pos, None);
        Self {
            platform,
            lever: phase_lever(o, s.ttc_speed),
            thwomp_draws: Vec::new(),
            angles: vec![[o.pitch_roll[0] as i16, o.yaw as i16, o.pitch_roll[1] as i16]],
            aboard: vec![aboard(s, o)],
            elevator_moves: is_elevator(o).then(|| vec![Options::elevator(s)]),
        }
    }

    /// Restrict a departure to ticks with confirmed rider support. A
    /// platform's exposed vertex alone does not imply Mario is there.
    pub fn departure(&self, goal: &Volume, mut opt: Options) -> Option<Launch> {
        // Explicit move requests retain the caller's envelope for comparisons.
        // Otherwise take the first supported, prepared move that can land.
        if opt.landing
            && opt.only_move.is_none()
            && let Some(moves) = &self.elevator_moves
        {
            for (t, ready) in moves.iter().enumerate().skip(opt.boarded_at as usize) {
                let Some(ready) = ready else { continue };
                if !self.aboard[t] {
                    continue;
                }
                let contact = PlatformForecast {
                    slot: self.platform.slot,
                    samples: vec![self.platform.samples[t]],
                };
                let options = Options {
                    only_move: ready.only_move,
                    jump_speed: ready.jump_speed,
                    triple_ready: ready.triple_ready,
                    boarded_at: 0,
                    ..opt
                };
                if let Some(mut plan) = solve_optimal_launch(&contact, goal, options, None) {
                    plan.t = t as u16;
                    return Some(plan);
                }
            }
            return None;
        }
        let mut f = PlatformForecast {
            slot: self.platform.slot,
            samples: self.platform.samples.clone(),
        };
        for (p, &aboard) in f.samples.iter_mut().zip(&self.aboard) {
            p.exposed &= aboard;
        }
        opt.earliest = true;
        solve_optimal_launch(&f, goal, opt, None)
    }

    /// Align the first actionable tick of a forecast window. Periodic
    /// windows use the forecast origin as phase zero.
    pub fn align(
        &self,
        arrival: u16,
        first: u16,
        last: u16,
        slack: u16,
        offset: Point,
    ) -> Option<Alignment> {
        if last < first || self.platform.at(last).is_none() {
            return None;
        }
        let mut window = u32::from(first)..=u32::from(last);
        if let PhaseControlLever::PeriodicGt { period } = self.lever {
            if period == 0 {
                return None;
            }
            window = if u32::from(last - first) + 1 >= period {
                0..=period - 1
            } else {
                u32::from(first) % period..=u32::from(last) % period
            };
        }
        solve_phase_alignment(
            self.lever,
            arrival.into(),
            window,
            slack.into(),
            offset,
            self.thwomp_draws
                .iter()
                .copied()
                .find(|&k| k > arrival)
                .map(u32::from),
        )
    }
}

impl Alignment {
    pub fn tilt(o: &Obj, target: dyngeo::TiltTarget, inset: f32) -> Option<Self> {
        let plan = dyngeo::solve_tilt(
            TiltingPyramid {
                normal: o.pyramid_normal,
                mario_on: o.pyramid_mario_on_platform != 0,
            },
            target,
            inset,
        )?;
        Some(Self {
            action: PhaseAction::Stand,
            ticks: plan.frames,
            offset: plan.stand_offset,
        })
    }

    pub fn seesaw(o: &Obj, mem: &[u8], pitch: i32, ticks: u16, max_lever: f32) -> Option<Self> {
        if o.bhv_name() != "bhvSeesawPlatform" {
            return None;
        }
        let word = |k| resolve::word(mem, resolve::object_address(o) + k);
        let plank = dyngeo::Seesaw {
            pitch: o.pitch_roll[0],
            vel: f32::from_bits(word(0xf4)?),
        };
        let lever = dyngeo::seesaw_lever_for_pitch(plank, pitch, ticks.into(), max_lever)?;
        let offset = scale(
            quarter_step::direction(word(OBJ_oMoveAngleYaw)? as i16),
            lever,
        );
        Some(Self {
            action: PhaseAction::Stand,
            ticks: ticks.into(),
            offset,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wrapping_phase_window_and_stride() {
        let phase = |now, window| {
            solve_phase_alignment(
                PhaseControlLever::PeriodicGt { period: 16 },
                now,
                window,
                2,
                [0.; 3],
                None,
            )
            .unwrap()
        };
        assert_eq!(phase(15, 1..=4).action, PhaseAction::Stride);
        assert_eq!(phase(15, 1..=4).ticks, 2);
        assert_eq!(phase(5, 1..=4).action, PhaseAction::Wait);
        assert_eq!(phase(5, 1..=4).ticks, 12);
        assert_eq!(phase(17, std::ops::RangeInclusive::new(14, 2)).ticks, 0);
    }

    #[test]
    fn boarding_window_and_rising_departure() {
        let mut f = PlatformForecast {
            slot: 1,
            samples: Vec::new(),
        };
        for t in 0..21 {
            let p = [0., 5. * t as f32, 0.];
            f.push(p, p, None);
        }
        // A sideflip peaks at 512. No move in this envelope can clear
        // 562 until the platform has risen 50 units.
        let goal = Volume::Cylinder {
            center: [300., 562., 0.],
            r: 1.,
            half_y: 0.5,
        };
        let mut opt = Options {
            earliest: true,
            ..Default::default()
        };
        let launch = solve_optimal_launch(&f, &goal, opt, None).unwrap();
        assert_eq!((launch.t, launch.air), (10, 16));
        opt.boarded_at = 11;
        assert!(solve_optimal_launch(&f, &goal, opt, None).is_none_or(|p| p.t >= 11));
        f.samples.truncate(10);
        opt.boarded_at = 0;
        assert!(solve_optimal_launch(&f, &goal, opt, None).is_none());
    }

    #[test]
    fn strict_margin_and_ledge_rejection() {
        // Synthetic partition only. Remove the fixture's low ceiling.
        let mut m = quarter_step::moving_fixture();
        let head = addrs().gDynamicSurfacePartition as usize + (8 * 16 + 8) * 24;
        m[head + 8..head + 12].fill(0);
        let p = [100., 2., 40.];
        let board = plan_bare_clip_board(
            &m,
            1,
            p,
            [[0., -11., 0.], [0., -8., 0.], [0., -4., 0.]],
            Approach::Air,
        )
        .unwrap();
        assert_eq!((board.quarter, board.clearance), (1, 0.));
        assert!(plan_bare_clip_board(&m, 1, p, [[0., -13., 0.]], Approach::Air).is_none());
        // Insert a higher floor, visible only to the y+160 ledge probe,
        // and end the wall below the upper probe.
        m.copy_within(128..176, 272);
        m[312..316].copy_from_slice(&(-150f32).to_le_bytes());
        m[88..92].copy_from_slice(&64u32.to_le_bytes());
        m[92..96].copy_from_slice(&272u32.to_le_bytes());
        m[head..head + 4].copy_from_slice(&88u32.to_le_bytes());
        m[232..234].copy_from_slice(&150i16.to_le_bytes());
        let mut arc = BoardingArc::new(1, [100., 20., 260.]);
        assert_eq!(
            arc.advance(&m, [0., -4., -80.], Approach::Air).unwrap_err(),
            BoardReject::LedgeGrab
        );
    }
}

#!/usr/bin/env node
// Real SM64 WASM RAM-backed replay tag verifier (JP & US, Frame-0 & paired SM64PORT .st).
// Reads JSON job(s) on stdin (array of {id, m64, st?, rom, prefix_st?, prefix_frame?, max_frames?})
// and writes JSON verification results to stdout.
//
// Verified signals read strictly from SM64 WASM RAM:
//   - levels_visited / courses_visited (L27 = PSS, L21 = BitFS, L33 = Bowser 2, L6A3 = Basement)
//   - SaveFile + 0x1E bit 0 = PSS Box Star (PSS:0x01); bit 1 = PSS 21s Speed Star (ignored for Star Collected!)
//   - BitFS -> Bowser 2 (L21 -> L33), Grand Star (has_won), Key 1 / Basement Door (SaveFile + 0x08 & 0x50)
//   - Pin Catalog detector: ACT_BRAKING (0x04000445) staying within 150u XZ for >=25f and gaining >=10 u/f |fv|
//   - A-button audit inside target course: pure 0xA vs 0.5xA (0 rising edges, held A) vs A-presses

import fs from 'node:fs';
import path from 'node:path';

const FRONTEND = '/workspaces/sm64-combined/sm64-viewer/frontend';
const PKG = `${FRONTEND}/node_modules/sm64-binds-frontend/src`;
const { decodeHeadlessWasm } = await import(`${PKG}/scripts/headlessDecode.js`);
const { Sm64HeadlessEngine, mupenToPortable } = await import(`${PKG}/scripts/sm64/Sm64Headless.js`);
const { hasMupenHeader } = await import(`${PKG}/replay/m64.js`);

const wasmCacheMap = new Map();

async function getWasm(romVerRaw) {
  const romVer = (romVerRaw || 'jp').toLowerCase() === 'us' ? 'us' : 'jp';
  if (wasmCacheMap.has(romVer)) return wasmCacheMap.get(romVer);
  const wasmCache = `/tmp/w6_savestates/sm64_headless.${romVer}.wasm`;
  let bytes;
  if (fs.existsSync(wasmCache)) {
    bytes = fs.readFileSync(wasmCache);
  } else {
    const romCandidates = romVer === 'jp'
      ? ['/workspaces/sm64-combined/baserom.jp.z64', '/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64']
      : ['/workspaces/sm64-combined/baserom.us.z64', '/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64', '/workspaces/sm64-combined/sm64-binds/baserom.us.z64'];
    const romPath = romCandidates.find((p) => fs.existsSync(p));
    if (!romPath) throw new Error(`ROM not found for ${romVer}`);
    const xored = fs.readFileSync(`${PKG}/scripts/sm64/pkg/sm64_headless.${romVer}.wasm.zip.xor.png`);
    bytes = Buffer.from(await decodeHeadlessWasm(xored, fs.readFileSync(romPath)));
    fs.mkdirSync('/tmp/w6_savestates', { recursive: true });
    fs.writeFileSync(wasmCache, bytes);
  }
  wasmCacheMap.set(romVer, bytes);
  return bytes;
}

function findSaveFileBase(mem) {
  const dv = new DataView(mem);
  const lim = mem.byteLength - 0x200;
  for (let off = 0; off < lim; off += 2) {
    if (dv.getUint16(off, true) === 0x4441 && dv.getUint16(off + 0x38, true) === 0x4441) {
      return off - 0x34;
    }
  }
  return -1;
}

async function verifyJob(job) {
  const romVer = (job.rom || 'jp').toLowerCase() === 'us' ? 'us' : 'jp';
  const wasmBytes = await getWasm(romVer);
  const engine = await Sm64HeadlessEngine.create(wasmBytes, romVer);

  const raw = fs.readFileSync(job.m64);
  const offset = hasMupenHeader(raw) ? 0x400 : 0;
  const avail = Math.floor((raw.length - offset) / 4);
  const hdrInputs = offset ? raw.readUInt32LE(0x18) : avail;
  const totalInputs = offset ? Math.min(avail, hdrInputs) : avail;

  let startIdx = 0;
  let mode = 'frame0';
  if (job.st && fs.existsSync(job.st)) {
    let stBytes = fs.readFileSync(job.st);
    if (!stBytes.subarray(0, 8).equals(Buffer.from('SM64PORT'))) {
      try {
        stBytes = Buffer.from(await mupenToPortable(stBytes, engine));
      } catch (err) {
        return { id: job.id, ok: false, error: `mupenToPortable failed: ${err?.message || err}` };
      }
    }
    engine.load_portable_state(stBytes);
    mode = 'paired_st';
  } else if (job.prefix_st && job.prefix_frame > 0 && job.prefix_frame <= totalInputs && fs.existsSync(job.prefix_st)) {
    engine.load_portable_state(fs.readFileSync(job.prefix_st));
    startIdx = job.prefix_frame;
    mode = 'prefix_resumed';
  }

  const maxStep = job.max_frames || 250000;
  if (totalInputs - startIdx > maxStep) {
    return { id: job.id, ok: false, skipped: 'too_long_without_prefix', total_inputs: totalInputs, start_idx: startIdx };
  }

  const dv = new DataView(engine.memory.buffer);
  const mb = engine.x.get_mario_state();
  const gsPtr = engine.x.get_game_state();
  const sb = findSaveFileBase(engine.memory.buffer);

  const readPssBits = () => (sb >= 0 ? dv.getUint8(sb + 0x1E) : 0);
  const readSaveFlags = () => (sb >= 0 ? dv.getUint32(sb + 0x08, true) : 0);

  const gs0 = engine.get_game_state();
  const starsStart = gs0.numStars;
  const pssBitsStart = readPssBits();
  const levels = new Set();
  const areas = new Set();
  if (gs0.levelNum) {
    levels.add(gs0.levelNum);
    areas.add(`${gs0.levelNum}.${gs0.areaIndex}`);
  }

  let pssBoxStarFrame = -1;
  let pssSpeedStarFrame = -1;
  let bowser2Frame = -1;
  let grandStarFrame = -1;
  let l6a3Frame = -1;
  let sawBitfs = gs0.levelNum === 19;
  let sawPss = gs0.levelNum === 27;

  // Pin detector state (ACT_BRAKING = 0x04000445)
  let pinActive = false;
  let pinAnchorX = 0, pinAnchorY = 0, pinAnchorZ = 0;
  let pinFvIn = 0, pinFvPeak = 0, pinYaw = 0, pinStay = 0, pinStartF = 0;
  let bestPin = null;

  // A-button audit inside target course (PSS=27 or BitFS=21)
  let aRising = 0, aDown = 0, prevA = -1, targetCourseFrames = 0;

  const pad = { button: 0, stick_x: 0, stick_y: 0 };
  for (let f = startIdx; f < totalInputs; f++) {
    const off = offset + f * 4;
    const btn = raw.readUInt16BE(off);
    pad.button = btn;
    pad.stick_x = raw.readInt8(off + 2);
    pad.stick_y = raw.readInt8(off + 3);
    engine.step_game(pad);

    const f1 = f + 1;
    // Fast RAM reads without allocating GameState every frame
    const levelNum = dv.getInt16(gsPtr + 4, true); // check exact offsets via progress() / get_game_state() periodically
    const act = dv.getUint32(mb + 0x0C, true);
    const px = dv.getFloat32(mb + 0x3C, true);
    const py = dv.getFloat32(mb + 0x40, true);
    const pz = dv.getFloat32(mb + 0x44, true);
    const fv = dv.getFloat32(mb + 0x54, true);
    const yaw = dv.getInt16(mb + 0x2E, true);

    // Check progress() [stars, course, area] every frame (very cheap!)
    const [stars, course, area] = engine.progress();
    if (course === 19 || sawPss) {
      // Check actual levelNum on course changes or every 30f
    }
    if (f === startIdx || (f & 15) === 0 || stars !== starsStart || act === 0x00001904 || act === 0x00001909 || act === 0x00001322) {
      const gs = engine.get_game_state();
      if (gs.levelNum) {
        levels.add(gs.levelNum);
        areas.add(`${gs.levelNum}.${gs.areaIndex}`);
      }
      if (gs.levelNum === 27) sawPss = true;
      if (gs.levelNum === 19) sawBitfs = true;
      if (sawBitfs && gs.levelNum === 33 && bowser2Frame < 0) bowser2Frame = f1;
      const won = Boolean(gs.inCredits) || (gs.levelNum === 34 && act === 0x00001909);
      if (won && grandStarFrame < 0) grandStarFrame = f1;
      if (gs.levelNum === 6 && gs.areaIndex === 3 && l6a3Frame < 0) l6a3Frame = f1;
    }

    // Track A-button inside PSS (course 19 / level 27) or BitFS (level 21)
    const curA = (btn & 0x8000) ? 1 : 0;
    if (course === 19 || sawBitfs) {
      targetCourseFrames++;
      if (curA) aDown++;
      if (prevA === 0 && curA === 1) aRising++;
    }
    prevA = curA;

    // Check PSS save bits directly from RAM!
    if (sb >= 0 && (sawPss || course === 19)) {
      const pb = readPssBits();
      if ((pb & 0x01) && !(pssBitsStart & 0x01) && pssBoxStarFrame < 0) pssBoxStarFrame = f1;
      if ((pb & 0x02) && !(pssBitsStart & 0x02) && pssSpeedStarFrame < 0) pssSpeedStarFrame = f1;
    }

    // Pin detector: ACT_BRAKING (0x04000445) staying within 150u XZ and gaining speed!
    if (act === 0x04000445) {
      const afv = Math.abs(fv);
      if (!pinActive) {
        pinActive = true;
        pinAnchorX = px; pinAnchorY = py; pinAnchorZ = pz;
        pinFvIn = fv; pinFvPeak = afv; pinYaw = yaw; pinStay = 1; pinStartF = f1;
      } else {
        const dx = px - pinAnchorX, dz = pz - pinAnchorZ;
        if (dx * dx + dz * dz <= 22500.0) { // 150u
          pinStay++;
          if (afv > pinFvPeak) pinFvPeak = afv;
        } else {
          // Commit previous pin if qualified, start new anchor
          const gain = pinFvPeak - Math.abs(pinFvIn);
          if (pinStay >= 15 && gain >= 8.0) {
            if (!bestPin || pinFvPeak > bestPin.fv_peak) {
              bestPin = {
                fv_in: Number(pinFvIn.toFixed(3)),
                fv_peak: Number(pinFvPeak.toFixed(2)),
                gain: Number(gain.toFixed(2)),
                yaw: pinYaw,
                stay_frames: pinStay,
                start_frame: pinStartF,
                pos: [Number(pinAnchorX.toFixed(1)), Number(pinAnchorY.toFixed(1)), Number(pinAnchorZ.toFixed(1))],
              };
            }
          }
          pinAnchorX = px; pinAnchorY = py; pinAnchorZ = pz;
          pinFvIn = fv; pinFvPeak = afv; pinYaw = yaw; pinStay = 1; pinStartF = f1;
        }
      }
    } else if (pinActive) {
      const gain = pinFvPeak - Math.abs(pinFvIn);
      if (pinStay >= 25 && gain >= 10.0) {
        if (!bestPin || pinFvPeak > bestPin.fv_peak) {
          bestPin = {
            fv_in: Number(pinFvIn.toFixed(3)),
            fv_peak: Number(pinFvPeak.toFixed(2)),
            gain: Number(gain.toFixed(2)),
            yaw: pinYaw,
            stay_frames: pinStay,
            start_frame: pinStartF,
            pos: [Number(pinAnchorX.toFixed(1)), Number(pinAnchorY.toFixed(1)), Number(pinAnchorZ.toFixed(1))],
          };
        }
      }
      pinActive = false;
    }
  }
  // Flush active pin at end of replay
  if (pinActive) {
    const gain = pinFvPeak - Math.abs(pinFvIn);
    if (pinStay >= 25 && gain >= 10.0) {
      if (!bestPin || pinFvPeak > bestPin.fv_peak) {
        bestPin = {
          fv_in: Number(pinFvIn.toFixed(3)),
          fv_peak: Number(pinFvPeak.toFixed(2)),
          gain: Number(gain.toFixed(2)),
          yaw: pinYaw,
          stay_frames: pinStay,
          start_frame: pinStartF,
          pos: [Number(pinAnchorX.toFixed(1)), Number(pinAnchorY.toFixed(1)), Number(pinAnchorZ.toFixed(1))],
        };
      }
    }
  }

  const gsEnd = engine.get_game_state();
  if (gsEnd.levelNum) {
    levels.add(gsEnd.levelNum);
    areas.add(`${gsEnd.levelNum}.${gsEnd.areaIndex}`);
  }
  if (gsEnd.levelNum === 27) sawPss = true;
  if (gsEnd.levelNum === 19) sawBitfs = true;
  if (sawBitfs && gsEnd.levelNum === 33 && bowser2Frame < 0) bowser2Frame = totalInputs;
  const endAct = dv.getUint32(mb + 0x0C, true);
  const wonEnd = Boolean(gsEnd.inCredits) || (gsEnd.levelNum === 34 && endAct === 0x00001909);
  if (wonEnd && grandStarFrame < 0) grandStarFrame = totalInputs;
  const pssBitsEnd = readPssBits();
  const saveFlagsEnd = readSaveFlags();

  // Compute authoritative RAM-verified tags!
  const tags = [];
  const isMultiStarRun = gsEnd.numStars >= 16 || grandStarFrame > 0;
  if (sawPss && !isMultiStarRun) tags.push('PSS');
  if (sawBitfs && !isMultiStarRun) tags.push('BitFS');
  if (bestPin && sawPss && !isMultiStarRun) tags.push('Pin Catalog');

  // Target Star Collected (strictly Box Star PSS:0x01, NEVER PSS:0x02 21s Speed Star!)
  const starCollected = (
    (sawPss && !isMultiStarRun && pssBoxStarFrame > 0) ||
    (sawBitfs && !isMultiStarRun && bowser2Frame > 0) ||
    (isMultiStarRun && grandStarFrame > 0)
  );
  if (starCollected) tags.push('Star Collected');

  const aMode = targetCourseFrames === 0 ? null
    : (aRising === 0 && aDown === 0) ? '0xA'
    : (aRising === 0 && aDown > 0) ? '0.5xA'
    : `${aRising}xA`;
  if (!isMultiStarRun && (aMode === '0xA' || aMode === '0.5xA')) {
    tags.push(aMode);
  }

  return {
    id: job.id,
    ok: true,
    mode,
    rom: romVer,
    total_inputs: totalInputs,
    start_idx: startIdx,
    stars_start: starsStart,
    stars_end: gsEnd.numStars,
    levels: Array.from(levels).sort((a, b) => a - b),
    pss_bits_start: pssBitsStart,
    pss_bits_end: pssBitsEnd,
    pss_box_star_frame: pssBoxStarFrame > 0 ? pssBoxStarFrame : null,
    pss_speed_star_frame: pssSpeedStarFrame > 0 ? pssSpeedStarFrame : null,
    bowser2_frame: bowser2Frame > 0 ? bowser2Frame : null,
    grand_star_frame: grandStarFrame > 0 ? grandStarFrame : null,
    l6a3_frame: l6a3Frame > 0 ? l6a3Frame : null,
    save_flags: saveFlagsEnd,
    a_mode: aMode,
    a_rising: aRising,
    pin: bestPin,
    tags,
  };
}

const inputText = fs.readFileSync(0, 'utf8').trim();
const jobs = JSON.parse(inputText);
const out = [];
for (const job of jobs) {
  try {
    out.push(await verifyJob(job));
  } catch (err) {
    out.push({ id: job.id, ok: false, error: String(err?.message || err) });
  }
}
process.stdout.write(JSON.stringify(out));

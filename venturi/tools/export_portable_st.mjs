#!/usr/bin/env node
// Fast Node.js exporter for portable SM64 WASM savestates (.st / SM64PORT) at any frame of an .m64.
// Usage: node export_portable_st.mjs <m64_path> <frame> <jp|us> <out_st_path>
import fs from 'node:fs';
import path from 'node:path';

function writeAtomic(file, bytes) {
  const tmp = `${file}.tmp.${process.pid}`;
  try {
    fs.writeFileSync(tmp, bytes);
    fs.renameSync(tmp, file);
  } finally {
    fs.rmSync(tmp, { force: true });
  }
}

const FRONTEND = '/workspaces/sm64-combined/sm64-viewer/frontend';
const PKG = `${FRONTEND}/node_modules/sm64-binds-frontend/src`;

const { decodeHeadlessWasm } = await import(`${PKG}/scripts/headlessDecode.js`);
const { Sm64HeadlessEngine } = await import(`${PKG}/scripts/sm64/Sm64Headless.js`);
const { hasMupenHeader } = await import(`${PKG}/replay/m64.js`);

const [, , m64Path, frameStr, romVerRaw = 'jp', outPath, baseStPath = '', baseFrameStr = '0'] = process.argv;
if (!m64Path || !frameStr || !outPath) {
  console.error('Usage: node export_portable_st.mjs <m64_path> <frame> <jp|us> <out_st_path> [base_st_path] [base_frame]');
  process.exit(2);
}

const romVer = romVerRaw.toLowerCase() === 'us' ? 'us' : 'jp';
const targetFrame = Number(frameStr);
const baseFrame = Number(baseFrameStr);
if (![targetFrame, baseFrame].every(Number.isSafeInteger) || baseFrame < 0 || baseFrame > targetFrame) {
  throw new RangeError('Invalid replay frame range');
}

const romCandidates =
  romVer === 'jp'
    ? ['/workspaces/sm64-combined/baserom.jp.z64', '/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64']
    : ['/workspaces/sm64-combined/baserom.us.z64', '/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64', '/workspaces/sm64-combined/sm64-binds/baserom.us.z64'];

const romPath = romCandidates.find((p) => fs.existsSync(p));
if (!romPath) {
  console.error(`ROM not found for ${romVer}`);
  process.exit(1);
}

const xoredPath = `${PKG}/scripts/sm64/pkg/sm64_headless.${romVer}.wasm.zip.xor.png`;
const wasmCache = `/tmp/w6_savestates/sm64_headless.${romVer}.wasm`;
fs.mkdirSync('/tmp/w6_savestates', { recursive: true });

let wasmBytes;
if (fs.existsSync(wasmCache)) {
  wasmBytes = fs.readFileSync(wasmCache);
} else {
  const xored = fs.readFileSync(xoredPath);
  const rom = fs.readFileSync(romPath);
  wasmBytes = Buffer.from(await decodeHeadlessWasm(xored, rom));
  writeAtomic(wasmCache, wasmBytes);
}

const SAFE_LAND_MAX_WALK = 3500;
const forceSafeLand = process.env.SM64_SAFE_LAND === '1';

function isUnsafeVisualState(course, area) {
  // area === 0: mid-warp transition (gCurrentArea == NULL, hangs visual engine).
  // course === 8 && area === 1: SSL Area 1 (headless->visual SM64PORT hits WASM table OOB).
  // course === 4: CCM (headless->visual SM64PORT desyncs dynamic objects like snowman).
  return area === 0 || (course === 8 && area === 1) || course === 4;
}

const t0 = Date.now();
const engine = await Sm64HeadlessEngine.create(wasmBytes, romVer);
const initialStartIdx = baseStPath ? baseFrame : 0;
if (initialStartIdx) engine.load_portable_state(fs.readFileSync(baseStPath));

// Frame F is the state after F inputs. Skip the resumed prefix on disk too:
// expanding millions of unused samples into JS objects can exhaust V8's heap.
const fd = fs.openSync(m64Path, 'r');
let st;
let stateFrame = targetFrame;
let resumedFrom = initialStartIdx;
let totalStepped = 0;
try {
  const buf = Buffer.allocUnsafe(256 * 1024);
  const header = buf.subarray(0, fs.readSync(fd, buf, 0, 0x400, 0));
  const offset = hasMupenHeader(header) ? 0x400 : 0;
  const available = Math.floor((fs.fstatSync(fd).size - offset) / 4);
  const inputs = offset ? Math.min(available, header.readUInt32LE(0x18)) : available;
  if (targetFrame > inputs) throw new RangeError('Frame is outside this replay');

  const pad = { button: 0, stick_x: 0, stick_y: 0 };
  const stepRange = (fromFrame, toFrame, trackWindowStart = Infinity) => {
    let f = fromFrame;
    let hubStart = -1;
    let lastHubFrame = -1;
    const segments = [];
    const end = offset + 4 * toFrame;
    for (let pos = offset + 4 * fromFrame; pos < end;) {
      const bytes = Math.min(buf.length, end - pos);
      if (fs.readSync(fd, buf, 0, bytes, pos) !== bytes) throw new Error('Incomplete replay input');
      for (let i = 0; i < bytes; i += 4) {
        pad.button = buf.readUInt16BE(i);
        pad.stick_x = buf.readInt8(i + 2);
        pad.stick_y = buf.readInt8(i + 3);
        engine.step_game(pad);
        f++;
        totalStepped++;
        if (f >= trackWindowStart && f < toFrame) {
          const [, course, area] = engine.progress();
          if (course === 0 && area !== 0) {
            if (lastHubFrame !== f - 1) hubStart = f;
            lastHubFrame = f;
          }
          if (area !== 0) {
            const top = segments[segments.length - 1];
            if (top && top.course === course && top.area === area) {
              top.endFrame = f;
            } else {
              segments.push({ course, area, startFrame: f, endFrame: f });
              if (segments.length > 8) segments.shift();
            }
          }
        }
      }
      pos += bytes;
    }
    return { hubStart, lastHubFrame, segments };
  };

  const pickSafeLand = (trace, endCourse, endArea) => {
    if (trace.lastHubFrame >= 0 && targetFrame - trace.lastHubFrame <= SAFE_LAND_MAX_WALK) {
      return Math.max(trace.hubStart, trace.lastHubFrame - 5);
    }
    for (let i = trace.segments.length - 1; i >= 0; i--) {
      const seg = trace.segments[i];
      if (seg.course === endCourse && seg.area === endArea) continue;
      if (isUnsafeVisualState(seg.course, seg.area)) continue;
      if (targetFrame - seg.endFrame <= SAFE_LAND_MAX_WALK) {
        return Math.max(seg.startFrame, seg.endFrame - 5);
      }
    }
    return null;
  };

  const windowStart = Math.max(0, targetFrame - SAFE_LAND_MAX_WALK);
  let trace = stepRange(initialStartIdx, targetFrame, windowStart);
  const [, endCourse, endArea] = engine.progress();
  const needsSafeLand = forceSafeLand || isUnsafeVisualState(endCourse, endArea);

  if (needsSafeLand && targetFrame > 0) {
    let landFrame = pickSafeLand(trace, endCourse, endArea);
    // If we resumed inside the unsafe course, rescan from frame 0 to find the hub entry.
    if (landFrame === null && initialStartIdx > windowStart && targetFrame < 1_000_000) {
      engine.restart();
      resumedFrom = 0;
      trace = stepRange(0, targetFrame, windowStart);
      landFrame = pickSafeLand(trace, endCourse, endArea);
    }
    if (landFrame !== null && landFrame < targetFrame) {
      engine.restart();
      resumedFrom = 0;
      if (baseStPath && baseFrame > 0 && baseFrame <= landFrame) {
        engine.load_portable_state(fs.readFileSync(baseStPath));
        resumedFrom = baseFrame;
      }
      stepRange(resumedFrom, landFrame);
      stateFrame = landFrame;
    }
  }

  st = engine.export_portable_state();
} finally {
  fs.closeSync(fd);
}
fs.mkdirSync(path.dirname(outPath), { recursive: true });
writeAtomic(outPath, st);
console.log(JSON.stringify({ ok: true, rom: romVer, frame: targetFrame, state_frame: stateFrame, resumed_from: resumedFrom, stepped: totalStepped, bytes: st.length, ms: Date.now() - t0, out: outPath }));

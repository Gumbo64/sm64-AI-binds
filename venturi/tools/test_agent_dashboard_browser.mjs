// Integration check for a temporary dashboard on DASHBOARD_PORT (default 8099) with the W6 clips and a local JP ROM.
// From venturi/ run CHROMIUM_PATH=/tmp/chromium node --test tools/test_agent_dashboard_browser.mjs
// Omit CHROMIUM_PATH on hosts with a working Playwright Chromium installation.
// Set DASHBOARD_DESKTOP_SCREENSHOT to capture the 1440×900 live worker grid.
// Set DASHBOARD_REQUIRE_LIVE=1 to also require live Opus, Dashboard and Neon sessions.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { Agent, get } from 'node:http';
import { createRequire } from 'node:module';
import { createServer, connect } from 'node:net';
import { Transform } from 'node:stream';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const workspace = new URL('../../../', import.meta.url);
const { chromium } = createRequire(new URL('sm64-viewer/frontend/package.json', workspace))('playwright');
const usRom = ['baserom.us.z64', 'sm64-AI-binds/baserom.us.z64']
  .map(path => fileURLToPath(new URL(path, workspace))).find(path => existsSync(path));
const port = Number(process.env.DASHBOARD_PORT || 8099);
const base = 'http://127.0.0.1:' + port;
const defaults = ['bitfs_0xa_puspeed_return_to_bowser2_jp.m64', 'mouth_06_upper_to_pipe_jp.m64'];
const chains = ['demo_c4_to_c5_m0.m64', 'demo_c4_to_c5_m1.m64'];
const heartMovie = 'frame0_bitfs_0xa_heart_hp_jp.m64';
const mouth7 = 'mouth_07_lowspeed_3m_bowser2_jp.m64';
const safeC5 = 'demo_c5dry_safe_jp.m64';
const scratchName = d => /^(?:drysq|spot)_c|^demo_c5_exit_fatal_m[01]\.m64$/.test(d.name);
const milestone = d => d.provenance === 'frame0' &&
  /^\/tmp\/w6_out\/(?:opus_slbb_longcharge|v8_frontier_exports|opus_inverse_tyler_seam1|heart_hp_seed)\/frame0_[^/]+\.m64$/.test(d.path);

// Compare file tokens using the same poll for the DOM and inventory as new exports arrive.
const gallerySnapshot = page => page.evaluate(() => ({
  visible: [...document.querySelectorAll('.demo-row a[download]')].map(link => decodeURIComponent(link.pathname.split('/').pop())),
  names: [...document.querySelectorAll('.demo-row a[download]')].map(link => link.download),
  files: demos.map(({ token, name, path, group, provenance }) => ({ token, name, path, group, provenance })),
}));

async function checkAgents(page) {
  // Sample all DOM nodes and the matching poll at once, even if a worker is restarting.
  const { state, summary, cards } = await page.evaluate(() => ({
    state: agents,
    summary: document.querySelector('#agent-summary').textContent,
    cards: [...document.querySelectorAll('#agents-grid .card')].map(el => ({
      id: el.dataset.agent, name: el.getAttribute('aria-label'), provider: el.dataset.provider,
      badge: el.querySelector('.badge').textContent, model: el.querySelector('.badge').title,
      status: el.querySelector('.status').textContent,
      visible: el.checkVisibility(),
      inGrid: el.getBoundingClientRect().top >= el.parentElement.getBoundingClientRect().top - 1
        && el.getBoundingClientRect().bottom <= el.parentElement.getBoundingClientRect().bottom + 1,
      color: getComputedStyle(el.querySelector('.status')).color,
      colored: [...el.querySelectorAll('.tail .meta > span')].some(tag =>
        getComputedStyle(tag).color !== getComputedStyle(tag.parentNode).color),
      tail: el.querySelector('.tail').textContent,
    })),
  }));
  const live = state.filter(a => a.status === 'running');
  assert.deepEqual(state.slice(0, live.length), live);
  assert.equal(cards.length, state.length);
  assert.equal(new Set(cards.map(c => c.id)).size, cards.length);
  assert.equal(summary, live.length + ' ACTIVE · ' + cards.length + ' TOTAL');
  assert.ok(await page.locator('#agent-summary').isVisible());
  for (const [i, a] of state.entries()) {
    const card = cards[i];
    assert.deepEqual([card.id, card.provider, card.name, card.status], [a.id, a.worker, a.name, a.status]);
    assert.equal(card.model, a.model);
    assert.equal(card.badge, a.worker === 'opencode' ? 'opencode'
      : a.name.startsWith('Astra-') ? a.model.replace(/-astra$/i, '') : a.model);
    assert.equal(card.visible, a.status === 'running' || !live.length, card.name);
    if (a.status === 'running') {
      assert.equal(card.color, 'rgb(52, 211, 153)');
      assert.ok(card.inGrid, card.name + ' is outside the visible roster');
    }
    if (a.tail.length) {
      assert.ok(card.tail.trim() && !card.tail.includes('Waiting for output…'));
      if (a.tail.some(line => /\[(?:user|assistant|tool|result)\]/.test(line))) assert.ok(card.colored, a.name);
    }
    assert.ok(a.tail.length <= 25);
    const log = await page.request.get(base + '/api/log/' + encodeURIComponent(a.id));
    assert.equal(log.status(), 200);
    const expanded = (await log.text()).trim();
    if (a.log_bytes && a.tail.length) assert.ok(expanded, a.name);
    assert.doesNotMatch(expanded, /^.*"type":"(?:session_meta|response_item|event_msg)"/m);
  }
  if (process.env.DASHBOARD_REQUIRE_LIVE) {
    for (const worker of ['claude', 'codex', 'antigravity']) {
      assert.ok(live.some(a => a.worker === worker), 'No live ' + worker + ' session');
    }
    assert.ok(live.some(a => a.worker === 'codex' && a.name.includes('Dashboard')));
    assert.ok(live.some(a => a.worker === 'claude' && /opus/i.test(a.model)));
  }
  console.log(summary, cards.map(c => c.name + '=' + c.status).join(' '));
  const heart = state.find(a => a.demos.some(d => d.name === heartMovie));
  if (heart) {
    const card = page.locator('.card[data-agent="' + heart.id + '"]');
    if (await card.locator('select').inputValue() === heart.demos.find(d => d.name === heartMovie).token) {
      const badge = card.locator('.provenance.frame0');
      assert.equal(await badge.innerText(), 'FRAME-0');
      assert.equal(await badge.evaluate(el => getComputedStyle(el).color), 'rgb(52, 211, 153)');
    }
  }
}

async function waitForGrid(page) {
  await page.waitForFunction(() => {
    const tiles = [...document.querySelectorAll('#viewer-grid iframe')];
    return tiles.length === 2 && tiles.every(f => f.contentWindow.__sm64Embed?.player.playing
      && new URLSearchParams(f.contentWindow.location.search).get('m64') === '/m64/' + f.parentElement.dataset.token);
  });
}

// Keep the extra TCP hop transparent. Forward FIN only after the delayed
// writes have drained, including the last short chunk of a large response.
async function forwardDashboard(t) {
  const sockets = new Set();
  const assets = new Map();
  const proxy = createServer({ allowHalfOpen: true }, client => {
    const server = connect({ host: '127.0.0.1', port, allowHalfOpen: true });
    for (const socket of [client, server]) {
      sockets.add(socket);
      socket.on('close', () => sockets.delete(socket));
      socket.on('error', () => { client.destroy(); server.destroy(); });
    }
    // Count GETs that actually hit the wire. Playwright also reports requests
    // served entirely out of Chromium's memory/disk cache.
    let pending = '';
    client.on('data', data => {
      const requests = (pending + data.toString('latin1')).split('\r\n\r\n');
      pending = requests.pop();
      for (const request of requests) {
        const path = request.match(/^GET (\/sm64-viewer\/assets\/\S+) /)?.[1];
        if (path) assets.set(path, (assets.get(path) || 0) + 1);
      }
    });
    client.pipe(server);
    server.pipe(new Transform({
      transform(chunk, encoding, done) { setTimeout(() => done(null, chunk), 5); },
    })).pipe(client);
  });
  await new Promise(resolve => proxy.listen(0, '127.0.0.1', resolve));
  t.after(() => {
    for (const socket of sockets) socket.destroy();
    proxy.close();
  });
  return { origin: 'http://127.0.0.1:' + proxy.address().port, assets };
}

test('224 concurrent forwarded connections deliver complete bodies with keep-alive and close', { timeout: 60000 }, async t => {
  const { origin } = await forwardDashboard(t);
  const { demos } = await (await fetch(origin + '/api/state')).json();
  const demo = demos.find(d => d.name === chains[0]);
  const cold = demos.find(d => d.name === 'jp120_dag_candidate.m64');
  const heart = demos.find(d => d.name === heartMovie);
  const dist = new URL('sm64-viewer/frontend/dist/', workspace);
  const assets = JSON.parse(readFileSync(new URL('.vite/viewer-assets.json', dist)));
  const stateUrl = '/api/st-for/' + heart.token + '?frame=' + heart.start;
  const state = await fetch(origin + stateUrl);
  assert.equal(state.headers.get('x-sm64-state'), 'playable');
  const bodies = [
    ['/sm64-viewer/', readFileSync(new URL('index.html', dist))],
    ['/m64/' + cold.token, readFileSync(cold.path)],
    [demo.paired_st, readFileSync(demo.path.replace(/\.m64$/, '.st'))],
    [stateUrl, Buffer.from(await state.arrayBuffer())],
    ...assets.map(name => ['/sm64-viewer/' + name, readFileSync(new URL(name, dist))]),
  ].map(([url, body]) => ({ url, length: body.length, hash: createHash('sha256').update(body).digest('hex') }));

  const count = 224;
  const pool = new Agent({ keepAlive: true, maxSockets: count, maxFreeSockets: count });
  t.after(() => pool.destroy());
  async function check({ url, length, hash }, close, reused) {
    const options = { agent: close ? false : pool, headers: { Connection: close ? 'close' : 'keep-alive' } };
    const response = await new Promise((resolve, reject) => get(origin + url, options, resolve).on('error', reject));
    const digest = createHash('sha256');
    let received = 0;
    for await (const chunk of response) {
      received += chunk.length;
      digest.update(chunk);
    }
    assert.equal(response.statusCode, 200, url);
    assert.equal(response.req.reusedSocket, reused, url);
    assert.equal(response.headers.connection === 'close', close, url);
    assert.equal(response.headers['transfer-encoding'], undefined);
    assert.equal(response.headers['content-length'], String(length), url);
    assert.equal(received, length, url);
    assert.equal(digest.digest('hex'), hash, url);
    assert.equal(response.headers['cache-control'], url.startsWith('/sm64-viewer/assets/')
      ? 'public, max-age=31536000, immutable' : 'no-store, no-cache, must-revalidate', url);
  }
  for (const [close, reused] of [[false, false], [false, true], [true, false]]) {
    await Promise.all(Array.from({ length: count }, (_, i) => check(bodies[i % bodies.length], close, reused)));
  }
});

// Several pads may advance between animation frames. Read the action after
// every step of the actual looping player, including the first pad on reset.
function observeReplays() {
  return Promise.all([...document.querySelectorAll('#viewer-grid iframe')].map(frame => new Promise(resolve => {
    const { player } = frame.contentWindow.__sm64Embed;
    const advance = player.advance;
    const seen = new Set(), lava = [];
    let end;
    player.advance = function () {
      advance.call(this);
      const { engine, state, frame } = this;
      const action = engine.mem_view(engine.game._get_mario_state() + 12, 4).getUint32(0, true);
      if (action === 0x010208B7) lava.push(frame); // ACT_LAVA_BOOST
      if (frame === this.pads.length) end = [state.levelNum, state.areaIndex];
      seen.add(frame);
      if (seen.size === this.pads.length) {
        this.advance = advance;
        resolve({ frames: seen.size, lava, end });
      }
    };
  })));
}

async function checkTile(tile, demo) {
  const frame = tile.locator('iframe');
  // A reused tile switches clips with postMessage and replaceState.
  const query = new URLSearchParams(await frame.evaluate(el => el.contentWindow.location.search));
  assert.ok(query.get('m64').endsWith(demo.name));
  assert.equal(query.get('state'), demo.paired_st);
  assert.equal(query.get('p0'), String(demo.phases.before_end));
  assert.equal(query.get('p1'), String(demo.phases.inside_end));
  assert.equal(await tile.locator('.provenance.edited').innerText(), 'EDITED SAVE STATE');
  assert.equal(await tile.locator('.funnel-what').innerText(), demo.funnel_what);
  assert.equal(await tile.locator('.funnel-what').getAttribute('title'), demo.funnel_what);
  const body = tile.frameLocator('iframe');
  const bar = body.locator('.game-tile-progress');
  const track = await bar.evaluate(el => {
    const style = getComputedStyle(el);
    return {
      height: style.height, zones: style.backgroundImage,
      stops: ['--p0', '--p1'].map(key => parseFloat(style.getPropertyValue(key))),
      markers: ['::before', '::after'].map(pseudo => getComputedStyle(el, pseudo).width),
    };
  });
  assert.equal(track.height, '4px');
  assert.equal(new Set(track.zones.match(/rgb\([^)]+\)/g)).size, 3);
  assert.deepEqual(track.markers, ['1px', '1px']);
  assert.deepEqual(track.stops, [demo.phases.before_end, demo.phases.inside_end].map(f => 100 * f / demo.inputs));
  const before = await bar.evaluate(el => el.firstElementChild.style.transform);
  const canvas = body.locator('canvas.game-canvas');
  await canvas.click();
  await frame.evaluate((el, before) => new Promise((resolve, reject) => {
    const bar = el.contentDocument.querySelector('.game-tile-progress > div');
    const deadline = performance.now() + 3000;
    function check() {
      if (bar.style.transform !== before) return resolve();
      if (performance.now() >= deadline) return reject(new Error('Replay progress stalled'));
      requestAnimationFrame(check);
    }
    check();
  }), before);
  const png = await canvas.screenshot();
  const result = await canvas.evaluate(async (el, bytes) => {
    const gl = el.getContext('webgl2') || el.getContext('webgl');
    const player = window.__sm64Embed.player;
    // Sample rendered pixels from the compositor, since WebGL may discard its drawing buffer.
    const image = await createImageBitmap(await (await fetch('data:image/png;base64,' + bytes)).blob());
    const ctx = new OffscreenCanvas(image.width, image.height).getContext('2d');
    ctx.drawImage(image, 0, 0);
    const pixels = ctx.getImageData(0, 0, image.width, image.height).data;
    return {
      live: gl && !gl.isContextLost(),
      resolution: [gl.drawingBufferWidth, gl.drawingBufferHeight],
      colors: new Set(new Uint32Array(pixels.buffer)).size,
      sound: player.audio,
      audioState: player.engine.game?.SDL2?.audioContext?.state,
    };
  }, png.toString('base64'));
  assert.ok(result.live && result.colors > 100, 'Expected a non-blank WebGL tile');
  assert.deepEqual(result.resolution, [320, 240]);
  assert.equal(result.sound, false);
  assert.notEqual(result.audioState, 'running');
}

// Register after the dashboard's own handler, before any tile can finish booting.
function recordPhases() {
  if (window !== window.top) {
    new MutationObserver(() => {
      const text = document.querySelector('.game-tile [role="status"]')?.textContent;
      if (text && text !== 'Loading replay…') window.top.tileErrors.push(text);
    }).observe(document, { subtree: true, childList: true, characterData: true });
    return;
  }
  window.tileErrors = [];
  window.phases = [];
  window.addEventListener('DOMContentLoaded', () => window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.data?.type !== 'sm64-tile-phase') return;
    const iframe = [...document.querySelectorAll('iframe')].find(f => f.contentWindow === event.source);
    if (!iframe) return;
    const pill = iframe.parentElement.querySelector('.phase-pill');
    const fill = iframe.contentDocument.querySelector('.game-tile-progress > div');
    window.phases.push({
      ...event.data, tile: iframe.parentElement.dataset.token || 'player',
      label: pill?.hidden ? null : pill?.textContent, color: iframe.contentWindow.getComputedStyle(fill).backgroundColor,
    });
  }));
}

async function monitoredPage(t, origin) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ['--no-zygote', '--enable-webgl', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  const pending = new Set();
  page.on('request', r => { if (r.url().startsWith(origin + '/')) pending.add(r); });
  page.on('requestfinished', r => pending.delete(r));
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('requestfailed', request => {
    pending.delete(request);
    errors.push(request.url() + ' ' + request.failure().errorText);
  });
  page.on('response', r => {
    if (r.status() >= 400) errors.push(r.status() + ' ' + r.url());
    if (!r.url().startsWith(origin + '/')) return;
    const path = new URL(r.url()).pathname;
    const expected = path.startsWith('/sm64-viewer/assets/')
      ? 'public, max-age=31536000, immutable' : 'no-store, no-cache, must-revalidate';
    if (r.headers()['cache-control'] !== expected) errors.push('Bad Cache-Control for ' + path);
  });
  return { page, pending, errors };
}

async function openDashboard(t, origin) {
  const { page, pending, errors } = await monitoredPage(t, origin);
  // Install the ROM only in the throwaway browser profile, using the viewer's regular file picker.
  await page.goto(origin + '/sm64-viewer/');
  const picker = page.locator('input[accept=".z64"]').first();
  await picker.setInputFiles(fileURLToPath(new URL('baserom.jp.z64', workspace)));
  await picker.waitFor({ state: 'detached' });
  // Latest follows live workers. A US replay can enter the grid on any poll.
  if (usRom) {
    await page.getByRole('button', { name: '+ US', exact: true }).click();
    await page.getByRole('dialog').locator('input[accept=".z64"]').setInputFiles(usRom);
    await page.getByRole('dialog').waitFor({ state: 'detached' });
  }
  // The ROM picker itself can already have reached networkidle. Let the
  // replay gallery finish its progress request before navigating away.
  await page.locator('.star-chart svg').first().waitFor();
  await page.waitForLoadState('networkidle');
  await page.addInitScript(recordPhases);
  const initial = page.waitForResponse(origin + '/api/state');
  await page.goto(origin);
  const { demos, agents } = await (await initial).json();
  async function checkDownloads() {
    // Live polling continues throughout playback. Check each response has
    // actually finished at the next poll boundary, including cached assets.
    await page.waitForEvent('requestfinished', r => r.url() === origin + '/api/state');
    assert.deepEqual([...pending].map(r => r.url()), [], 'unfinished dashboard requests');
    assert.deepEqual(await page.evaluate(() => window.tileErrors), []);
    assert.deepEqual(errors, []);
  }
  return { page, demos, agents, checkDownloads };
}

test('GPU meter tracks utilization without temperature and shows adjacent VRAM usage', async t => {
  const { page, errors } = await monitoredPage(t, base);
  const { system, gcp } = await (await fetch(base + '/api/state')).json();
  system.gpu = {
    available: true, name: 'RTX 4080', util_pct: 42, temp_c: 48, power_w: 125.5,
    vram_used_mb: 4198, vram_total_mb: 16376,
  };
  await page.route(base + '/api/state', route => route.fulfill({
    headers: { 'Cache-Control': 'no-store, no-cache, must-revalidate' },
    json: { agents: [], system, gcp, demos: [], featured: [] },
  }));
  await page.goto(base);
  await page.waitForSelector('#poll-pill.good');
  const gpu = page.locator('#metrics [data-metric="GPU"]');
  const vram = page.locator('#metrics [data-metric="VRAM"]');
  assert.ok(await gpu.locator('b').isVisible());
  assert.ok(await vram.locator('b').isVisible());
  assert.equal(await vram.locator('b').innerText(), '4.1/16 GB');
  for (const usage of [42, 0, 100]) {
    system.gpu.util_pct = usage;
    await page.evaluate(() => poll());
    assert.equal(await gpu.locator('b').innerText(), usage + '%');
    assert.equal(await gpu.locator('.track i').evaluate(el => el.style.width), usage + '%');
    assert.doesNotMatch(await gpu.innerText(), /°C/);
  }
  await page.setViewportSize({ width: 1101, height: 800 });
  system.gpu.vram_used_mb = 16284;
  await page.evaluate(() => poll());
  assert.equal(await vram.locator('b').innerText(), '15.9/16 GB');
  assert.equal((await vram.boundingBox()).height, (await gpu.boundingBox()).height, 'VRAM should stay on one line');
  system.gpu = { available: false };
  await page.evaluate(() => poll());
  assert.equal(await gpu.locator('b').innerText(), 'N/A');
  assert.equal(await vram.locator('b').innerText(), 'N/A');
  assert.deepEqual(errors, []);
});

test('Six live workers lead three idle Neons and a ninth live worker fits without scrolling', async t => {
  const { page, errors } = await monitoredPage(t, base);
  const { system, gcp } = await (await fetch(base + '/api/state')).json();
  const agent = (name, worker, status = 'running') => ({
    id: name, name, worker, status, model: worker === 'codex' ? 'gpt-6.3-astra' : worker,
    color: '#34d399', worktree: '', age_s: 15, log_bytes: 0, tail: [], demos: [],
    commits: [], dirty: [], new_commit_count: 0,
  });
  const live = [
    ...['ParetoBullySpeed', 'BitFS-PoleFix', 'ReverseDirectives-v2', 'SLBB-ChargeDirective']
      .map(job => agent('Astra-' + job, 'codex')),
    agent('Opus-ClosedLoopRazor', 'claude'), agent('Opus-LongCharge', 'claude'),
  ];
  const idle = [1, 2, 3].map(n => agent('Neon-' + n, 'antigravity', 'idle'));
  // Deliberately send stale records first, then change status on existing DOM nodes.
  let roster = [...idle, ...live];
  await page.route(base + '/api/state', route => route.fulfill({
    headers: { 'Cache-Control': 'no-store, no-cache, must-revalidate' },
    json: { agents: roster, system, gcp, demos: [], featured: [] },
  }));
  await page.goto(base);
  await page.waitForSelector('#poll-pill.good');
  const grid = page.locator('#agents-grid');
  const toggle = page.locator('#inactive-toggle');
  const check = async (expected, count) => {
    assert.equal(await page.locator('#agent-summary').innerText(), count);
    assert.deepEqual(await grid.locator('.card:visible h3').allTextContents(), expected.map(a => a.name));
    assert.ok(await grid.evaluate(el => {
      const bounds = el.getBoundingClientRect();
      return [...el.querySelectorAll('.card:not([hidden])')].every(card => {
        const box = card.getBoundingClientRect(), name = card.querySelector('h3');
        return box.top >= bounds.top - 1 && box.bottom <= bounds.bottom + 1 && box.height > 0
          && name.scrollWidth <= name.clientWidth;
      });
    }), 'Each visible worker and its full name should fit in the grid');
  };
  await check(live, '6 ACTIVE · 9 TOTAL');
  assert.equal(await toggle.innerText(), 'Inactive (3)');
  await toggle.click();
  assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
  await check([...live, ...idle], '6 ACTIVE · 9 TOTAL');
  await toggle.click();
  const nine = [...live, agent('Astra-Dashboard-Pass12', 'codex'), agent('OpenCode-Live', 'opencode'),
    { ...idle[0], status: 'running' }];
  roster = [...idle.slice(1), ...nine];
  await page.evaluate(() => poll());
  await check(nine, '9 ACTIVE · 11 TOTAL');
  assert.equal(await grid.locator('.card').count(), 11);
  await page.setViewportSize({ width: 1280, height: 800 });
  assert.ok(await page.locator('#agent-summary').isVisible());
  assert.ok(await grid.evaluate(el => el.scrollHeight === el.clientHeight));
  roster = idle;
  await page.evaluate(() => poll());
  assert.equal(await page.locator('#agent-summary').innerText(), '0 ACTIVE · 3 TOTAL');
  assert.equal(await grid.locator('.card:visible').count(), 3);
  assert.ok(await toggle.isHidden());
  assert.deepEqual(errors, []);
});

test('All live providers lead the grid with green status and color-coded logs', { timeout: 30000 }, async t => {
  const { page, agents, demos, checkDownloads } = await openDashboard(t, base);
  await waitForGrid(page);
  await checkAgents(page);
  // New exports can appear between polls. Check each published token in both views.
  for (const demo of demos.filter(d => d.group === 'Opus')) {
    const row = page.locator('.demo-row').filter({ has: page.locator('a[href="/m64/' + demo.token + '"]') });
    assert.equal(await row.count(), 1, demo.name);
    const badge = demo.paired_st ? 'EDITED SAVE STATE' : demo.provenance_label;
    assert.equal(await row.locator('.provenance').innerText(), badge);
    for (const a of agents.filter(a => a.demos.some(d => d.token === demo.token))) {
      const option = page.locator('.card[data-agent="' + a.id + '"] .controls option[value="' + demo.token + '"]');
      assert.ok((await option.textContent()).includes('[' + badge + ']'), demo.name);
    }
  }
  await checkDownloads();
  assert.deepEqual(await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]),
    [1440, 900]);
  if (process.env.DASHBOARD_DESKTOP_SCREENSHOT) {
    await page.getByRole('button', { name: 'Funnels', exact: true }).click();
    await page.screenshot({ path: process.env.DASHBOARD_DESKTOP_SCREENSHOT });
  }
  // Exercise arrival, promotion, overflow and removal between two state polls.
  const changed = await page.evaluate(() => {
    const current = agents, grid = document.querySelector('#agents-grid');
    const added = { ...current[0], id: 'new-open', worker: 'opencode', model: 'opencode',
      name: 'OpenCode-New', status: 'running', demos: [], latest_replay: null };
    agents = [added, ...current];
    renderAgents();
    renderReplays();
    const first = grid.firstElementChild;
    const arrival = first.dataset.agent === added.id && first.querySelector('.watch').disabled
      && document.querySelector('#agent-summary').textContent ===
        agents.filter(a => a.status === 'running').length + ' ACTIVE · ' + agents.length + ' TOTAL'
      && document.documentElement.scrollHeight === innerHeight
      && grid.scrollHeight === grid.clientHeight;
    agents = [...current, { ...added, status: 'done' }];
    renderAgents();
    const moved = grid.lastElementChild === first && first.hidden && first.querySelector('.status').textContent === 'done';
    agents = current;
    renderAgents();
    renderReplays();
    return { arrival, moved, removed: !first.isConnected && grid.childElementCount === current.length };
  });
  assert.deepEqual(changed, { arrival: true, moved: true, removed: true });
});

test('All gallery tabs use distinct movies and exclude work files and seed copies', { timeout: 45000 }, async t => {
  const { page, demos, agents, checkDownloads } = await openDashboard(t, base);
  await waitForGrid(page);
  const hashes = new Map();
  for (const demo of demos) {
    if (demo.path.startsWith('/tmp/w6_out/')) {
      assert.doesNotMatch(demo.path, /\/(?:ckpt|census|w[^/]*_inspect|live|heart-live|smoke[^/]*|snapshots|run)\//i);
      assert.doesNotMatch(demo.path, /\/gcp\/[^/]+\/best\.m64$/i);
      assert.doesNotMatch(demo.path, /\/(?:astra|opus)_[^/]+\/(?:v\d+|probe)-[^/]+\.m64$/i);
    }
    // Hash every byte without buffering a whole long movie in Playwright.
    const response = await fetch(base + '/m64/' + demo.token);
    assert.equal(response.status, 200, demo.path);
    const hash = createHash('sha256');
    let size = 0;
    for await (const chunk of response.body) {
      hash.update(chunk);
      size += chunk.byteLength;
    }
    assert.equal(size, Number(response.headers.get('content-length')), demo.path);
    const digest = hash.digest('hex');
    assert.ok(!hashes.has(digest), demo.path + ' duplicates ' + hashes.get(digest));
    hashes.set(digest, demo.path);
    if (demo.group === 'Funnel Mouths') {
      assert.equal(demo.path, '/tmp/w6_out/funnel_demos/' + demo.name);
      assert.ok(demo.playable && demo.paired_st, demo.path);
    }
  }
  const milestones = demos.filter(milestone).map(d => d.path);
  for (const path of [
    'opus_slbb_longcharge/frame0_bitfs_0xa_slbb_193fv_f41961_jp.m64',
    'opus_slbb_longcharge/frame0_bitfs_0xa_slbb_188fv_f36219_jp.m64',
    'v8_frontier_exports/frame0_bitfs_0xa_drydeliver_f6054_jp.m64',
    'opus_inverse_tyler_seam1/frame0_heart_reenter_tyler0214_squishpose_jp.m64',
    'heart_hp_seed/frame0_bitfs_0xa_heart_hp_f5960_jp.m64',
  ]) assert.ok(milestones.includes('/tmp/w6_out/' + path), path);
  const scratch = demos.filter(scratchName);
  assert.ok(scratch.length && scratch.every(d => d.group === 'Scratch' && d.playable));
  const publicTokens = new Set(demos.filter(d => d.group !== 'Scratch').map(d => d.token));
  // Latest pins the exact worker copy even when another copy won gallery deduplication.
  for (const { latest_replay: latest, demos: choices } of agents) {
    if (latest) {
      assert.equal(choices[0].token, latest.token);
      assert.ok(choices[0].playable);
      assert.equal(latest.viewer_params.start, latest.start);
      if (latest.start) assert.equal(latest.viewer_params.state, '/api/st-for/' + latest.token + '?frame=' + latest.start);
    }
    assert.ok(choices.slice(latest ? 1 : 0).every(d => publicTokens.has(d.token)));
  }
  assert.deepEqual((await page.locator('#demo-tabs button').allTextContents()).slice(0, 4), ['Latest', 'ALL', 'Unwatched', 'Funnels']);
  const counts = {};
  for (const tab of await page.locator('#demo-tabs button').all()) {
    await tab.click();
    const { visible, names, files } = await gallerySnapshot(page);
    const label = await tab.textContent();
    counts[label] = visible.length;
    assert.deepEqual(names.filter(name => /^(?:v[135]-(?:heart|dry9)|ck1)\.m64$/i.test(name)), [], label);
    const scratchTokens = files.filter(d => d.group === 'Scratch').map(d => d.token);
    if (label === 'Scratch') assert.deepEqual(visible, scratchTokens);
    else assert.deepEqual(visible.filter(token => scratchTokens.includes(token)), [], label);
    if (label === 'Frame-0') assert.deepEqual(visible, files.filter(milestone).map(d => d.token));
    if (label === 'Funnels') {
      assert.deepEqual(visible, files.filter(d => d.group === 'Funnel Mouths').map(d => d.token));
      assert.equal(names[0], safeC5);
      assert.equal(await page.locator('#demo-list button[data-token]').count(), visible.length);
    }
  }
  await checkDownloads();
  console.log(hashes.size, 'unique SHA-256 digests, no work files, tab counts', counts);
});

test('long BitFS movies play and jump at absolute frames beyond ten million', { timeout: 60000 }, async t => {
  const { page, demos, checkDownloads } = await openDashboard(t, base);
  const demo = demos.find(d => d.name === 'frame0_9500_tier2_eastplat_jp.m64');
  if (!demo) return t.skip('Long BitFS fixture unavailable');
  await waitForGrid(page);
  const { token, start, inputs } = demo;
  assert.equal(start, inputs - 250);
  assert.ok(start > 10_000_000);
  const jump = page.locator('#jump-frame');
  const watch = page.locator('#demo-list button[data-token="' + token + '"]');
  for (const frame of [start, start + 100, start]) {
    const state = '/api/st-for/' + token + '?frame=' + frame;
    const snapshot = page.waitForResponse(base + state);
    const suffix = page.waitForResponse(base + '/api/pads-for/' + token + '?frame=' + frame);
    if (await jump.isHidden()) await watch.click();
    else {
      await jump.fill(String(frame));
      await jump.press('Enter');
    }
    assert.equal((await snapshot).headers()['x-sm64-state'], 'playable');
    assert.equal((await suffix).headers()['content-length'], String(4 * (inputs - frame)));
    assert.equal(await jump.inputValue(), String(frame));
    assert.equal(await jump.getAttribute('max'), String(inputs - 1));
    const url = new URL(await page.locator('#open-tab-btn').getAttribute('href'), base);
    assert.equal(url.searchParams.get('state'), state);
    assert.equal(url.searchParams.get('start'), String(frame));
    await page.waitForFunction(({ frame, inputs }) => {
      const w = document.querySelector('#viewer-frame').contentWindow;
      const p = w.__sm64Embed?.player;
      return new URLSearchParams(w.location.search).get('start') === String(frame)
        && p?.playing && !p.seeking && p.pads.length === inputs && p.frame > frame
        && p.state.levelNum === 19 && p.state.areaIndex === 1;
    }, { frame, inputs });
  }
  await checkDownloads();
});

test('Funnels show live ranges, play silently and share watched history across the dashboard', { timeout: 60000 }, async t => {
  const { page, demos, checkDownloads } = await openDashboard(t, base);
  // The live gallery can grow between polls. Follow the original route by
  // filename and use the movie tokens to locate its rows even after a reload.
  const funnels = demos.filter(d => d.group === 'Funnel Mouths' &&
    (/^mouth_(?:01b?|0[2-6])_/.test(d.name) || chains.includes(d.name) || d.name === mouth7));
  assert.deepEqual(funnels.map(d => d.name.match(/^mouth_(\d+b?)_/)?.[1] || d.name),
    ['01', '01b', '02', '03', '04', '05', ...chains, '06', '07']);
  await waitForGrid(page);
  const tiles = page.locator('#viewer-grid .screen');
  // The live roster opens on Latest. Pin both known clips before observing their loops.
  for (const [index, name] of defaults.entries()) {
    const picker = tiles.nth(index).locator('select');
    assert.equal(await picker.inputValue(), 'latest');
    await picker.selectOption(demos.find(d => d.name === name).token);
  }
  await waitForGrid(page);
  const replays = page.evaluate(observeReplays);
  assert.deepEqual(await tiles.locator('.demo-choice .clip').allTextContents(),
    ['PUSpeed Return → Bowser 2', 'Upper Deck → Bowser 2 Pipe']);
  for (const [index, name] of defaults.entries()) await checkTile(tiles.nth(index), demos.find(d => d.name === name));
  assert.ok(await page.evaluate(() => {
    const grid = document.querySelector('#agents-grid');
    return document.documentElement.scrollHeight === innerHeight && document.documentElement.scrollWidth === innerWidth
      && [...document.querySelectorAll('.screen-head .demo-choice .clip')].every(el => el.scrollWidth <= el.clientWidth)
      && grid.scrollHeight === grid.clientHeight && [...grid.querySelectorAll('.card:not([hidden]) .tail')].every(el =>
        el.getBoundingClientRect().bottom <= innerHeight && el.scrollHeight - el.clientHeight - el.scrollTop <= 1);
  }));

  await page.getByRole('button', { name: 'Funnels', exact: true }).click();
  const rows = page.locator('.demo-row');
  const rowFor = demo => rows.filter({ has: page.locator('button[data-token="' + demo.token + '"]') });
  const names = await rows.locator('a[download]').evaluateAll(links => links.map(a => a.download));
  const route = funnels.map(d => d.name);
  assert.deepEqual(names.filter(name => route.includes(name)), route);
  for (const demo of funnels) {
    const row = rowFor(demo);
    const { before_end: p0, inside_end: p1, after_end: total } = demo.phases;
    assert.equal(total, demo.inputs);
    assert.equal(await row.locator('.demo-name').evaluate(el => el.firstChild.textContent), demo.funnel_title);
    assert.equal(await row.locator('.provenance.edited').innerText(), 'EDITED SAVE STATE');
    assert.equal(await row.locator('.funnel-what').innerText(), demo.funnel_what);
    const frames = n => n.toLocaleString('en-US') + 'f';
    assert.equal(await row.locator('.phase-split').textContent(), p0 === 0 && p1 < total
      ? 'In Funnel 0–' + frames(p1) + ' · After Range ' + p1.toLocaleString('en-US') + '–' + frames(total)
      : 'Before ' + frames(p0) + ' · In Funnel ' + frames(p1-p0) + ' · After ' + frames(total-p1));
    if (chains.includes(demo.name)) {
      assert.match(demo.funnel_title, /9×/);
      assert.equal(await row.locator('.credit').textContent(), 'Neon #2 · ' + Math.round(total/30) + 's');
    }
    assert.equal(await row.getByRole('button', { name: '▶ Watch' }).getAttribute('data-token'), demo.token);
  }
  assert.ok(await page.locator('#demo-list').evaluate(el => {
    const route = [...el.querySelectorAll('.demo-row')].slice(0, 8);
    return route.every(row => row.getBoundingClientRect().bottom <= el.getBoundingClientRect().bottom + 1)
      && el.scrollWidth === el.clientWidth;
  }));
  assert.deepEqual(await replays, [
    { frames: 144, lava: [], end: [33, 1] },
    { frames: 100, lava: [], end: [33, 1] },
  ]);

  // A complete loop must send exactly one message per phase, including the reset.
  const pu = demos.find(d => d.name === defaults[0]);
  await page.waitForFunction(token => window.phases.filter(p => p.tile === token).length >= 4, pu.token);
  const loop = await page.evaluate(token => window.phases.filter(p => p.tile === token).slice(0, 4), pu.token);
  assert.deepEqual(loop.map(p => [p.phase, p.label, p.color, p.total]), [
    ['before', 'BEFORE', 'rgb(148, 163, 184)', 144],
    ['inside', 'IN FUNNEL', 'rgb(56, 189, 248)', 144],
    ['after', 'AFTER RANGE', 'rgb(16, 185, 129)', 144],
    ['before', 'BEFORE', 'rgb(148, 163, 184)', 144],
  ]);
  for (const { phase, frame } of loop) assert.equal(phase, frame < 10 ? 'before' : frame < 85 ? 'inside' : 'after');

  const pipe = funnels.find(d => d.name === defaults[1]);
  await page.waitForFunction(token => window.phases.filter(p => p.tile === token).length >= 3, pipe.token);
  const pipeLoop = await page.evaluate(token => window.phases.filter(p => p.tile === token).slice(0, 3), pipe.token);
  assert.deepEqual(pipeLoop.map(p => [p.phase, p.label, p.total]), [
    ['inside', 'IN FUNNEL', 100], ['after', 'AFTER RANGE', 100], ['inside', 'IN FUNNEL', 100],
  ]);
  for (const { phase, frame } of pipeLoop) assert.equal(phase, frame < 85 ? 'inside' : 'after');
  if (process.env.DASHBOARD_SCREENSHOT) {
    await page.setViewportSize({ width: 1920, height: 1080 });
    assert.ok(await page.locator('#demo-list').evaluate(el => el.scrollHeight <= el.clientHeight));
    await page.waitForFunction(() => {
      const [pu, pipe] = [...document.querySelectorAll('#viewer-grid iframe')].map(f => f.contentWindow.__sm64Embed.player.frame);
      return pu >= 63 && pu < 76 && pipe >= 8 && pipe < 65;
    });
    await page.screenshot({ path: process.env.DASHBOARD_SCREENSHOT });
    await page.setViewportSize({ width: 1440, height: 900 });
  }

  // Both default clips are already watched. Use another funnel for the NEW check.
  const row = rowFor(funnels[2]);
  const token = await row.locator('button').getAttribute('data-token');
  const options = page.locator('option[value="' + token + '"]');
  assert.equal(await row.locator('.new').count(), 1);
  assert.ok((await options.allTextContents()).some(text => text.includes('NEW')));
  await row.locator('button').click();
  assert.equal(await row.locator('.new').count(), 0);
  assert.ok((await options.allTextContents()).every(text => !text.includes('NEW')));
  await page.waitForFunction(() => document.querySelector('#viewer-frame').contentWindow.__sm64Embed?.player.playing);
  await page.waitForFunction(() => window.phases.some(p => p.tile === 'player' && p.label === 'IN FUNNEL'));
  await rowFor(pipe).locator('button').click();
  assert.equal(await page.locator('#now-playing-sub').innerText(), pipe.funnel_what);
  await page.waitForFunction(() => window.phases.some(p => p.tile === 'player' && p.label === 'AFTER RANGE'));
  assert.ok(!await page.evaluate(() => window.phases.some(p => p.tile === 'player' && p.phase === 'before')));
  // Verify a poll cannot restore NEW. Reload between polls to avoid cancelling an in-flight request.
  await checkDownloads();
  assert.equal(await row.locator('.new').count(), 0);
  await page.reload();
  await waitForGrid(page);
  assert.equal(await row.count(), 1);
  assert.equal(await row.locator('.new').count(), 0);

  const next = rowFor(funnels[3]);
  assert.equal(await next.locator('.new').count(), 1);
  const nextToken = await next.locator('button').getAttribute('data-token');
  const picker = tiles.filter({ has: page.locator('option[value="' + nextToken + '"]') }).first().locator('select');
  await picker.selectOption(nextToken);
  assert.equal(await next.locator('.new').count(), 0);
  await waitForGrid(page);
  // A zero-length tail must never flash AFTER RANGE just before a reset.
  const { before_end, inside_end, after_end } = funnels[3].phases;
  if (before_end === 0 && inside_end === after_end) {
    await page.waitForFunction(token => {
      const frame = document.querySelector('.screen[data-token="'+token+'"] iframe').contentWindow.__sm64Embed.player.frame;
      const wrapped = frame < window.previousFrame;
      window.previousFrame = frame;
      return wrapped;
    }, nextToken);
    const labels = await page.evaluate(token => window.phases.filter(p => p.tile === token).map(p => p.label), nextToken);
    assert.deepEqual(labels, ['IN FUNNEL']);
  }
  await page.locator('#mark-all').click();
  await page.getByRole('button', { name: 'Unwatched', exact: true }).click();
  assert.equal(await page.locator('.demo-row').count(), 0);
  await checkDownloads();
});

test('C5 dry safe exit uses the edited pair and crosses the exact 52f boundary', { timeout: 45000 }, async t => {
  const { page, demos, checkDownloads } = await openDashboard(t, base);
  await waitForGrid(page);
  const copies = demos.filter(d => d.name === safeC5);
  assert.equal(copies.length, 1);
  const [demo] = copies;
  assert.equal(demo.path, '/tmp/w6_out/funnel_demos/' + safeC5);
  assert.equal(demo.title, 'C5 Dry Safe Exit (18.45k → 55.1k, 2176 HP)');
  assert.equal(demo.group, 'Funnel Mouths');
  assert.equal(demo.inputs, 460);
  assert.deepEqual(demo.phases, { before_end: 0, inside_end: 52, after_end: 460 });
  assert.ok(!demos.some(d => d.title === 'Unreached GCP seed copy'));
  const fatal = demos.filter(d => d.name.startsWith('demo_c5_exit_fatal_'));
  assert.equal(fatal.length, 2);
  assert.ok(fatal.every(d => d.title === 'Diagnostic: Fatal C5 Exit (Lava Death Proof)'));
  for (const tab of ['W6', 'Funnels']) {
    await page.getByRole('button', { name: tab, exact: true }).click();
    const { visible, files } = await gallerySnapshot(page);
    assert.deepEqual(files.filter(d => scratchName(d) && visible.includes(d.token)), [], tab);
  }
  const row = page.locator('.demo-row').first();
  assert.equal(await row.locator('.demo-name').evaluate(el => el.firstChild.textContent), demo.title);
  assert.equal(await row.locator('.provenance').innerText(), 'EDITED SAVE STATE');
  const split = row.locator('.phase-split');
  assert.equal(await split.textContent(), 'In Funnel 0–52f · After Range 52–460f');
  assert.ok(await split.evaluate(el => new Set(getComputedStyle(el).backgroundImage.match(/rgb\([^)]+\)/g)).size === 3));
  await row.getByRole('button', { name: '▶ Watch' }).click();
  const frame = page.locator('#viewer-frame');
  await page.waitForFunction(() => document.querySelector('#viewer-frame').contentWindow.__sm64Embed?.player.playing);
  assert.equal(await page.locator('#now-playing .provenance').textContent(), 'EDITED SAVE STATE');
  const params = new URL(await frame.getAttribute('src'), base).searchParams;
  assert.equal(params.get('state'), demo.paired_st);
  assert.deepEqual(['p0', 'p1', 'start'].map(k => params.get(k)), ['0', '52', '0']);
  const progress = page.frameLocator('#viewer-frame').locator('.game-tile-progress');
  const stops = await progress.evaluate(el => {
    const css = getComputedStyle(el);
    return [new Set(css.backgroundImage.match(/rgb\([^)]+\)/g)).size,
      ...['--p0', '--p1'].map(key => parseFloat(css.getPropertyValue(key)))];
  });
  assert.deepEqual(stops, [3, 0, 100 * 52 / 460]);
  const end = await frame.evaluate(el => new Promise(resolve => {
    const player = el.contentWindow.__sm64Embed.player, advance = player.advance;
    player.advance = function () {
      advance.call(this);
      if (!this.ended) return;
      this.advance = advance;
      const action = this.engine.mem_view(this.engine.game._get_mario_state() + 12, 4).getUint32(0, true);
      resolve([this.frame, this.state.health, action]);
    };
  }));
  assert.deepEqual(end, [460, 2176, 0x0c400201]); // ACT_IDLE
  await page.waitForFunction(() => window.phases.filter(p => p.tile === 'player').length >= 3);
  const phases = await page.evaluate(() => window.phases.filter(p => p.tile === 'player').slice(0, 3));
  assert.deepEqual(phases.map(p => [p.label, p.total]), [['IN FUNNEL', 460], ['AFTER RANGE', 460], ['IN FUNNEL', 460]]);
  for (const p of phases) assert.equal(p.phase, p.frame < 52 ? 'inside' : 'after');
  await checkDownloads();
});

test('Only movies appear in the gallery and Spinning Heart plays from f3800 to P84', { timeout: 120000 }, async t => {
  const { page, demos, agents, checkDownloads } = await openDashboard(t, base);
  for (const d of [...demos, ...agents.flatMap(a => a.demos)]) {
    assert.equal(d.kind, 'm64');
    assert.match(d.path, /\.m64$/);
    assert.ok(!d.path.startsWith('/tmp/w6_savestates/'));
    if (d.playable) assert.ok(d.inputs > 0 && (d.provenance === 'frame0' || d.paired_st), d.name);
  }
  await waitForGrid(page);
  assert.doesNotMatch((await page.locator('#demo-tabs button').allTextContents()).join(' '), /States|Savestates/i);
  const heart = demos.find(d => d.name === heartMovie);
  assert.deepEqual([heart.title, heart.inputs, heart.start, heart.provenance_label], ['Spinning Heart 8w', 6000, 3800, 'FRAME-0']);
  await page.getByRole('button', { name: 'Frame-0', exact: true }).click();
  const row = page.locator('.demo-row').filter({ hasText: heart.title });
  assert.equal(await row.count(), 1);
  await row.getByRole('button', { name: '▶ Watch' }).click();
  const frame = page.locator('#viewer-frame');
  const query = new URL(await frame.getAttribute('src'), base).searchParams;
  assert.equal(query.get('start'), '3800');
  assert.equal(query.get('m64'), '/m64/' + heart.token);
  assert.equal(query.get('state'), '/api/st-for/' + heart.token + '?frame=3800');
  assert.equal(await page.locator('#jump-frame').inputValue(), '3800');
  for (const badge of [row.locator('.provenance'), page.locator('#now-playing .provenance')]) {
    assert.equal(await badge.innerText(), 'FRAME-0');
    assert.equal(await badge.evaluate(el => getComputedStyle(el).color), 'rgb(52, 211, 153)');
  }
  await page.waitForFunction(() => document.querySelector('#viewer-frame').contentWindow.__sm64Embed?.player.playing);
  // Sample every controller step, including any initial steps caught on the next loop.
  const replay = frame.evaluate(el => new Promise(resolve => {
    const player = el.contentWindow.__sm64Embed.player;
    const advance = player.advance;
    const seen = new Set(), checkpoints = {}, lava = [];
    let minHealth = Infinity;
    player.advance = function () {
      advance.call(this);
      const { frame, state, engine } = this;
      seen.add(frame);
      minHealth = Math.min(minHealth, state.health);
      if (engine.mem_view(engine.game._get_mario_state() + 12, 4).getUint32(0, true) === 0x010208B7) lava.push(frame);
      if ([3830, 3881, 4760, 5946, 6000].includes(frame)) {
        checkpoints[frame] = [state.health, state.coins, ...state.pos.map(Math.round)];
      }
      if (seen.size === 2200) {
        this.advance = advance;
        resolve({ pads: this.pads.length, first: Math.min(...seen), minHealth, lava, checkpoints });
      }
    };
  }));
  assert.deepEqual(await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]),
    [1440, 900]);
  if (process.env.DASHBOARD_HEART_SCREENSHOT) {
    await page.waitForFunction(() => {
      const f = document.querySelector('#viewer-frame').contentWindow.__sm64Embed.player.frame;
      return f >= 3810 && f < 3830;
    }, null, { timeout: 60000 });
    await page.screenshot({ path: process.env.DASHBOARD_HEART_SCREENSHOT });
  }
  assert.deepEqual(await replay, {
    pads: 6000, first: 3801, minHealth: 1408, lava: [],
    checkpoints: {
      3830: [1408, 2, 3659, -2764, 280],
      3881: [2176, 2, 3624, -2764, 235],
      4760: [2176, 7, 1140, -3018, 624],
      5946: [2176, 7, -1829, -2921, -467],
      6000: [2176, 7, -1889, -2922, -692],
    },
  });
  await checkDownloads();
});

test('rapid Watch switches finish cleanly over a delayed TCP forwarder', { timeout: 120000 }, async t => {
  const { origin, assets } = await forwardDashboard(t);
  const { page, demos, checkDownloads } = await openDashboard(t, origin);
  await waitForGrid(page);
  const byName = name => demos.find(d => d.name === name);
  const watch = demo => page.locator('.demo-row button[data-token="' + demo.token + '"]').click();
  const player = page.locator('#viewer-frame');
  const active = demo => page.waitForFunction(({ token, inputs, start }) => {
    const w = document.querySelector('#viewer-frame').contentWindow;
    const q = new URLSearchParams(w.location.search);
    const p = w.__sm64Embed?.player;
    return q.get('m64') === '/m64/' + token && p?.playing && p.pads.length === inputs && p.frame > start;
  }, demo);
  const requests = [];
  page.on('requestfinished', r => requests.push(new URL(r.url()).pathname));
  const clips = [
    chains[0], heartMovie, defaults[1],
    chains[1], 'bitfs_0xa_puspeed_to_bowser2_demo_jp.m64', 'frame0_seam1_dry17_jp.m64',
  ].map(byName);
  // Deliberately switch while another response or the first WASM boot is in flight.
  for (let i = 0; i < 30; i++) {
    await watch(clips[i % clips.length]);
    await page.waitForTimeout([55, 110, 175][i % 3]);
  }
  await active(clips.at(-1));
  assert.ok(requests.some(p => p.startsWith('/st/')));
  assert.ok(requests.some(p => p.startsWith('/api/st-for/')));
  for (const d of clips) assert.ok(requests.includes('/m64/' + d.token), d.name);
  assert.equal(requests.filter(p => p === '/sm64-viewer/').length, 1);
  assert.ok([...assets.keys()].some(path => path.includes('sm64.jp.wasm.zip.xor')));
  for (const [path, count] of assets) assert.equal(count, 1, 'uncached ' + path);

  // Load the actual curated pairs, observe the natural last step and compare
  // the engine's state with each sidecar before the player loops.
  await page.getByRole('button', { name: 'Funnels', exact: true }).click();
  for (const name of chains) {
    const demo = byName(name);
    assert.equal(demo.path, '/tmp/w6_out/funnel_demos/' + name);
    const { end, pads } = JSON.parse(readFileSync(demo.path.replace(/\.m64$/, '.json'), 'utf8'));
    await watch(demo);
    await active(demo);
    assert.equal(await page.locator('#now-playing .provenance').innerText(), 'EDITED SAVE STATE');
    assert.equal(await page.locator('#now-playing-sub').innerText(), demo.funnel_what);
    assert.equal(await player.evaluate(el => el.contentWindow.__sm64Embed.player.speed), 1);
    const observed = await player.evaluate(el => new Promise(resolve => {
      const w = el.contentWindow;
      const p = w.__sm64Embed.player;
      const advance = p.advance;
      p.advance = function () {
        advance.call(this);
        if (!this.ended) return;
        this.advance = advance;
        const { pos, health, levelNum, areaIndex } = this.state;
        const action = this.engine.mem_view(this.engine.game._get_mario_state() + 12, 4).getUint32(0, true);
        resolve({ state: new URLSearchParams(w.location.search).get('state'), pads: this.frame,
          end: { pos, hp: health, action, zone: [levelNum, areaIndex] } });
      };
    }));
    assert.deepEqual(observed, { state: demo.paired_st, pads, end });
    await page.waitForFunction(() => document.querySelector('#viewer-frame').contentWindow.__sm64Embed.player.frame < 100);
    console.log(name, 'played and looped', pads, 'frames');
  }

  // Switching from an edited state to a true cold start must drop that state.
  await page.getByRole('button', { name: '120★ WR', exact: true }).click();
  const cold = byName('jp120_dag_candidate.m64');
  await watch(cold);
  await active(cold);
  // Compare with the independently replayed JP opening. Area 1 is already
  // active at frame 3. By frame 200 Mario must be outside the castle.
  await page.waitForFunction(() => document.querySelector('#viewer-frame').contentWindow.__sm64Embed.player.frame >= 200);
  assert.deepEqual(await player.evaluate(el => {
    const w = el.contentWindow;
    const { levelNum, areaIndex, pos, numStars } = w.__sm64Embed.player.state;
    return [new URLSearchParams(w.location.search).has('state'), levelNum, areaIndex, pos, numStars];
  }), [false, 16, 1, [-1328, 260, 4664], 0]);
  assert.equal(await page.locator('#now-playing .phase-pill').isVisible(), false);
  await checkDownloads();
  console.log('30 rapid Watch clicks,', assets.size, 'hashed assets fetched once each, no failures');
});

test('grid slots can change agents or return from an in-flight gallery Watch', { timeout: 60000 }, async t => {
  const { origin } = await forwardDashboard(t);
  const { page, demos, checkDownloads } = await openDashboard(t, origin);
  await waitForGrid(page);
  const watched = [];
  const demo = demos.find(d => d.name === chains[1]);
  for (let i = 0; i < 30; i++) {
    if (i % 5 === 0) {
      const started = page.waitForRequest(origin + demo.paired_st);
      await page.locator('button[data-token="' + demo.token + '"]').click();
      await started;
    }
    const agent = await page.evaluate(() => [...document.querySelectorAll('#agents-grid .card')].find(el => {
      const button = el.querySelector('.watch');
      return !button.disabled && !screens.has(el.dataset.agent);
    }).dataset.agent);
    const button = page.locator('.card[data-agent="' + agent + '"] .watch');
    assert.equal(await button.textContent(), '▶ Play');
    // With both active workers on screen, the next Watch can be under Inactive.
    if (await button.isHidden()) await page.locator('#inactive-toggle').click();
    await button.click();
    watched.push(agent);
    await page.waitForTimeout(70);
  }
  await page.waitForFunction(() => {
    const tiles = [...document.querySelectorAll('#viewer-grid .screen')];
    return tiles.length === 2 && tiles.every(tile => {
      const w = tile.querySelector('iframe')?.contentWindow;
      return w?.__sm64Embed?.player.playing && new URLSearchParams(w.location.search).get('m64') === '/m64/' + tile.dataset.token;
    }) && document.querySelector('#viewer-frame').src === 'about:blank';
  });
  const selected = await page.locator('#viewer-grid .screen').evaluateAll(tiles => tiles.map(t => t.dataset.agent));
  assert.deepEqual(selected.sort(), watched.slice(-2).sort());
  await checkDownloads();
});

import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { connectBrowser, waitFor } from './lib/cdp.mjs'
import { launchChrome } from './lib/chrome.mjs'
import { DIST_DIR } from './lib/harness.mjs'
import { findFreePort } from './lib/ports.mjs'
import { serveDirectory } from './lib/static-server.mjs'
import { createMockServer } from './mock-server.mjs'

const password = 'fixture-panel-password'
const revision = 12
const revisions = { revision, activeRevision: revision, pending: false }
const candidates = [
  { id: 'node-a', name: 'Fixture A', health: 'healthy', latencyMs: 10, score: 50 },
  { id: 'node-b', name: 'Fixture B', health: 'unknown', latencyMs: null, score: null },
].map((node) => ({ ...node, groupId: 'default', sourceId: '', lastChecked: null, eligible: true }))
const longNodeName = 'Rank ' + 'VeryLongUnbrokenNodeName'.repeat(8)
const previousCheck = '2026-12-01T20:00:00Z'
const singleCheck = '2026-12-01T20:01:00Z'
const batchCheck = '2026-12-01T20:02:00Z'
const rankingCandidates = [
  { ...candidates[1], id: 'rank-unrated', name: 'Rank unrated' },
  { ...candidates[0], id: 'rank-z', name: 'Rank Z', score: 30, lastChecked: previousCheck },
  { ...candidates[0], id: 'rank-zero', name: 'Rank zero', score: 0 },
  { ...candidates[0], id: 'rank-10', name: 'Rank ten', score: 10 },
  { ...candidates[0], id: 'rank-high', name: 'Top score', score: 90 },
  { ...candidates[0], id: 'rank-long', name: longNodeName, score: 80 },
  { ...candidates[0], id: 'rank-a', name: 'Rank A', score: 30 },
  { ...candidates[0], id: 'rank-60', name: 'Rank sixty', score: 60 },
  { ...candidates[0], id: 'rank-5', name: 'Rank five', score: 5 },
]
let nodeCandidates = candidates
const now = new Date().toISOString()
const diagnostics = {
  version: 1,
  scoresAt: now,
  purityAt: null,
  scoresMaxAge: 3600,
  purityMaxAge: 3600,
  refresh: null,
  events: [
    {
      at: now,
      status: 'summary',
      scope: 'candidates',
      candidates: 2,
      ok: 1,
      unmeasured: 0,
      action: 'switch-failed',
      reason: 'hard-failure',
      previous: 'Fixture A',
      attempted: 'Fixture B',
      failedAt: now,
      attemptedAt: now,
    },
  ],
  nodes: [
    {
      ...candidates[0],
      base: 48,
      ip: null,
      purity: null,
      country: 'JP',
      region: 'JP',
      regionMatch: true,
      platforms: { GitHub: { score: 50, availability: 1, median_ms: 10, jitter_ms: 0 } },
    },
  ],
}
const mutations = []
const probes = []
const probePolls = []
const jobPolls = []
let coreStatus = 'running'
let autoFallback = true
let fallbackIntervalSeconds = 300
let activeId = 'node-a'
let preferredId = null
let selectJob = false
let completeSelect = false
let exitVerification = null
let backgroundJob = false
let probeRunning = false
let completeProbe = false
let scheduledProbe = false
let cacheFlushes = 0

const json = (response, body, status = 200) => {
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
  response.end(JSON.stringify(body))
}

const forward = async (response, target) => {
  const upstream = await fetch(target)
  response.writeHead(upstream.status, {
    'Content-Type': upstream.headers.get('content-type') || '',
  })
  response.end(Buffer.from(await upstream.arrayBuffer()))
}

const assets = await serveDirectory(DIST_DIR)
const mihomo = await createMockServer({ groups: 2, nodes: 2, connections: 0 })

async function handle(request, response) {
  const url = new URL(request.url, 'http://localhost')
  if (!/^\/(autofallback|mihomo-api)\//.test(url.pathname)) {
    return forward(response, assets.url + request.url)
  }
  if (request.headers.authorization !== `Bearer ${password}`) {
    return json(response, { error: 'Unauthorized' }, 401)
  }
  if (url.pathname.startsWith('/mihomo-api/')) {
    if (coreStatus === 'stopped') return json(response, { error: 'Mihomo is stopped' }, 502)
    if (url.pathname === '/mihomo-api/rules' && request.method === 'GET') {
      return json(response, { rules: [
        { type: 'DomainSuffix', payload: 'first-very-long-rule-to-exercise-horizontal-scrolling.example', proxy: 'DIRECT' },
        { type: 'DomainSuffix', payload: 'second-fixture.example', proxy: 'DIRECT' },
      ] })
    }
    if (url.pathname === '/mihomo-api/configs' && request.method === 'GET') {
      const configs = await fetch(mihomo.url + '/configs').then((upstream) => upstream.json())
      return json(response, { ...configs, 'mixed-port': 7897, 'allow-lan': true })
    }
    if (/^\/mihomo-api\/cache\/(dns|fakeip|smart)\/flush$/.test(url.pathname) && request.method === 'POST') {
      cacheFlushes++
      response.writeHead(204)
      response.end()
      return
    }
    return forward(response, mihomo.url + request.url.slice('/mihomo-api'.length))
  }
  if (request.method === 'GET') {
    switch (url.pathname) {
      case '/autofallback/state.json':
        return json(response, diagnostics)
      case '/autofallback/core': {
        const job = url.searchParams.get('job')
        const probingNode = probes.at(-1)?.id
        if (probeRunning && completeProbe) {
          nodeCandidates = nodeCandidates.map((node) => {
            if (!probingNode) return { ...node, lastChecked: batchCheck }
            if (node.id === probingNode)
              return {
                ...node,
                health: 'degraded',
                score: 100,
                latencyMs: 45,
                lastChecked: singleCheck,
              }
            return node
          })
          probeRunning = false
        }
        const core = {
          ...revisions,
          status: coreStatus,
          autoFallback,
          current: 'v1.19.33',
          previous: null,
          busy: selectJob || backgroundJob || probeRunning || scheduledProbe,
          nodeSelectionBusy: selectJob,
          mixedPortPublication: { address: '127.0.0.1', port: 17897, loopback: true, wildcard: false },
          message: '',
        }
        if (probeRunning) {
          core.activeProbe = probingNode
            ? { scope: 'node', id: probingNode }
            : { scope: 'pool', scheduled: false }
        } else if (scheduledProbe) {
          core.activeProbe = { scope: 'pool', scheduled: true }
        }
        if (job === 'probe-fixture' || job === 'batch-probe-fixture') {
          probePolls.push(job)
          core.job = {
            id: job,
            action: job === 'probe-fixture' ? 'managed-probe-node' : 'managed-probe',
            status: probeRunning ? 'running' : 'ok',
            message: '',
          }
        } else if (job) {
          assert.equal(job, 'select-fixture')
          jobPolls.push(job)
          const status = completeSelect ? 'ok' : 'running'
          if (status === 'ok') {
            const failed = exitVerification.nodeId === 'node-b'
            Object.assign(exitVerification, {
              status: failed ? 'failed' : 'verified', reason: failed ? 'tls' : null, checkedAt: now,
            })
            selectJob = core.nodeSelectionBusy = core.busy = false
          }
          core.job = { id: job, action: 'select', status, message: '' }
        }
        return json(response, core)
      }
      case '/autofallback/nodes':
        return json(response, {
          ...revisions,
          autoFallback,
          fallbackIntervalSeconds,
          activeId,
          preferredId,
          exitVerification,
          nodes: nodeCandidates,
        })
      case '/autofallback/subscriptions':
        return json(response, { ...revisions, groups: [] })
      case '/autofallback/rules':
        return json(response, { ...revisions, groups: [], localRules: [] })
      default:
        return json(response, { error: 'Unexpected fixture path' }, 404)
    }
  }
  assert.equal(request.method, 'POST')
  assert.equal(url.pathname, '/autofallback/nodes')
  let body = ''
  for await (const part of request) body += part
  const change = JSON.parse(body)
  assert.equal(change.revision, revision)
  if (change.action === 'probe') {
    probes.push(change)
    probeRunning = true
    completeProbe = false
    return json(response, { job: change.id ? 'probe-fixture' : 'batch-probe-fixture' }, 202)
  }
  mutations.push(change)
  if (change.action === 'mode') {
    autoFallback = change.enabled
    return json(response, { job: null })
  }
  if (change.action === 'interval') {
    fallbackIntervalSeconds = change.seconds
    return json(response, { job: null })
  }
  assert.equal(change.action, 'select')
  assert.equal(autoFallback, false)
  if (change.rollbackOf) {
    assert.equal(change.id, exitVerification.previousId)
    assert.equal(change.rollbackOf, exitVerification.selectionId)
  }
  exitVerification = {
    nodeId: change.id, previousId: change.id === activeId ? exitVerification?.previousId : activeId,
    selectionId: 'selection-' + mutations.length,
    status: 'pending', reason: null, checkedAt: null,
  }
  activeId = preferredId = change.id
  selectJob = true
  return json(response, { job: 'select-fixture' }, 202)
}

const server = createServer((request, response) => {
  void handle(request, response).catch((error) => json(response, { error: String(error) }, 500))
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const origin = `http://127.0.0.1:${server.address().port}`
let chrome
let browser

try {
  const debuggingPort = await findFreePort()
  chrome = await launchChrome({
    port: debuggingPort,
    args: ['--lang=en-US', ...(process.getuid?.() === 0 ? ['--no-sandbox'] : [])],
  })
  browser = await connectBrowser(debuggingPort)
  let page = await browser.newPage({ width: 1920, height: 1080 })
  await page.call('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-motion', value: 'reduce' }],
  })

  async function expect(expression, message) {
    if ((await waitFor(() => page.evaluate(expression), { timeout: 10000 })) === null) {
      const pageState = await page.evaluate(
        `({ hash: location.hash, text: document.body.innerText.slice(0, 1000) })`,
      )
      assert.fail(`${message}\n${pageState.hash}\n${pageState.text}`)
    }
  }

  async function click(expression, message) {
    let point
    await expect(`Boolean(${expression})`, message)
    const locate = () =>
      page.evaluate(`(() => {
      const item = ${expression}
      if (!item || item.matches(':disabled, [aria-disabled="true"]')) return null
      item.scrollIntoView({ block: 'center', inline: 'nearest' })
      const { x, y, width, height } = item.getBoundingClientRect()
      const [middleX, middleY] = [x + width / 2, y + height / 2]
      return item.contains(document.elementFromPoint(middleX, middleY)) ? [middleX, middleY] : null
    })()`)
    assert.notEqual(
      await waitFor(
        async () => {
          const previousPoint = point
          point = await locate()
          return (
            point && previousPoint && point.every((value, index) => value === previousPoint[index])
          )
        },
        { timeout: 10000 },
      ),
      null,
      message,
    )
    await page.click(...point)
  }

  async function pressKey(key, windowsVirtualKeyCode) {
    const event = { key, code: key, windowsVirtualKeyCode }
    const text = key === 'Enter' ? '\r' : ''
    await page.call('Input.dispatchKeyEvent', { ...event, type: text ? 'keyDown' : 'rawKeyDown', text })
    await page.call('Input.dispatchKeyEvent', { ...event, type: 'keyUp' })
  }

  async function replaceInput(expression, value, message) {
    await click(expression, message)
    const controlA = { key: 'a', code: 'KeyA', modifiers: 2, windowsVirtualKeyCode: 65 }
    await page.call('Input.dispatchKeyEvent', { ...controlA, type: 'keyDown' })
    await page.call('Input.dispatchKeyEvent', { ...controlA, type: 'keyUp' })
    if (value) {
      await page.call('Input.insertText', { text: value })
    } else {
      const backspace = { key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8 }
      await page.call('Input.dispatchKeyEvent', { ...backspace, type: 'keyDown' })
      await page.call('Input.dispatchKeyEvent', { ...backspace, type: 'keyUp' })
    }
  }

  const byText = (selector, text, root = 'document') =>
    `[...(${root})?.querySelectorAll(${JSON.stringify(selector)}) || []].find(item => item.textContent.trim() === ${JSON.stringify(text)})`
  const query = (selector) => `document.querySelector(${JSON.stringify(selector)})`
  const within = (root, selector) => `(${root})?.querySelector(${JSON.stringify(selector)})`
  const diagnosticsHeading = byText('h1', 'Diagnostics')
  const pickerHeading = byText('h1', 'Choose proxy node')
  const picker = query('main')
  const cardButtons = `[...(${picker})?.querySelectorAll('button[aria-pressed]') || []]`
  const cardName = `(button) => document.getElementById(button.getAttribute('aria-labelledby'))?.textContent.trim()`
  const card = (name) =>
    `${cardButtons}.find(button => (${cardName})(button) === ${JSON.stringify(name)})`
  const cardOrderIs = (names) =>
    `JSON.stringify(${cardButtons}.map(${cardName})) === ${JSON.stringify(JSON.stringify(names))}`
  const cardGrid = () =>
    page.evaluate(`(() => {
    const boxes = ${cardButtons}.map(button => button.closest('article').getBoundingClientRect())
    const firstRow = boxes.filter(box => box.top === boxes[0]?.top)
    const secondRow = boxes.find(box => box.top > boxes[0]?.top)
    return {
      columns: firstRow.length,
      fixedSize: boxes.length > 0 && boxes.every(box => box.width === 176 && box.height === 96),
      horizontalGap: firstRow.slice(1).map((box, index) => box.left - firstRow[index].right),
      verticalGap: secondRow ? secondRow.top - boxes[0].bottom : null,
      fitsViewport: document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth &&
        boxes.every(box => box.left >= 0 && box.right <= innerWidth),
    }
  })()`)
  const fixtureA = card('Fixture A')
  const fixtureB = card('Fixture B')
  const selected = (button) => `${button}?.getAttribute('aria-pressed') === 'true'`
  const desktopSettings = query('aside[aria-label="Page settings"]')
  const compactSettings = query('button[aria-label="Page settings"]')
  const navigation = query('nav[aria-label="Navigation"]')
  const navigationLink = (path, root = navigation) => within(root, `a[href="#${path}"]`)
  const hasText = (root, text) => `(${root})?.innerText.includes(${JSON.stringify(text)})`
  const scoreTable = `(${byText('caption', 'Node scores')})?.closest('table')`
  const autoSwitch = (root = desktopSettings) => within(root, '[role="switch"]')
  const sidebarStatsToggle = (root = desktopSettings) =>
    within(
      byText('label', 'Show statistics when the sidebar is collapsed', root),
      'input[type="checkbox"]',
    )
  const checkInterval = within(desktopSettings, 'input[type="number"]')
  const visible = (element) => `Boolean((${element})?.getClientRects().length)`

  const { identifier: legacySplitSeed } = await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: "localStorage.setItem('config/split-overview-page', 'true');",
  })
  await page.goto(`${origin}/#/monitor/diagnostics`)
  const setupPassword = query('input[type="password"]')
  const setupSubmit = byText('button', 'Sign in')
  await expect(
    `location.hash.startsWith('#/login') && (${setupPassword})?.autocomplete === 'current-password' && !document.querySelector('form input:not([type="password"])')`,
    'Fresh direct link did not show password-only managed sign-in',
  )
  await page.call('Page.removeScriptToEvaluateOnNewDocument', { identifier: legacySplitSeed })
  await click(query('button[aria-label="Show password"]'), 'Could not reveal the password input')
  await expect(
    `document.querySelector('input[name="password"]')?.type === 'text'`,
    'Password visibility did not change',
  )
  await click(
    query('button[aria-label="Hide password"]'),
    'Could not hide the password input again',
  )
  await click(setupPassword, 'Could not focus the password input')
  await page.call('Input.insertText', { text: 'wrong-fixture-password' })
  await click(setupSubmit, 'Could not submit an invalid password')
  await expect(
    `location.hash.startsWith('#/login') && document.body.innerText.includes('Wrong password: the backend rejected the credentials.')`,
    'The managed sign-in did not report the invalid password',
  )
  await replaceInput(setupPassword, password, 'Could not retry the password input')
  await click(setupSubmit, 'Valid fixture password did not enable managed sign-in')
  await expect(
    `location.hash === '#/monitor/diagnostics' && Boolean(${diagnosticsHeading})`,
    'Setup did not return to the requested Diagnostics page',
  )
  await expect(hasText(scoreTable, 'Fixture A'), 'Diagnostics did not render the score table')
  const failedSwitch = `[...document.querySelectorAll('main li')].find(item => item.textContent.includes('Exit switch failed'))`
  await expect(
    `${hasText(failedSwitch, 'Attempted switch to Fixture B')} && !${hasText(failedSwitch, 'New exit activated')}`,
    'Diagnostics did not distinguish a failed switch attempt from an active exit',
  )
  const overviewHeading = byText('h2', 'Overview')
  const routesHeading = byText('h2', 'Current routes')
  await expect(
    `${visible(overviewHeading)} && ${visible(routesHeading)} && (${overviewHeading}).getBoundingClientRect().top < (${routesHeading}).getBoundingClientRect().top`,
    'Diagnostics did not place Overview above Current routes when the old split setting was saved',
  )
  await expect(
    `${visible(sidebarStatsToggle())} && ${hasText(desktopSettings, 'Auto-check IP on startup')} && ${hasText(desktopSettings, 'Card settings')} && !(${autoSwitch()}) && !${hasText(desktopSettings, 'Split overview page')} && !(${navigationLink('/monitor/overview')})`,
    'Diagnostics did not keep the Overview controls in its own settings without a standalone page',
  )
  assert.equal(
    await page.evaluate(`Boolean(${within(desktopSettings, 'nav, a[href*="/settings"]')})`),
    false,
  )
  for (const group of ['Monitoring', 'Traffic and rules', 'System']) {
    await expect(hasText(navigation, group), `Desktop navigation did not show the ${group} group`)
  }

  nodeCandidates = rankingCandidates
  await click(query('nav a[aria-label="Proxies"]'), 'Could not reach Proxies from the sidebar')
  await expect(
    `location.hash === '#/traffic/proxies' && Boolean(${pickerHeading})`,
    'Proxies did not show its node picker',
  )
  await expect(
    `${visible(desktopSettings)} && !${visible(compactSettings)} && ${visible(autoSwitch())} && !(${sidebarStatsToggle()})`,
    'Desktop Proxies did not show its own right settings',
  )
  await expect(
    `(() => {
    const left = ${query('nav a[aria-label="Proxies"]')}
    const center = ${picker}
    const right = ${desktopSettings}
    if (!left || !center || !right) return false
    return left.getBoundingClientRect().right <= center.getBoundingClientRect().left &&
      center.getBoundingClientRect().right <= right.getBoundingClientRect().left
  })()`,
    'Desktop navigation, node picker, and page settings were not laid out left to right',
  )

  const rankedNames = [
    'Top score',
    longNodeName,
    'Rank sixty',
    'Rank Z',
    'Rank A',
    'Rank ten',
    'Rank five',
    'Rank zero',
    'Rank unrated',
  ]
  await expect(
    cardOrderIs(rankedNames),
    'Cards did not sort by score, retain ties, and put zero ahead of unscored nodes',
  )
  const expandSidebar = query('button[aria-label="Toggle sidebar"][aria-expanded="false"]')
  if (await page.evaluate(`Boolean(${expandSidebar})`)) {
    await click(expandSidebar, 'Could not expand the sidebar for the 1920px check')
  }
  await expect(
    `Boolean(${query('.home-page.sidebar-expanded')})`,
    'The 1920px check did not use the expanded sidebar',
  )
  const widescreenGrid = await cardGrid()
  assert.ok(
    widescreenGrid.columns >= 7,
    `Expected at least seven columns at 1920px, got ${widescreenGrid.columns}`,
  )
  assert.ok(
    widescreenGrid.fixedSize && widescreenGrid.fitsViewport,
    'Widescreen cards escaped their 176×96 footprint',
  )
  assert.ok(
    widescreenGrid.horizontalGap.every((gap) => gap === 8),
    'Widescreen card columns were not 8px apart',
  )
  assert.equal(widescreenGrid.verticalGap, 8, 'Widescreen card rows were not 8px apart')
  await expect(
    `(() => {
    const button = ${card(longNodeName)}
    const label = document.getElementById(button.getAttribute('aria-labelledby')).getBoundingClientRect()
    const frame = button.closest('article').getBoundingClientRect()
    return button.title === ${JSON.stringify(longNodeName)} && label.left >= frame.left && label.right <= frame.right && label.top >= frame.top && label.bottom <= frame.bottom
  })()`,
    'The long node name escaped the card',
  )

  const nodeSearch = within(picker, 'input[type="search"]')
  await replaceInput(nodeSearch, 'Rank', 'Could not search the ranked node cards')
  await expect(
    cardOrderIs(rankedNames.slice(1)),
    'Search changed the score order of matching cards',
  )
  await replaceInput(nodeSearch, 'Top score', 'Could not narrow the search to one card')
  await expect(
    cardOrderIs(['Top score']),
    'Single-result search did not show only the matching node',
  )
  assert.ok((await cardGrid()).fixedSize, 'The only node card stretched after filtering')
  await replaceInput(nodeSearch, '', 'Could not clear node search')
  await expect(cardOrderIs(rankedNames), 'Clearing node search did not restore the score order')
  const zeroCard = card('Rank zero')
  const probeButton = `(${zeroCard})?.closest('article')?.querySelector('button:not([aria-pressed])')`
  const otherMeasurements = `${cardButtons}.filter(button => (${cardName})(button) !== 'Rank zero').map(button => ({
    name: (${cardName})(button),
    status: document.getElementById(button.getAttribute('aria-describedby'))?.innerText,
    checked: button.closest('article').querySelector('time')?.getAttribute('datetime') ?? null,
  }))`
  const beforeProbe = await page.evaluate(otherMeasurements)
  await click(probeButton, 'The node card probe action was not independently clickable')
  assert.notEqual(
    await waitFor(() => probePolls.includes('probe-fixture')),
    null,
    'The browser did not poll the single-node job',
  )
  const busyCards = `(${picker})?.querySelectorAll('article button[aria-busy="true"]').length`
  const batchButton = byText('button', 'Test all nodes', desktopSettings)
  const scopedProgress = `(${probeButton})?.getAttribute('aria-busy') === 'true' && ${busyCards} === 1 && (${batchButton})?.getAttribute('aria-busy') !== 'true' && !${hasText(picker, 'Operation in progress')} && !${hasText(desktopSettings, 'Operation in progress')}`
  await expect(
    scopedProgress,
    'The running single-node job did not restrict progress to the clicked card',
  )
  await page.reload()
  await expect(scopedProgress, 'Reload did not recover single-node progress from the Panel')
  assert.deepEqual(
    await page.evaluate(otherMeasurements),
    beforeProbe,
    'Other node measurements changed during a single probe',
  )

  completeProbe = true
  const zeroStatus = `document.getElementById((${zeroCard})?.getAttribute('aria-describedby'))`
  await expect(
    `${cardOrderIs(['Rank zero', ...rankedNames.filter((name) => name !== 'Rank zero')])} && ${busyCards} === 0 && ${hasText(zeroStatus, 'Probe degraded')} && ${hasText(zeroStatus, '45 ms')} && (${zeroCard})?.closest('article')?.querySelector('time')?.getAttribute('datetime') === ${JSON.stringify(singleCheck)}`,
    'Single-node completion did not clear progress, update measurements, and re-sort cards',
  )
  assert.deepEqual(
    await page.evaluate(otherMeasurements),
    beforeProbe,
    'The single probe changed another node’s status or check time',
  )
  assert.deepEqual(probes, [{ action: 'probe', id: 'rank-zero', revision }])
  assert.equal(mutations.length, 0, 'The independent probe also attempted to select a node')

  await click(batchButton, 'The right rail did not offer the batch probe')
  assert.notEqual(
    await waitFor(() => probePolls.includes('batch-probe-fixture')),
    null,
    'The browser did not poll the batch job',
  )
  assert.deepEqual(probes, [
    { action: 'probe', id: 'rank-zero', revision },
    { action: 'probe', revision },
  ])
  await expect(
    `${busyCards} === 0 && (${batchButton})?.getAttribute('aria-busy') === 'true' && ${hasText(desktopSettings, 'Testing all nodes…')}`,
    'The batch progress did not stay on the batch action',
  )
  completeProbe = true
  await expect(
    `${cardButtons}.length === ${rankedNames.length} && ${cardButtons}.every(button => button.closest('article').querySelector('time')?.getAttribute('datetime') === ${JSON.stringify(batchCheck)})`,
    'Batch completion did not refresh check times for all nodes',
  )

  scheduledProbe = true
  await page.reload()
  await expect(
    `${busyCards} === 0 && (${batchButton})?.getAttribute('aria-busy') !== 'true' && ${hasText(desktopSettings, 'Scheduled health check in progress')} && !${hasText(desktopSettings, 'Testing all nodes…')}`,
    'Scheduled health check was not distinguished from a manual probe',
  )
  scheduledProbe = false
  await expect(
    `!${hasText(desktopSettings, 'Scheduled health check in progress')}`,
    'Scheduled progress did not clear',
  )
  assert.equal(probes.length, 2, 'Displaying scheduled progress unexpectedly sent a probe request')
  nodeCandidates = candidates

  const exitLink = query('nav a[aria-label="Exits"]')
  const runtimeGroup = query('[data-group-name="Group-000"]')
  const runtimeProvider = query('[data-proxy-page-item="provider-0"]')
  await expect(
    `${query('nav a[aria-label="Proxies"]')}?.closest('li')?.nextElementSibling?.contains(${exitLink}) && !${runtimeGroup}`,
    'Exits was not adjacent to Proxies or runtime groups leaked into node selection',
  )
  await click(exitLink, 'Could not reach Exits from the sidebar')
  await expect(
    `location.hash === '#/traffic/exits' && Boolean(${runtimeGroup}) && !(${pickerHeading})`,
    'Exits did not show runtime groups separately from node selection',
  )
  await expect(
    `${visible(within(`(${byText('span', 'Sort by', desktopSettings)})?.closest('label')`, 'select'))} && !(${autoSwitch()}) && !(${sidebarStatsToggle()})`,
    'Exits did not replace settings from the previous page with its own controls',
  )
  await click(
    query('[role="tab"][data-value="proxyProvider"]'),
    'Exits did not expose the provider tab',
  )
  await expect(`Boolean(${runtimeProvider})`, 'Exits did not render its runtime proxy providers')
  await click(query('nav a[aria-label="Proxies"]'), 'Could not return from Exits to Proxies')
  await expect(
    `location.hash === '#/traffic/proxies' && Boolean(${pickerHeading}) && !${runtimeProvider}`,
    'Runtime providers remained visible in the managed node picker',
  )

  await click(
    query('nav a[aria-label="Diagnostics"]'),
    'Could not return to Diagnostics from the sidebar',
  )
  await expect(
    `location.hash === '#/monitor/diagnostics' && Boolean(${diagnosticsHeading})`,
    'Sidebar did not open Diagnostics',
  )

  await page.goto(`${origin}/#/traffic/proxies`)
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureA)} && (${autoSwitch()})?.checked`,
    'Direct Proxies link did not show the current card and persisted automatic mode',
  )
  await expect(
    `(() => {
      const a = ${fixtureA}; const b = ${fixtureB}
      if (!a || !b) return false
      const first = a.getBoundingClientRect(); const second = b.getBoundingClientRect()
      return first.top === second.top && first.right <= second.left && second.height >= 44 &&
        b.matches(':disabled, [aria-disabled="true"]')
    })()`,
    'Desktop candidates were not arranged as adjacent cards or automatic mode left manual selection enabled',
  )
  await click(autoSwitch(), 'Could not turn off automatic failover')
  assert.notEqual(
    await waitFor(() => mutations.length === 1),
    null,
    'Turning off auto failover did not reach the Panel',
  )
  assert.deepEqual(mutations[0], { action: 'mode', enabled: false, revision })
  const disconnect = within(
    byText('label', 'Disconnect existing connections after switching', desktopSettings),
    'input[type="checkbox"]',
  )
  await click(disconnect, 'Could not enable connection disconnection in the Proxies settings')

  const exitCheck = within(picker, 'dd [role="status"]')
  const switchBack = byText('button', 'Switch back to Fixture A', picker)
  await expect(hasText(exitCheck, 'Not yet verified'), 'A node with no verification reported success')
  nodeCandidates = nodeCandidates.map((node) => node.id === 'node-b'
    ? { ...node, health: 'healthy', latencyMs: 104 } : node)
  await click(fixtureB, 'Fixture B card did not become selectable')
  await expect(
    `${selected(fixtureB)} && !(${selected(fixtureA)}) && ${hasText(exitCheck, 'Selected, verifying')}`,
    'The newly selected node was not shown while the exit request was still pending',
  )
  completeSelect = true
  await expect(
    `${hasText(fixtureB, 'Probe passed')} && ${hasText(fixtureB, '104 ms')} &&
      ${hasText(exitCheck, 'Verification failed')} && ${hasText(exitCheck, 'TLS handshake')} &&
      (${exitCheck}).querySelector('time')?.dateTime === ${JSON.stringify(now)} && Boolean(${switchBack})`,
    'A successful node probe hid the failed exit request, its cause, time, or rollback button',
  )
  assert.deepEqual(mutations[1], { action: 'select', id: 'node-b', disconnect: true, revision })
  assert.ok(jobPolls.length >= 2, 'Browser did not wait for the node selection job to finish')
  const { nodes: accessibleNodes } = await page.call('Accessibility.getFullAXTree')
  const accessibleCard = accessibleNodes.find(
    (node) => node.name?.value === 'Fixture B' && node.role?.value === 'button',
  )
  assert.equal(
    String(accessibleCard?.properties?.find((item) => item.name === 'pressed')?.value.value),
    'true',
    'Selected card was missing its name, role, or pressed state in the accessibility tree',
  )
  await expect(
    `getComputedStyle((${fixtureA})?.parentElement).borderColor !== getComputedStyle((${fixtureB})?.parentElement).borderColor`,
    'The selected card did not gain a distinct visible border',
  )

  await page.reload()
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)} && (${autoSwitch()})?.checked === false`,
    'Selected node and manual mode did not persist after reload',
  )
  assert.equal(mutations.length, 2, 'Reload should only read the saved selection')

  await expect(hasText(exitCheck, 'Verification failed'), 'Reload dropped the failed verification')
  completeSelect = false
  await click(disconnect, 'Could not turn on disconnect before verifying the same exit')
  await click(byText('button', 'Verify current exit', picker), 'Could not recheck the failed active node')
  await expect(`${hasText(exitCheck, 'Selected, verifying')} && !(${switchBack})`, 'Recheck did not start')
  completeSelect = true
  await expect(
    `(${switchBack})?.disabled === false && ${hasText(exitCheck, 'Verification failed')}`,
    'The failed recheck lost its previous exit',
  )
  assert.deepEqual(mutations[2], { action: 'select', id: 'node-b', disconnect: false, revision })
  await click(switchBack, 'The failed verification did not allow switching back')
  await expect(
    `${selected(fixtureA)} && ${hasText(exitCheck, 'Verified')} && !(${switchBack})`,
    'Rolling back did not verify the restored exit',
  )
  assert.deepEqual(mutations[3], {
    action: 'select', id: 'node-a', revision, disconnect: true, rollbackOf: 'selection-3',
  })

  // Another client changes the exit. A result for the previous exit must not be reused.
  exitVerification = { ...exitVerification, nodeId: 'node-b' }
  backgroundJob = true
  await page.reload()
  await expect(
    `${selected(fixtureA)} && ${hasText(exitCheck, 'Not yet verified')} && !(${switchBack}) &&
      Boolean(${byText('button', 'Verify current exit', picker)})`,
    'An unverified preferred exit inherited another result or lost its verification control',
  )
  await click(autoSwitch(), 'A background health check prevented enabling automatic failover')
  await expect(
    `(${autoSwitch()})?.checked && (${fixtureA})?.matches(':disabled, [aria-disabled="true"]')`,
    'Automatic mode did not return or manual selection was still enabled',
  )
  assert.deepEqual(mutations[4], { action: 'mode', enabled: true, revision })
  backgroundJob = false
  await page.reload()
  await expect(
    `(${autoSwitch()})?.checked && ${selected(fixtureA)}`,
    'Automatic mode and the current card did not persist after reload',
  )
  assert.equal(mutations.length, 5, 'Reload should only read the saved automatic mode')

  await expect(
    `(${checkInterval})?.value === '300'`,
    'Right page settings did not show the fallback interval',
  )
  await replaceInput(checkInterval, '420', 'Could not focus the fallback interval')
  await click(byText('button', 'Save', desktopSettings), 'Could not save the fallback interval')
  assert.notEqual(
    await waitFor(() => mutations.length === 6),
    null,
    'Fallback interval did not reach the Panel',
  )
  assert.deepEqual(mutations[5], { action: 'interval', seconds: 420, revision })
  await page.reload()
  await expect(
    `(${checkInterval})?.value === '420'`,
    'Fallback interval did not persist after reload',
  )

  // A browser profile carried over from an older dashboard saved the API at the origin root.
  const legacyBackend = {
    uuid: 'legacy-panel',
    type: 'clash',
    protocol: 'http',
    host: '127.0.0.1',
    port: String(server.address().port),
    secondaryPath: '',
    password,
    label: 'Legacy Panel',
  }
  const { identifier } = await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: `localStorage.removeItem('setup/local-credential');
      localStorage.setItem('setup/api-list', ${JSON.stringify(JSON.stringify([legacyBackend]))});
      localStorage.setItem('setup/active-uuid', 'legacy-panel');`,
  })
  await page.reload()
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureA)}`,
    'Previously saved same-origin backend did not open the managed Proxies page',
  )
  assert.equal(
    await page.evaluate(`JSON.parse(localStorage.getItem('setup/local-credential'))?.uuid`),
    'legacy-panel',
    'The migrated credential did not retain its local history identifier',
  )
  await page.call('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  await click(
    query('nav a[aria-label="Diagnostics"]'),
    'Migrated profile lost Diagnostics navigation',
  )
  await expect(
    `location.hash === '#/monitor/diagnostics' && ${hasText(scoreTable, 'Fixture A')}`,
    'Previously saved same-origin backend did not recover Diagnostics',
  )

  await click(
    navigationLink('/system/settings'),
    'Global settings went missing from the left sidebar',
  )
  await expect(
    `location.hash.startsWith('#/system/settings')`,
    'Left sidebar did not open global settings',
  )
  await page.goto(`${origin}/#/core#managed-nodes`)
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureA)}`,
    'Old Core node anchor did not open the Proxies page',
  )

  await click(query('nav a[aria-label="Diagnostics"]'), 'Could not return to Diagnostics')
  await expect(
    `location.hash === '#/monitor/diagnostics' && Boolean(${sidebarStatsToggle()})`,
    'The right rail did not update to the Diagnostics settings',
  )
  const showedStats = await page.evaluate(`(${sidebarStatsToggle()}).checked`)
  await click(sidebarStatsToggle(), 'Could not edit the sidebar statistics setting')
  await expect(
    `(${sidebarStatsToggle()})?.checked === ${!showedStats}`,
    'Sidebar statistics control did not update',
  )
  await page.reload()
  await expect(
    `(${sidebarStatsToggle()})?.checked === ${!showedStats}`,
    'Sidebar statistics setting did not persist after reload',
  )

  await page.goto(`${origin}/#/settings?section=overviewSettings`)
  await expect(
    `location.hash === '#/monitor/diagnostics#diagnostics-overview-settings' && Boolean(${sidebarStatsToggle()})`,
    'The previous Overview settings link did not reach its new location',
  )

  const { identifier: expiredSeed } = await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: `localStorage.setItem('setup/local-credential', JSON.stringify({
      uuid: 'legacy-panel', password: 'expired-fixture-password'
    }));`,
  })
  await page.goto(`${origin}/#/traffic/proxies`)
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureA)}`,
    'Could not open Proxies before checking reauthentication',
  )
  await page.reload()
  await expect(
    `location.hash.startsWith('#/login') && Boolean(${setupPassword})`,
    'Expired stored credentials did not return to the password form',
  )
  await page.call('Page.removeScriptToEvaluateOnNewDocument', { identifier: expiredSeed })
  await replaceInput(setupPassword, password, 'Could not enter the new password')
  await click(setupSubmit, 'Could not sign in with the new password')
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureA)}`,
    'Renewed credentials did not return to the requested Proxies page',
  )
  assert.equal(
    await page.evaluate(`JSON.parse(localStorage.getItem('setup/local-credential'))?.uuid`),
    'legacy-panel',
    'The renewed credential did not retain its local history identifier',
  )

  // A previous standalone remote backend and legacy URL parameters both target another server.
  const remoteBackend = {
    ...legacyBackend,
    uuid: 'remote-backend',
    port: String(mihomo.port),
    label: 'Remote backend',
    password: 'remote-token',
  }
  const { identifier: remoteSeed } = await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: `localStorage.removeItem('setup/local-credential');
      localStorage.setItem('setup/api-list', ${JSON.stringify(JSON.stringify([remoteBackend]))});
      localStorage.setItem('setup/active-uuid', 'remote-backend');`,
  })
  await page.goto(
    `${origin}/?hostname=127.0.0.1&port=${mihomo.port}&password=remote-token#/monitor/diagnostics`,
  )
  await expect(
    `location.hash.startsWith('#/login') && Boolean(${setupPassword}) && !document.querySelector('form input:not([type="password"])')`,
    'A saved remote backend or legacy URL skipped the same-origin password form',
  )
  await page.call('Page.removeScriptToEvaluateOnNewDocument', { identifier: remoteSeed })
  await click(
    setupPassword,
    'Could not focus the password field after the remote backend was ignored',
  )
  await page.call('Input.insertText', { text: password })
  await click(
    setupSubmit,
    'Could not sign in to the same-origin Panel after ignoring the remote backend',
  )
  await expect(
    `location.hash === '#/monitor/diagnostics' && ${hasText(scoreTable, 'Fixture A')}`,
    'Managed sign-in did not use the same-origin Panel when a remote backend was supplied',
  )

  for (const [route, setting, staleSetting] of [
    [
      '/monitor/connections',
      'Hide connection regex',
      'Show statistics when the sidebar is collapsed',
    ],
    ['/monitor/logs', 'Log style', 'Hide connection regex'],
    ['/traffic/rules', 'Rule style', 'Log style'],
  ]) {
    await click(navigationLink(route), `Could not open ${route} from desktop navigation`)
    await expect(
      `location.hash === ${JSON.stringify('#' + route)} && ${hasText(desktopSettings, setting)} && !${hasText(desktopSettings, staleSetting)}`,
      `Right rail did not switch to the ${setting} controls on ${route}`,
    )
  }

  const managedSection = (name) => query(`[aria-labelledby="managed-${name}-title"]`)
  const managedRules = managedSection('local-rules')
  const subscriptionGroups = managedSection('subscriptions')
  await click(
    query('a[href="#/traffic/rules/manage"]:not(nav a)'),
    'Runtime Rules did not link to rule management',
  )
  await expect(
    `location.hash === '#/traffic/rules/manage' && Boolean(${managedRules}) && !(${subscriptionGroups})`,
    'Rule management did not expose its own editing controls separately from Subscriptions',
  )
  await click(
    navigationLink('/traffic/subscriptions'),
    'Subscriptions was missing from the left navigation',
  )
  await expect(
    `location.hash === '#/traffic/subscriptions' && Boolean(${subscriptionGroups}) && !(${managedRules})`,
    'Subscriptions did not have a dedicated editor',
  )
  await click(
    navigationLink('/system/core'),
    'Mihomo management was missing from the left navigation',
  )
  await expect(
    `location.hash === '#/system/core' && Boolean(${byText('button', 'Restart core')}) && !(${managedRules}) && !(${subscriptionGroups})`,
    'Mihomo lifecycle did not have a dedicated page',
  )
  await click(navigationLink('/system/network'), 'Network was missing from the left navigation')
  await expect(
    `location.hash === '#/system/network' && ${hasText('document.body', 'Mixed port')} && ${hasText(desktopSettings, 'Flush DNS cache')} && !${hasText(desktopSettings, 'Restart core')}`,
    'The network page did not show local listening data and its own cache action',
  )
  await expect(
    `${hasText('document.body', '7897')} && ${hasText('document.body', '127.0.0.1:17897')} && ${hasText('document.body', 'Host loopback only')}`,
    'Network did not distinguish the core port from the host loopback publication',
  )
  await page.call('Browser.grantPermissions', { origin, permissions: ['clipboardReadWrite'] })
  for (const [protocol, url] of [
    ['HTTP', 'http://127.0.0.1:17897'],
    ['SOCKS5', 'socks5://127.0.0.1:17897'],
  ]) {
    await click(byText('button', `Copy ${protocol}`), `Could not copy the ${protocol} URL`)
    await expect(
      `navigator.clipboard.readText().then(value => value === ${JSON.stringify(url)})`,
      `The ${protocol} copy action did not put the published URL on the clipboard`,
    )
  }

  const searchBox = query('input[role="combobox"][placeholder="Search settings"]')
  const cacheSearches = [
    ['DNS', 'Flush DNS cache'],
    ['清空DNS缓存', 'Flush DNS cache'],
    ['fake-ip', 'Flush fake IP'],
  ]
  const cacheResult = (name) =>
    `[...document.querySelectorAll('[role="option"]')].find(option => option.innerText.includes(${JSON.stringify(name)}) && option.innerText.includes('Page settings'))`
  for (const from of ['/system/network', '/system/settings']) {
    for (const [search, action] of cacheSearches) {
      const result = cacheResult(action)
      await click(navigationLink(from), `Could not open ${from} for cache search`)
      await replaceInput(searchBox, search, `Could not search for ${search} from ${from}`)
      await expect(
        `Boolean(${result}) && ${hasText(query('[role="listbox"]'), 'Network and listeners')}`,
        `Cache search did not advertise Network and listeners → Page settings → ${action}`,
      )
      await click(result, `The ${action} search result could not be selected from ${from}`)
      await expect(
        `location.hash.startsWith('#/system/network?setting=') && document.activeElement === (${byText('button', action, desktopSettings)})`,
        `Search did not focus ${action} in Network page settings from ${from}`,
      )
      assert.equal(cacheFlushes, 0, 'Selecting a search result unexpectedly flushed a cache')
    }
  }

  await click(navigationLink('/system/settings'), 'Could not open application settings')
  await replaceInput(
    query('input[role="combobox"][placeholder="Search settings"]'),
    'Proxy card size',
    'Could not search application settings',
  )
  const proxyCardSizeResult = `[...document.querySelectorAll('[role="option"]')].find(option => option.innerText.includes('Proxy card size'))`
  await click(proxyCardSizeResult, 'Settings search did not find the exit-specific option')
  await expect(
    `location.hash.startsWith('#/traffic/exits/preferences?setting=') && document.activeElement?.id.endsWith('.proxyCardSize')`,
    'Application settings search did not open and focus the matching Exit preference',
  )

  for (const [base, preferencePath, control] of [
    ['/traffic/exits', '/traffic/exits/preferences', 'Speedtest URL'],
    ['/monitor/connections', '/monitor/connections/preferences', 'Source IP labels'],
  ]) {
    await click(navigationLink(base), `Could not open ${base}`)
    await click(
      navigationLink(preferencePath, 'document'),
      `Could not open ${preferencePath} from its page`,
    )
    await expect(
      `location.hash === ${JSON.stringify('#' + preferencePath)} && ${hasText('document.body', control)}`,
      `${preferencePath} did not render the relevant preference controls`,
    )
  }

  for (const [legacy, canonical] of [
    ['/diagnostics', '/monitor/diagnostics'],
    ['/connections', '/monitor/connections'],
    ['/logs', '/monitor/logs'],
    ['/exits', '/traffic/exits'],
    ['/rules', '/traffic/rules'],
    ['/proxies', '/traffic/proxies'],
    ['/core', '/system/core'],
    ['/core#managed-rules', '/traffic/rules/manage'],
    ['/settings', '/system/settings'],
    ['/settings?section=backendSettings', '/system/network'],
    ['/settings?section=proxySettings', '/traffic/exits/preferences'],
    ['/settings?section=connectionSettings', '/monitor/connections/preferences'],
  ]) {
    await page.goto(`${origin}/#${legacy}`)
    await expect(
      `location.hash.slice(1).split(/[?#]/)[0] === ${JSON.stringify(canonical)}`,
      `Legacy ${legacy} did not redirect to ${canonical}`,
    )
  }
  for (const legacyOverview of ['/overview', '/monitor/overview']) {
    await page.goto(`${origin}/#${legacyOverview}`)
    await expect(
      `location.hash === '#/monitor/diagnostics' && ${visible(overviewHeading)}`,
      `Legacy ${legacyOverview} did not open Overview inside Diagnostics`,
    )
  }
  // A fresh document starts keyboard navigation before the sidebar.
  await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: "localStorage.setItem('config/rule-display-style', 'table')",
  })
  await page.goto(`${origin}/?accessibility=1#/traffic/rules`)
  const ruleTableRegion = query('[role="region"][aria-label="Rules"][tabindex="0"]')
  const sortButton = within(ruleTableRegion, 'th[scope="col"] button')
  await expect(visible(sortButton), 'The rule table did not expose sortable column buttons')
  await pressKey('Tab', 9)
  await expect(
    `document.activeElement?.textContent.trim() === 'Skip to content' && document.activeElement.getBoundingClientRect().width > 24`,
    'The first Tab did not reveal the skip link',
  )
  await pressKey('Enter', 13)
  await expect(
    `document.activeElement?.id === 'workspace-content' && location.hash === '#/traffic/rules'`,
    'The skip link did not focus the current page without changing routes',
  )
  await click(sortButton, 'Could not activate the first sortable rule column')
  const currentSort = await page.evaluate(`(${sortButton}).closest('th').getAttribute('aria-sort')`)
  assert.ok(['ascending', 'descending'].includes(currentSort))
  await pressKey('Enter', 13)
  await expect(
    `(${sortButton}).closest('th').getAttribute('aria-sort') !== ${JSON.stringify(currentSort)}`,
    'Keyboard activation did not change the rule table sort direction',
  )
  await page.goto(`${origin}/#/system/settings`)
  const customizeSettings = byText('button', 'Customize settings')
  await click(customizeSettings, 'Could not open the settings customization dialog')
  const dialogTitle = byText('h2', 'Customize settings')
  await expect(
    `Boolean((${dialogTitle})?.closest('[aria-modal="true"], dialog')?.contains(document.activeElement))`,
    'The customization dialog did not receive keyboard focus',
  )
  await pressKey('Escape', 27)
  await expect(
    `document.activeElement === (${customizeSettings}) && !(${dialogTitle})`,
    'Escape did not return focus to the settings customization launcher',
  )

  await page.close()

  page = await browser.newPage({ width: 390, height: 844, mobile: true })
  await page.call('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-motion', value: 'reduce' }],
  })
  await page.goto(`${origin}/#/monitor/diagnostics`)
  await expect(
    `${visible(compactSettings)} && !${visible(desktopSettings)}`,
    'Compact Diagnostics did not replace the right rail with its launcher',
  )
  await expect(
    `(() => {
    const dock = ${navigation}
    const links = [...dock?.querySelectorAll('a[href^="#/"]') || []].map(link => link.getAttribute('href'))
    return links.join(' ') === '#/monitor/diagnostics #/monitor/connections #/traffic/proxies #/traffic/exits'
  })()`,
    'Compact navigation did not keep the four quick links in order',
  )
  await click(query('button[aria-label="All pages"]'), 'Could not open the compact navigation menu')
  const compactNavigation = query('dialog[aria-label="All pages"][open]')
  for (const group of ['Monitoring', 'Traffic and rules', 'System']) {
    await expect(
      hasText(compactNavigation, group),
      `Compact navigation did not show the ${group} group`,
    )
  }
  await click(
    navigationLink('/monitor/logs', compactNavigation),
    'Could not open Logs in the compact menu',
  )
  await expect(
    `location.hash === '#/monitor/logs' && !${visible(compactNavigation)}`,
    'The compact menu did not dismiss on navigation to Logs',
  )
  await click(
    navigationLink('/monitor/diagnostics'),
    'Could not return to Diagnostics from compact navigation',
  )
  await click(compactSettings, 'Could not open the compact page settings')
  const settingsDialog = query('dialog[aria-label="Page settings"][open]')
  await expect(visible(settingsDialog), 'Compact page settings did not open as a labeled dialog')
  await expect(
    `(${sidebarStatsToggle(settingsDialog)})?.checked === ${!showedStats} && !(${autoSwitch(settingsDialog)}) && !${hasText(settingsDialog, 'Split overview page')}`,
    'Compact Diagnostics did not show its remaining settings in its own dialog',
  )
  assert.equal(
    await page.evaluate(`Boolean(${within(settingsDialog, 'nav, a[href*="/settings"]')})`),
    false,
  )
  await click(
    within(settingsDialog, 'button[aria-label="Close"]'),
    'Could not close compact page settings',
  )
  await expect(`!${visible(settingsDialog)}`, 'Compact page settings dialog did not close')
  await expect(
    `document.activeElement === (${compactSettings})`,
    'Compact settings did not restore launcher focus',
  )
  for (const from of ['/system/network', '/system/settings']) {
    for (const [search, action] of cacheSearches) {
      await page.goto(`${origin}/#${from}`)
      await expect(`location.hash === '#${from}'`, `Could not open ${from} on mobile`)
      await replaceInput(searchBox, search, `Could not search for ${search} from ${from} on mobile`)
      await click(cacheResult(action), `Could not select the mobile ${action} result`)
      await expect(
        `${visible(settingsDialog)} && document.activeElement === (${byText('button', action, settingsDialog)})`,
        `Mobile search from ${from} did not reveal page settings and focus ${action}`,
      )
      assert.equal(cacheFlushes, 0, 'Mobile search unexpectedly flushed a cache')
      await click(
        within(settingsDialog, 'button[aria-label="Close"]'),
        'Could not close Network page settings',
      )
    }
  }
  await click(navigationLink('/traffic/proxies'), 'Could not open compact Proxies')
  await expect(
    `location.hash === '#/traffic/proxies' && ${visible(fixtureB)}`,
    'Compact Proxies did not show node cards',
  )
  const mobileGrid = await cardGrid()
  assert.deepEqual(
    mobileGrid,
    {
      columns: 2,
      fixedSize: true,
      horizontalGap: [8],
      verticalGap: null,
      fitsViewport: true,
    },
    'The 390px viewport did not fit two 176×96 node cards with an 8px gap',
  )
  await click(compactSettings, 'Could not reopen page settings for compact Proxies')
  await expect(
    `(${autoSwitch(settingsDialog)})?.checked && !(${sidebarStatsToggle(settingsDialog)})`,
    'Compact Proxies did not show the current automatic mode or retained Diagnostics settings',
  )
  await page.close()

  nodeCandidates = rankingCandidates
  page = await browser.newPage({ width: 320, height: 720, mobile: true })
  await page.goto(`${origin}/#/traffic/proxies`)
  await expect(
    cardOrderIs(rankedNames),
    'The full ranked list did not render on the narrow viewport',
  )
  const narrowGrid = await cardGrid()
  assert.deepEqual(
    narrowGrid,
    {
      columns: 1,
      fixedSize: true,
      horizontalGap: [],
      verticalGap: 8,
      fitsViewport: true,
    },
    'The 320px viewport overflowed or changed the card size',
  )
  await page.goto(`${origin}/?narrow-table=1#/traffic/rules`)
  await expect(
    `(${ruleTableRegion})?.scrollWidth > (${ruleTableRegion})?.clientWidth`,
    'The narrow rule table did not keep wide rows within its scroll region',
  )
  for (let step = 0; step < 30; step++) {
    await pressKey('Tab', 9)
    if (await page.evaluate(`document.activeElement === (${ruleTableRegion})`)) break
  }
  await expect(`document.activeElement === (${ruleTableRegion})`, 'The rule table was outside the Tab order')
  await pressKey('ArrowRight', 39)
  await expect(
    `(${ruleTableRegion}).scrollLeft > 0 && document.documentElement.scrollWidth <= innerWidth`,
    'Keyboard scrolling did not move the rule table independently of the narrow page',
  )
  for (const [path, message] of [
    ['/traffic/rules', 'No matching rules'],
    ['/traffic/exits', 'No matching proxy groups'],
  ]) {
    await page.goto(origin + '/#' + path)
    const filter = query(path === '/traffic/rules' ? 'input[placeholder="Search | Regex"]' : 'input[placeholder^="Search proxy"]')
    await replaceInput(filter, 'unmatched-example-54321', 'Could not enter the search query')
    await expect(
      `[...document.querySelectorAll('p[role=status]')].some(el => el.textContent.includes(${JSON.stringify(message)}) && /0 matches out of [1-9]/.test(el.textContent))`,
      'The narrow search did not distinguish zero matches from the total',
    )
    await click(byText('button', 'Clear search'), 'The narrow clear button was outside the viewport')
    await expect(
      `(${filter})?.value === '' && document.activeElement === (${filter})`,
      'Clearing search did not return focus to the empty search field',
    )
  }
  await page.goto(origin + '/#/system/settings')
  await click(query('button[aria-label="Dashboard settings"]'), 'Could not open the dashboard configuration')
  const configuration = await page.call('Accessibility.getFullAXTree')
  for (const name of [
    'Export settings to file', 'Import settings from file',
    'Upload settings to core', 'Delete uploaded settings from core',
  ]) {
    assert.equal(configuration.nodes.filter((n) => n.role?.value === 'button' && n.name?.value === name).length, 1,
      'Missing or ambiguous configuration button: ' + name)
  }
  await page.close()
  nodeCandidates = candidates

  coreStatus = 'stopped'
  page = await browser.newPage()
  await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: "localStorage.removeItem('setup/local-credential');",
  })
  await page.goto(`${origin}/#/setup?returnTo=diagnostics`)
  await expect(
    `location.hash.startsWith('#/login') && Boolean(${setupPassword})`,
    'Legacy setup did not open the password form',
  )
  await replaceInput(setupPassword, password, 'Could not enter the password with Mihomo stopped')
  await click(setupSubmit, 'The stopped core prevented submitting the Panel sign-in form')
  const startCore = byText('button', 'Start')
  await expect(
    `location.hash.startsWith('#/system/core') && !(${setupPassword}) && (${startCore})?.disabled === false`,
    'The stopped core did not open authenticated start controls after a single sign-in',
  )

  console.log(
    'Managed Panel sign-in, lifecycle access, node cards, and responsive page settings passed',
  )
  console.log(
    `Node card columns at 1920px, 390px, 320px: ${widescreenGrid.columns}, ${mobileGrid.columns}, ${narrowGrid.columns}`,
  )
} finally {
  browser?.close()
  await chrome?.close()
  server.closeAllConnections?.()
  await new Promise((resolve) => server.close(resolve))
  await mihomo.close()
  await assets.close()
}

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
const now = new Date().toISOString()
const diagnostics = {
  version: 1,
  scoresAt: now,
  purityAt: null,
  scoresMaxAge: 3600,
  purityMaxAge: 3600,
  refresh: null,
  events: [],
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
const jobPolls = []
let coreStatus = 'running'
let autoFallback = true
let fallbackIntervalSeconds = 300
let activeId = 'node-a'
let preferredId = null
let selectJob = false
let backgroundJob = false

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
    return forward(response, mihomo.url + request.url.slice('/mihomo-api'.length))
  }
  if (request.method === 'GET') {
    switch (url.pathname) {
      case '/autofallback/state.json':
        return json(response, diagnostics)
      case '/autofallback/core': {
        const job = url.searchParams.get('job')
        const core = {
          ...revisions,
          status: coreStatus,
          autoFallback,
          current: 'v1.19.33',
          previous: null,
          busy: selectJob || backgroundJob,
          nodeSelectionBusy: selectJob,
          message: '',
        }
        if (job) {
          assert.equal(job, 'select-fixture')
          jobPolls.push(job)
          const status = jobPolls.length === 1 ? 'running' : 'ok'
          if (status === 'ok') {
            activeId = preferredId = 'node-b'
            selectJob = core.busy = false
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
          nodes: candidates,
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
  mutations.push(change)
  assert.equal(change.revision, revision)
  if (change.action === 'mode') {
    autoFallback = change.enabled
    return json(response, { job: null })
  }
  if (change.action === 'interval') {
    fallbackIntervalSeconds = change.seconds
    return json(response, { job: null })
  }
  assert.equal(change.action, 'select')
  assert.equal(change.id, 'node-b')
  assert.equal(autoFallback, false)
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
  let page = await browser.newPage()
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

  async function replaceInput(expression, value, message) {
    await click(expression, message)
    const controlA = { key: 'a', code: 'KeyA', modifiers: 2, windowsVirtualKeyCode: 65 }
    await page.call('Input.dispatchKeyEvent', { ...controlA, type: 'keyDown' })
    await page.call('Input.dispatchKeyEvent', { ...controlA, type: 'keyUp' })
    await page.call('Input.insertText', { text: value })
  }

  const byText = (selector, text, root = 'document') =>
    `[...(${root})?.querySelectorAll(${JSON.stringify(selector)}) || []].find(item => item.textContent.trim() === ${JSON.stringify(text)})`
  const query = (selector) => `document.querySelector(${JSON.stringify(selector)})`
  const within = (root, selector) => `(${root})?.querySelector(${JSON.stringify(selector)})`
  const diagnosticsHeading = byText('h1', 'Diagnostics')
  const pickerHeading = byText('h1', 'Choose proxy node')
  const picker = query('main')
  const card = (name) => `[...(${picker})?.querySelectorAll('button[aria-pressed]') || []].find(
    button => document.getElementById(button.getAttribute('aria-labelledby'))?.textContent.trim() === ${JSON.stringify(name)}
  )`
  const fixtureA = card('Fixture A')
  const fixtureB = card('Fixture B')
  const selected = (button) => `${button}?.getAttribute('aria-pressed') === 'true'`
  const desktopSettings = query('aside[aria-label="Page settings"]')
  const compactSettings = query('button[aria-label="Page settings"]')
  const navigation = query('nav[aria-label="Navigation"]')
  const navigationLink = (path, root = navigation) => within(root, `a[href="#${path}"]`)
  const hasText = (root, text) => `(${root})?.innerText.includes(${JSON.stringify(text)})`
  const autoSwitch = (root = desktopSettings) => within(root, '[role="switch"]')
  const overviewToggle = (root = desktopSettings) =>
    within(byText('label', 'Split overview page', root), 'input[type="checkbox"]')
  const checkInterval = within(desktopSettings, 'input[type="number"]')
  const visible = (element) => `Boolean((${element})?.getClientRects().length)`

  await page.goto(`${origin}/#/monitor/diagnostics`)
  const setupPassword = query('input[type="password"]')
  const setupSubmit = byText('button', 'Sign in')
  await expect(
    `location.hash.startsWith('#/login') && (${setupPassword})?.autocomplete === 'current-password' && !document.querySelector('form input:not([type="password"])')`,
    'Fresh direct link did not show password-only managed sign-in',
  )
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
  await expect(
    `document.querySelector('table')?.innerText.includes('Fixture A')`,
    'Diagnostics did not render the score table',
  )
  await expect(
    `${visible(overviewToggle())} && !(${autoSwitch()})`,
    'Diagnostics did not show its own Overview settings in the right rail',
  )
  assert.equal(
    await page.evaluate(`Boolean(${within(desktopSettings, 'nav, a[href*="/settings"]')})`),
    false,
  )
  for (const group of ['Monitoring', 'Traffic and rules', 'System']) {
    await expect(hasText(navigation, group), `Desktop navigation did not show the ${group} group`)
  }

  await click(query('nav a[aria-label="Proxies"]'), 'Could not reach Proxies from the sidebar')
  await expect(
    `location.hash === '#/traffic/proxies' && Boolean(${pickerHeading})`,
    'Proxies did not show its node picker',
  )
  await expect(
    `${visible(desktopSettings)} && !${visible(compactSettings)} && ${visible(autoSwitch())} && !(${overviewToggle()})`,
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
    `${visible(within(`(${byText('span', 'Sort by', desktopSettings)})?.closest('label')`, 'select'))} && !(${autoSwitch()}) && !(${overviewToggle()})`,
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

  await click(fixtureB, 'Fixture B card did not become selectable')
  await expect(
    `${selected(fixtureB)} && !(${selected(fixtureA)})`,
    'The selection job did not update the selected card',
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

  backgroundJob = true
  await page.reload()
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)} && (${autoSwitch()})?.checked === false`,
    'Selected node and manual mode did not persist after reload',
  )
  assert.equal(mutations.length, 2, 'Reload should only read the saved selection')

  await click(autoSwitch(), 'A background health check prevented enabling automatic failover')
  await expect(
    `(${autoSwitch()})?.checked && (${fixtureA})?.matches(':disabled, [aria-disabled="true"]')`,
    'Automatic mode did not return or manual selection was still enabled',
  )
  assert.deepEqual(mutations[2], { action: 'mode', enabled: true, revision })
  backgroundJob = false
  await page.reload()
  await expect(
    `(${autoSwitch()})?.checked && ${selected(fixtureB)}`,
    'Automatic mode and the current card did not persist after reload',
  )
  assert.equal(mutations.length, 3, 'Reload should only read the saved automatic mode')

  await expect(
    `(${checkInterval})?.value === '300'`,
    'Right page settings did not show the fallback interval',
  )
  await replaceInput(checkInterval, '420', 'Could not focus the fallback interval')
  await click(byText('button', 'Save', desktopSettings), 'Could not save the fallback interval')
  assert.notEqual(
    await waitFor(() => mutations.length === 4),
    null,
    'Fallback interval did not reach the Panel',
  )
  assert.deepEqual(mutations[3], { action: 'interval', seconds: 420, revision })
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
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)}`,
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
    `location.hash === '#/monitor/diagnostics' && document.querySelector('table')?.innerText.includes('Fixture A')`,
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
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)}`,
    'Old Core node anchor did not open the Proxies page',
  )

  await click(query('nav a[aria-label="Diagnostics"]'), 'Could not return to Diagnostics')
  await expect(
    `location.hash === '#/monitor/diagnostics' && Boolean(${overviewToggle()})`,
    'The right rail did not update to the Diagnostics settings',
  )
  const wasSplit = await page.evaluate(`(${overviewToggle()}).checked`)
  await click(overviewToggle(), 'Could not edit the moved Overview setting')
  await expect(`(${overviewToggle()})?.checked === ${!wasSplit}`, 'Overview control did not update')
  await page.reload()
  await expect(
    `(${overviewToggle()})?.checked === ${!wasSplit}`,
    'Overview setting did not persist after reload',
  )

  await page.goto(`${origin}/#/settings?section=overviewSettings`)
  await expect(
    `location.hash === '#/monitor/diagnostics#diagnostics-overview' && Boolean(${overviewToggle()})`,
    'The previous Overview settings link did not reach its new location',
  )

  const { identifier: expiredSeed } = await page.call('Page.addScriptToEvaluateOnNewDocument', {
    source: `localStorage.setItem('setup/local-credential', JSON.stringify({
      uuid: 'legacy-panel', password: 'expired-fixture-password'
    }));`,
  })
  await page.goto(`${origin}/#/traffic/proxies`)
  await expect(
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)}`,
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
    `location.hash === '#/traffic/proxies' && ${selected(fixtureB)}`,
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
    `location.hash === '#/monitor/diagnostics' && document.querySelector('table')?.innerText.includes('Fixture A')`,
    'Managed sign-in did not use the same-origin Panel when a remote backend was supplied',
  )

  for (const [route, setting, staleSetting] of [
    ['/monitor/connections', 'Hide connection regex', 'Split overview page'],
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
  if (!wasSplit) {
    await page.goto(`${origin}/#/overview`)
    await expect(
      `location.hash === '#/monitor/overview'`,
      'Legacy Overview did not open the enabled Overview page',
    )
  }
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
    `(${overviewToggle(settingsDialog)})?.checked === ${!wasSplit} && !(${autoSwitch(settingsDialog)})`,
    'Compact Diagnostics did not show the saved Overview setting in its own dialog',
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
  await click(navigationLink('/traffic/proxies'), 'Could not open compact Proxies')
  await expect(
    `location.hash === '#/traffic/proxies' && ${visible(fixtureB)}`,
    'Compact Proxies did not show node cards',
  )
  await click(compactSettings, 'Could not reopen page settings for compact Proxies')
  await expect(
    `(${autoSwitch(settingsDialog)})?.checked && !(${overviewToggle(settingsDialog)})`,
    'Compact Proxies did not show the current automatic mode or retained Diagnostics settings',
  )
  await page.close()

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
} finally {
  browser?.close()
  await chrome?.close()
  server.closeAllConnections?.()
  await new Promise((resolve) => server.close(resolve))
  await mihomo.close()
  await assets.close()
}

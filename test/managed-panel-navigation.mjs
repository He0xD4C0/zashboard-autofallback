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
let autoFallback = true
let activeId = 'node-a'
let preferredId = null
let selectJob = false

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
          status: 'running',
          autoFallback,
          current: 'v1.19.33',
          previous: null,
          busy: selectJob,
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
    assert.notEqual(
      await waitFor(() => page.evaluate(expression), { timeout: 10000 }),
      null,
      message,
    )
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

  const byText = (selector, text, root = 'document') =>
    `[...(${root})?.querySelectorAll(${JSON.stringify(selector)}) || []].find(item => item.textContent.trim() === ${JSON.stringify(text)})`
  const query = (selector) => `document.querySelector(${JSON.stringify(selector)})`
  const diagnosticsHeading = byText('h1', 'Diagnostics')
  const pickerHeading = byText('h1', 'Choose proxy node')
  const picker = query('section[aria-labelledby="managed-proxy-nodes-title"]')
  const currentNode = `(${picker})?.querySelector('dl dd')?.textContent.trim()`
  const desktopTools = query('aside[aria-label="Tools and settings"]')
  const compactTools = query('button[aria-label="Tools and settings"]')
  const settingsMenu = `(${desktopTools})?.querySelector('nav[aria-label="Settings"]')`
  const visible = (element) => `Boolean((${element})?.getClientRects().length)`
  const overviewSection = query('#diagnostics-overview')
  const overviewToggle = `(${byText('label', 'Split overview page', overviewSection)})?.querySelector('input[type="checkbox"]')`

  await page.goto(`${origin}/#/diagnostics`)
  const setupPassword = query('input[type="password"]')
  await expect(
    `location.hash.startsWith('#/setup') && Boolean(${setupPassword})`,
    'Fresh direct link did not show setup',
  )
  await click(setupPassword, 'Could not focus the password input')
  await page.call('Input.insertText', { text: password })
  await click(byText('button', 'Submit'), 'Valid fixture password did not enable the setup form')
  await expect(
    `location.hash === '#/diagnostics' && Boolean(${diagnosticsHeading})`,
    'Setup did not return to the requested Diagnostics page',
  )
  await expect(
    `document.querySelector('table')?.innerText.includes('Fixture A')`,
    'Diagnostics did not render the score table',
  )

  await click(query('nav a[aria-label="Proxies"]'), 'Could not reach Proxies from the sidebar')
  await expect(
    `location.hash === '#/proxies' && Boolean(${pickerHeading})`,
    'Proxies did not show its node picker',
  )
  await expect(
    `${visible(desktopTools)} && !${visible(compactTools)}`,
    'Desktop Proxies did not show the right tools directory',
  )
  await expect(
    `(() => {
    const left = ${query('nav a[aria-label="Proxies"]')}
    const center = ${picker}
    const right = ${desktopTools}
    if (!left || !center || !right) return false
    return left.getBoundingClientRect().right <= center.getBoundingClientRect().left &&
      center.getBoundingClientRect().right <= right.getBoundingClientRect().left
  })()`,
    'Desktop navigation, node picker, and tools were not laid out left to right',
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
    `location.hash === '#/exits' && Boolean(${runtimeGroup}) && !(${pickerHeading})`,
    'Exits did not show runtime groups separately from node selection',
  )
  await click(
    query('[role="tab"][data-value="proxyProvider"]'),
    'Exits did not expose the provider tab',
  )
  await expect(`Boolean(${runtimeProvider})`, 'Exits did not render its runtime proxy providers')
  await click(query('nav a[aria-label="Proxies"]'), 'Could not return from Exits to Proxies')
  await expect(
    `location.hash === '#/proxies' && Boolean(${pickerHeading}) && !${runtimeProvider}`,
    'Runtime providers remained visible in the managed node picker',
  )

  await click(
    query('nav a[aria-label="Diagnostics"]'),
    'Could not return to Diagnostics from the sidebar',
  )
  await expect(
    `location.hash === '#/diagnostics' && Boolean(${diagnosticsHeading})`,
    'Sidebar did not open Diagnostics',
  )

  await page.goto(`${origin}/#/proxies`)
  await expect(
    `location.hash === '#/proxies' && ${currentNode} === 'Fixture A'`,
    'Direct Proxies link did not show the current node',
  )
  await click(
    `(${picker})?.querySelector('[role="switch"]')`,
    'Could not turn off automatic failover',
  )
  assert.notEqual(
    await waitFor(() => mutations.length === 1),
    null,
    'Turning off auto failover did not reach the Panel',
  )
  assert.deepEqual(mutations[0], { action: 'mode', enabled: false, revision })

  const fixtureB = `[...(${picker})?.querySelectorAll('li') || []].find(row => row.innerText.includes('Fixture B'))`
  await click(byText('button', 'Select node', fixtureB), 'Fixture B did not become selectable')
  await expect(
    `${currentNode} === 'Fixture B'`,
    'The selection job did not update the current node',
  )
  assert.deepEqual(mutations[1], { action: 'select', id: 'node-b', disconnect: false, revision })
  assert.ok(jobPolls.length >= 2, 'Browser did not wait for the node selection job to finish')

  await page.reload()
  await expect(
    `location.hash === '#/proxies' && ${currentNode} === 'Fixture B'`,
    'Selected node did not persist after reload',
  )
  assert.equal(mutations.length, 2, 'Reload should only read the saved selection')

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
    source: `localStorage.setItem('setup/api-list', ${JSON.stringify(JSON.stringify([legacyBackend]))});
      localStorage.setItem('setup/active-uuid', 'legacy-panel');`,
  })
  await page.reload()
  await expect(
    `location.hash === '#/proxies' && ${currentNode} === 'Fixture B'`,
    'Previously saved same-origin backend did not open the managed Proxies page',
  )
  await page.call('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  await click(
    query('nav a[aria-label="Diagnostics"]'),
    'Migrated profile lost Diagnostics navigation',
  )
  await expect(
    `location.hash === '#/diagnostics' && document.querySelector('table')?.innerText.includes('Fixture A')`,
    'Previously saved same-origin backend did not recover Diagnostics',
  )

  await expect(
    `${visible(settingsMenu)} && !(${byText('a', 'Overview settings', settingsMenu)})`,
    'The right Settings menu still listed the moved Overview settings',
  )
  await click(
    byText('a', 'Mihomo management', desktopTools),
    'Could not open managed core from the tools directory',
  )
  await expect(
    `location.hash === '#/core' && Boolean(${byText('h1', 'Mihomo management')}) && ${visible(desktopTools)}`,
    'The managed core route did not render within its desktop shell',
  )
  await page.goto(`${origin}/#/core#managed-nodes`)
  await expect(
    `location.hash === '#/core#managed-nodes' && document.activeElement?.id === 'managed-nodes'`,
    'Nested managed core node link no longer focused the node section',
  )

  await click(
    byText('a', 'Overview settings', desktopTools),
    'Overview was missing from the right tools directory',
  )
  await expect(
    `location.hash === '#/diagnostics#diagnostics-overview' && Boolean(${overviewToggle})`,
    'The right tools shortcut did not open the moved Overview settings',
  )
  const wasSplit = await page.evaluate(`(${overviewToggle}).checked`)
  await click(overviewToggle, 'Could not edit the moved Overview setting')
  await expect(`(${overviewToggle})?.checked === ${!wasSplit}`, 'Overview control did not update')
  await page.reload()
  await expect(
    `(${overviewToggle})?.checked === ${!wasSplit}`,
    'Overview setting did not persist after reload',
  )

  await page.goto(`${origin}/#/settings?section=overviewSettings`)
  await expect(
    `location.hash === '#/diagnostics#diagnostics-overview' && Boolean(${overviewToggle})`,
    'The previous Overview settings link did not reach its new location',
  )
  await page.close()

  page = await browser.newPage({ width: 390, height: 844, mobile: true })
  await page.call('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-motion', value: 'reduce' }],
  })
  await page.goto(`${origin}/#/diagnostics`)
  await expect(
    `${visible(compactTools)} && !${visible(desktopTools)}`,
    'Compact Diagnostics did not replace the right tools directory with its launcher',
  )
  await expect(
    `(() => {
    const dock = document.querySelector('nav[aria-label="Navigation"]')
    const labels = [...dock?.querySelectorAll('button') || []].map(button => button.getAttribute('aria-label') || button.textContent.trim())
    const proxies = labels.indexOf('Proxies')
    return proxies >= 0 && labels[proxies + 1] === 'Exits' && labels.includes('Diagnostics') && labels.includes('Tools and settings')
  })()`,
    'Compact navigation did not keep Exits beside Proxies alongside Diagnostics and tools',
  )
  await click(compactTools, 'Could not open the compact tools directory')
  const toolsDialog = `[...document.querySelectorAll('[role="dialog"]')].find(dialog => {
    const title = document.getElementById(dialog.getAttribute('aria-labelledby'))
    return dialog.contains(title) && title.textContent.trim() === 'Tools and settings'
  })`
  await expect(visible(toolsDialog), 'Compact tools directory did not open as a labeled dialog')
  await click(
    byText('a', 'Overview settings', toolsDialog),
    'Compact tools did not offer Overview settings',
  )
  await expect(
    `location.hash === '#/diagnostics#diagnostics-overview'`,
    'Compact Overview shortcut did not navigate to the Overview settings',
  )
  await expect(`!${visible(toolsDialog)}`, 'Compact tools dialog remained open after navigation')
  await expect(
    `(${overviewToggle})?.checked === ${!wasSplit}`,
    'Compact Overview did not show the saved setting',
  )

  console.log(
    'Managed Panel navigation, node selection, and responsive tools browser regression passed',
  )
} finally {
  browser?.close()
  await chrome?.close()
  server.closeAllConnections?.()
  await new Promise((resolve) => server.close(resolve))
  await mihomo.close()
  await assets.close()
}

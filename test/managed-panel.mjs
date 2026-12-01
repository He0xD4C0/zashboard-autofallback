import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { connectBrowser, waitFor } from './lib/cdp.mjs'
import { launchChrome } from './lib/chrome.mjs'
import { DIST_DIR } from './lib/harness.mjs'
import { findFreePort } from './lib/ports.mjs'
import { serveDirectory } from './lib/static-server.mjs'

const password = 'fixture-panel-password'
const draftUrl = 'https://draft.invalid/sub?token=fixture-token'
const newRule = 'DOMAIN,probe.example,出口'
const requests = []
let revision = 1
let activeRevision = 1
let rules = []
let conflict = true
const subscriptions = [{ id: 'initial', name: 'Initial', enabled: true, position: 0, sources: [] }]
const ruleGroups = []
const candidates = ['A', 'B'].map((name, index) => ({
  id: `node-${name.toLowerCase()}`, name: `Fixture ${name}`, groupId: 'initial', sourceId: '',
  health: index ? 'degraded' : 'healthy', latencyMs: 10 + index * 25,
  score: 50 - index, lastChecked: null, eligible: true,
}))
const revisions = () => ({ revision, activeRevision, pending: revision !== activeRevision })
const json = (response, value, status = 200) => {
  response.writeHead(status, { 'Content-Type': 'application/json' })
  response.end(JSON.stringify(value))
}

const assets = await serveDirectory(DIST_DIR)
const handleRequest = async (request, response) => {
  const url = new URL(request.url, 'http://localhost')
  if (!url.pathname.startsWith('/autofallback/')) {
    const asset = await fetch(assets.url + request.url)
    response.writeHead(asset.status, { 'Content-Type': asset.headers.get('content-type') || '' })
    response.end(Buffer.from(await asset.arrayBuffer()))
    return
  }
  if (request.headers.authorization !== `Bearer ${password}`) {
    json(response, { error: 'Unauthorized' }, 401)
    return
  }
  const kind = url.pathname.split('/').at(-1)
  const job = url.searchParams.get('job')
  if (request.method === 'GET') {
    const snapshots = {
      core: { status: 'running', current: 'v1.19.33', previous: null, autoFallback: true, busy: false, message: '',
        ...(job && { job: { id: job, status: 'ok', message: '' } }) },
      subscriptions: { groups: subscriptions },
      rules: { groups: ruleGroups, localRules: rules },
      nodes: { autoFallback: true, activeId: 'node-a', preferredId: null, nodes: candidates },
    }
    return json(response, { ...snapshots[kind], ...revisions() })
  }
  let raw = ''
  for await (const part of request) raw += part
  const change = JSON.parse(raw)
  requests.push({ kind, ...change })
  assert.equal(change.revision, revision)
  switch (change.action) {
    case 'preview':
      return json(response, { name: change.name, source: 'fresh', nodes: [{ name: 'Preview node', type: 'ss', delayMs: 9 }] })
    case 'save-group':
      ruleGroups.push({ id: 'rules-custom', name: change.name, target: change.target, enabled: true, position: 0, sources: [] })
      revision++
      break
    case 'save-source': {
      const group = (kind === 'rules' ? ruleGroups : subscriptions).find((item) => item.id === change.groupId)
      group.sources.push({ id: 'new', name: change.name, host: new URL(change.url).hostname, enabled: change.enabled,
        cached: false, position: group.sources.length, behavior: change.behavior, format: change.format })
      revision++
      break
    }
    case 'local-rules':
      if (conflict) {
        conflict = false
        return json(response, { error: 'Fixture revision conflict' }, 409)
      }
      rules = change.rules
      revision++
      break
    case 'apply':
      activeRevision = revision
      return json(response, { job: 'publish-fixture' }, 202)
    case 'probe':
      break
    default:
      return json(response, { error: 'Unexpected fixture action' }, 400)
  }
  json(response, { job: null })
}
const server = createServer((req, res) => {
  void handleRequest(req, res).catch((error) => json(res, { error: String(error) }, 500))
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const debuggingPort = await findFreePort()
let chrome
let browser
try {
  chrome = await launchChrome({
    port: debuggingPort,
    args: ['--lang=en-US', ...(process.getuid?.() === 0 ? ['--no-sandbox'] : [])],
  })
  browser = await connectBrowser(debuggingPort)
  const page = await browser.newPage({ width: 390, height: 844, mobile: true })
  const origin = `http://127.0.0.1:${server.address().port}`
  await page.goto(`${origin}/#/traffic/subscriptions`)
  const dom = (code) => page.evaluate(`(() => {
    const el = (selector) => document.querySelector(selector)
    const section = (name) => el('[aria-labelledby="managed-' + name + '-title"]')
    const button = (text, within = document) => [...(within?.querySelectorAll('button') || [])]
      .find((item) => item.textContent.trim() === text)
    const click = (text, within) => button(text, within).click()
    const fill = (input, value) => { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })) }
    const body = () => el('main')?.innerText || ''
    ${code}
  })()`)
  const expect = async (code, message) => assert.notEqual(
    await waitFor(() => dom(`return Boolean(${code})`), { timeout: 8000 }), null, message,
  )

  await expect('el(\'input[type="password"]\')', 'Managed build must expose the local login')
  await dom(`fill(el('input[type="password"]'), ${JSON.stringify(password)}); click('Sign in')`)
  await expect('location.hash === "#/traffic/subscriptions" && section("subscriptions") && !section("local-rules")', 'Subscription controls did not load in their own page')
  await dom(`click('Add source', section('subscriptions'))`)
  await dom(`const form = section('subscriptions').querySelector('article form');
    fill(form.querySelector('input[type="text"], input:not([type])'), 'Draft');
    fill(form.querySelector('input[type="url"]'), ${JSON.stringify(draftUrl)})`)
  await page.goto(`${origin}/#/traffic/rules/manage`)
  await expect('section("local-rules") && !section("subscriptions")', 'Could not navigate away from the open subscription editor')
  await page.goto(`${origin}/#/traffic/subscriptions`)
  await expect(`section('subscriptions')?.querySelector('article form input[type="url"]')?.value === ${JSON.stringify(draftUrl)}`,
    'Unsaved subscription input did not survive changing pages')
  await dom(`click('Preview link', section('subscriptions').querySelector('article form'))`)
  await expect('el(\'dialog[open] .table\')?.innerText.includes("Preview node")', 'Draft preview did not render')
  assert.equal(requests.at(-1).action, 'preview')
  assert.equal(revision, 1, 'preview must not save')
  await dom(`el('dialog[open] [aria-label="Close" i]').click()`)
  await dom(`click('Save', section('subscriptions'))`)
  await expect('body().includes("draft.invalid")', 'Source draft did not appear')
  assert.equal(await dom('return body().includes("fixture-token")'), false)

  await page.goto(`${origin}/#/traffic/rules/manage`)
  await expect('section("rules") && section("local-rules") && !section("subscriptions")', 'Rules management did not open separately from Subscriptions')
  await dom(`click('Add group', section('rules'))`)
  await dom(`const form = section('rules').querySelector('form');
    fill(form.querySelector('input:not([type])'), 'Custom domains');
    const target = form.querySelector('select'); target.value = '出口';
    target.dispatchEvent(new Event('change', { bubbles: true })); click('Save', form)`)
  await expect('section("rules").querySelector("article")?.innerText.includes("Custom domains")', 'Rule group did not appear')
  assert.equal(requests.at(-1).target, '出口')

  await expect('!button("Add rule", section("local-rules")).disabled', 'Local rules did not finish loading')
  await dom(`click('Add rule', section('local-rules'))`)
  await dom(`const form = section('local-rules').querySelector('form');
    fill(form.querySelector('input'), ${JSON.stringify(newRule)}); click('Save', form)`)
  await expect('body().includes("Fixture revision conflict") && !button("Save", section("local-rules")).disabled', 'Rule conflict did not keep the editor usable')
  assert.equal(await dom(`return section('local-rules').querySelector('input').value`), newRule)
  await page.goto(`${origin}/#/traffic/subscriptions`)
  await expect('section("subscriptions") && !body().includes("Fixture revision conflict")', 'A rule-edit error leaked into Subscriptions')
  await page.goto(`${origin}/#/traffic/rules/manage`)
  await expect(`body().includes('Fixture revision conflict') && section('local-rules').querySelector('input').value === ${JSON.stringify(newRule)}`,
    'Returning to Rules management lost the conflict or the entered rule')
  await dom(`click('Save', section('local-rules'))`)
  await expect(`body().includes(${JSON.stringify(newRule)}) && !button("Apply").disabled`, 'Pending rule draft did not load')
  assert.equal(activeRevision, 1)
  await dom(`click('Apply')`)
  await expect(`body().includes('Active revision ${revision}') && !button('Apply')`, 'Apply did not update the active revision')

  await page.goto(`${origin}/#/traffic/subscriptions`)
  await expect(`body().includes('Active revision ${revision}') && body().includes('draft.invalid') && !button('Apply')`,
    'Publishing from Rules management did not activate the saved subscription draft')

  await page.goto(`${origin}/#/system/core`)
  await expect('button("Restart core") && !section("subscriptions") && !section("local-rules")', 'Core controls did not have their own page')

  await page.goto(`${origin}/#/traffic/proxies`)
  const fixtureBProbe = `el('button[aria-pressed][aria-labelledby$="-node-b"]')?.closest('article')?.querySelector('footer button')`
  await expect(`${fixtureBProbe}?.disabled === false`, 'The Proxies page did not show the node test action')
  await dom(`${fixtureBProbe}.click()`)
  assert.notEqual(await waitFor(() => requests.at(-1)?.action === 'probe', { timeout: 8000 }), null)
  assert.deepEqual(requests.at(-1), { kind: 'nodes', action: 'probe', id: 'node-b', revision })
  console.log('Managed Panel browser smoke passed')
} finally {
  browser?.close()
  await chrome?.close()
  server.closeAllConnections?.()
  await new Promise((done) => server.close(done))
  await assets.close()
}

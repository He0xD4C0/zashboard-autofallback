import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { connectBrowser, sleep, waitFor } from './lib/cdp.mjs'
import { launchChrome } from './lib/chrome.mjs'
import { DIST_DIR } from './lib/harness.mjs'
import { findFreePort } from './lib/ports.mjs'
import { serveDirectory } from './lib/static-server.mjs'

const password = 'fixture-panel-password'
const draftUrl = 'https://draft.invalid/sub?token=fixture-token'
const newRule = 'DOMAIN,probe.example,出口'
const parentRule = 'DOMAIN-SUFFIX,example,DIRECT'
const requests = []
let revision = 1
let activeRevision = 1
let rules = [parentRule]
let rulesPending = false
let review
function localConflicts(values) {
  if (!(values.includes(parentRule) && values.includes(newRule))) return []
  const parentFirst = values.indexOf(parentRule) < values.indexOf(newRule)
  return [{ first: 1, second: 2, target: parentFirst ? 'DIRECT' : '出口', relation: parentFirst ? 'covered' : 'partial' }]
}
let conflict = true
const subscriptions = [{
  id: 'initial', name: 'Initial', enabled: true, position: 0,
  sources: [{
    id: 'legacy', name: 'Legacy download', host: 'legacy.invalid', enabled: true, position: 0, cached: true,
    subscriptionMetadata: { lastSuccessAt: '2026-11-30T00:00:00Z', usage: null, usageRecorded: false },
  }],
}]
let savedPreviewCount = 0
let lastPreviewResult
const previewUsage = { uploadBytes: 1024, downloadBytes: 1024, totalBytes: 8192, expiresAt: '2030-01-01T00:00:00Z' }
const ruleGroups = []
const candidates = ['A', 'B'].map((name, index) => ({
  id: `node-${name.toLowerCase()}`, name: `Fixture ${name}`, groupId: 'initial', sourceId: '',
  health: index ? 'degraded' : 'healthy', latencyMs: 10 + index * 25,
  score: 50 - index, lastChecked: null, eligible: true,
}))
const revisions = () => ({ revision, activeRevision, pending: revision !== activeRevision, rulesPending })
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
        ...(job && { job: { id: job, status: 'ok', message: '', result: job === 'rules-fixture' ? review : undefined } }) },
      subscriptions: { groups: subscriptions },
      rules: { groups: ruleGroups, localRules: rules, localConflicts: localConflicts(rules) },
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
    case 'preview': {
      const nodes = Array.from({ length: 28 }, (_, i) => ({
        name: `Preview node ${i + 1}`, type: 'ss', delayMs: 9,
      }))
      if (change.url) return json(response, { name: change.name, source: 'fresh', nodes })
      const saved = subscriptions.find(group => group.id === change.groupId).sources.find(source => source.id === change.id)
      const checkedAt = new Date(Date.UTC(2026, 11, 1, 0, ++savedPreviewCount)).toISOString()
      const elapsedMs = 300
      if (savedPreviewCount === 3) {
        const issue = { stage: 'probe', code: 'probe_unavailable' }
        saved.subscriptionMetadata.lastAttempt = { status: 'error', issue, checkedAt, elapsedMs }
        return json(response, { error: draftUrl, issue, checkedAt, elapsedMs, lastResult: lastPreviewResult }, 503)
      }
      const reused = savedPreviewCount === 2
      const source = reused ? 'cache' : 'fresh'
      const warning = reused ? { stage: 'download', code: 'http_error', status: 503 } : undefined
      const sourceCheckedAt = reused ? lastPreviewResult.sourceCheckedAt : checkedAt
      const usage = savedPreviewCount < 4 ? previewUsage : null
      lastPreviewResult = { name: saved.name, source, nodes, checkedAt, elapsedMs, sourceCheckedAt, usage, usageRecorded: true, warning }
      saved.cached = true
      saved.subscriptionMetadata = {
        lastSuccessAt: sourceCheckedAt,
        usage, usageRecorded: true,
        lastPreview: { source, checkedAt, reachable: nodes.length, total: nodes.length },
        lastAttempt: { status: 'ok', source, checkedAt, elapsedMs, issue: warning },
      }
      return json(response, lastPreviewResult)
    }
    case 'save-group':
      rulesPending = true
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
    case 'validate-local-rule': {
      if (change.rule.startsWith('IP-CIDR,')) return json(response, { valid: false, error: 'cidr' })
      const next = [...rules]
      next[change.index] = change.rule
      return json(response, { valid: true, conflicts: localConflicts(next) })
    }
    case 'local-rules':
      if (conflict) {
        conflict = false
        return json(response, { error: 'Fixture revision conflict' }, 409)
      }
      rulesPending = true
      rules = change.rules
      revision++
      break
    case 'preview-rules': {
      const rows = rules.map((rule, index) => ({ rule, position: index + 3, kind: 'local', target: rule.split(',')[2] }))
      review = {
        previewId: 'review-' + revision, revision, activeRevision, ttlSeconds: 600,
        subscriptionsPending: true, warnings: [], conflicts: localConflicts(rules), rows,
        diff: rows.map(row => ({ before: null, after: row, changes: ['added'] })),
      }
      return json(response, { job: 'rules-fixture' }, 202)
    }
    case 'apply':
      if (rulesPending) assert.equal(change.previewId, review.previewId)
      rulesPending = false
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
  async function clickVisible(expression, message) {
    let point
    assert.notEqual(await waitFor(async () => {
      const previous = point
      point = await dom(`
        const item = ${expression}
        if (!item || item.matches(':disabled, [aria-disabled="true"]')) return null
        item.scrollIntoView({ block: 'center', inline: 'nearest' })
        const { x, y, width, height } = item.getBoundingClientRect()
        const [middleX, middleY] = [x + width / 2, y + height / 2]
        return item.contains(document.elementFromPoint(middleX, middleY)) ? [middleX, middleY] : null
      `)
      return point && previous && point.every((value, index) => value === previous[index])
    }, { timeout: 8000 }), null, message)
    await page.click(...point)
  }

  await expect('el(\'input[type="password"]\')', 'Managed build must expose the local login')
  await dom(`fill(el('input[type="password"]'), ${JSON.stringify(password)}); click('Sign in')`)
  await expect('location.hash === "#/traffic/subscriptions" && section("subscriptions") && !section("local-rules")', 'Subscription controls did not load in their own page')
  await expect('body().includes("Subscription metadata was not recorded with this cached download.")', 'A legacy download did not explain its missing metadata')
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
  await expect('body().includes("A successful download is needed to read traffic and expiry.")', 'An untested source did not explain its missing metadata')

  const preview = `el('dialog[open]')`
  const testSaved = `button('Test nodes', [...section('subscriptions').querySelectorAll('li')].find(item => item.innerText.includes('draft.invalid')))`
  const closePreview = `${preview}?.querySelector('[aria-label="Close" i]')`
  const revisionBeforePreview = revision
  await clickVisible(testSaved, 'Could not open preview for the saved subscription')
  await expect(`${preview}?.innerText.includes('Fresh download') && ${preview}?.innerText.includes('2 KiB of 8 KiB') && ${preview}?.innerText.includes('6 KiB') && ${preview}?.querySelector('time[datetime="2030-01-01T00:00:00Z"]')`,
    'Fresh preview did not show source, traffic usage, remaining traffic, and expiry')
  await clickVisible(closePreview, 'Could not close the fresh preview')
  await expect(`body().includes('Downloaded cache available') && body().includes('Last successful preview') && body().includes('Last successful download')`,
    'The saved source did not distinguish its downloaded cache from its preview result')

  await clickVisible(testSaved, 'Could not retry the same saved subscription')
  await expect(`${preview}?.innerText.includes('Used a cached download') && ${preview}?.innerText.includes('HTTP 503') && ${preview}?.innerText.includes('Values shown are from the last successful download.') && !!${preview}?.querySelector('table')`,
    'The cached source preview did not report the fresh download error alongside the node result')
  await clickVisible(`button('Retest', ${preview})`, 'Could not retest from the preview dialog')
  await expect(`${preview}?.innerText.includes('Connectivity test') && ${preview}?.innerText.includes('Previous preview result') && ${preview}?.innerText.includes('Elapsed') && !!${preview}?.querySelector('table')`,
    'The failed attempt did not keep the previous result or expose the stage and time')
  assert.equal(await dom('return body().includes("fixture-token")'), false, 'Preview displayed an error containing the subscription credential')
  await clickVisible(`button('Retry', ${preview})`, 'Could not retry after the reported error')
  await expect(`${preview}?.innerText.includes('Fresh download') && !${preview}?.innerText.includes('Previous preview result') && !${preview}?.innerText.includes('6 KiB') && ${preview}?.innerText.includes('The last successful download did not include the missing traffic or expiry information.')`,
    'Retry did not replace the prior result and explain missing traffic metadata from the upstream source')
  await clickVisible(closePreview, 'Could not close the retried preview')
  await expect(`!body().includes('Mihomo did not return the node connectivity results.')`, 'A succeeded retry left a stale error in the source row')
  assert.equal(revision, revisionBeforePreview, 'Saved previews must not change the draft revision')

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
  const requestCountBeforeInvalid = requests.length
  await dom(`const form = section('local-rules').querySelector('form');
    fill(form.querySelector('input'), 'DOMAIN,www.example.org,REJECT')`)
  await expect(`section('local-rules').innerText.includes('DIRECT / 出口') &&
    section('local-rules').innerText.includes('Unsupported rule target: REJECT') &&
    section('local-rules').querySelector('input').matches(':invalid')`, 'Unsupported rule target was not explained inline')
  await dom(`click('Save', section('local-rules'))`)
  assert.equal(requests.length, requestCountBeforeInvalid, 'Invalid rule was sent to the Panel')
  const beforeInvalidCidr = requests.filter(r => r.action === 'local-rules').length
  await dom(`const form = section('local-rules').querySelector('form');
    fill(form.querySelector('input'), 'IP-CIDR,192.0.2.1/24,DIRECT'); click('Save', form)`)
  await expect(`section('local-rules').innerText.includes('Enter a valid CIDR network')`, 'Invalid CIDR lacked a field error')
  assert.equal(requests.filter(r => r.action === 'local-rules').length, beforeInvalidCidr)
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
  const reviewTitle = 'Merged routing preview'
  await expect(`body().includes(${JSON.stringify(newRule)}) && button("Preview and apply")?.disabled === false`, 'Pending rule draft did not load')
  assert.equal(activeRevision, 1)
  await dom(`click('Preview and apply')`)
  await expect(`el('dialog[open]')?.innerText.includes(${JSON.stringify(reviewTitle)}) &&
    el('dialog[open]').innerText.includes('The overlap matches DIRECT first') &&
    el('dialog[open]').innerText.includes('This release includes the subscription draft.')`,
    'Mobile preview did not show the original winner or subscription impact')
  assert.equal(activeRevision, 1, 'Generating a preview published the draft')
  await dom(`el('dialog[open] summary').click()`)
  await expect(`el('dialog[open] table code')?.textContent === ${JSON.stringify(parentRule)}`, 'Full candidate order was not expandable')
  await dom(`el('dialog[open] button[aria-label="Close"]').click()`)
  await expect('!el("dialog[open]")', 'The preview did not close')
  await dom(`section('local-rules').querySelectorAll('ol > li')[1].querySelector('button').click()`)
  await expect(`section('local-rules').querySelector('ol > li code')?.textContent === ${JSON.stringify(newRule)}`, 'Moving the exception did not save the new order')
  await page.goto(`${origin}/#/traffic/subscriptions`)
  await expect('button("Preview and apply")?.disabled === false', 'The subscription entry could bypass rule preview')
  await page.call('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, mobile: false, deviceScaleFactor: 1 })
  await dom(`click('Preview and apply')`)
  await expect(`el('dialog[open]')?.innerText.includes('Rule 1 takes precedence on the overlap (出口)') &&
    el('dialog[open]')?.innerText.includes('This release includes the subscription draft.')`, 'Desktop subscription preview did not show the new winner and both drafts')
  await dom(`click('Confirm and apply', el('dialog[open]'))`)
  await expect(`body().includes('Active revision ${revision}') && body().includes('draft.invalid') && !button('Preview and apply')`,
    'Confirming from Subscriptions did not apply both drafts')
  await page.call('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, mobile: true, deviceScaleFactor: 1 })

  await page.goto(`${origin}/#/system/core`)
  await expect('button("Restart core") && !section("subscriptions") && !section("local-rules")', 'Core controls did not have their own page')

  await page.goto(`${origin}/#/traffic/proxies`)
  const fixtureBProbe = `el('button[aria-label="Test node Fixture B"]')`
  await expect(`${fixtureBProbe}?.disabled === false`, 'The Proxies page did not show the node test action')
  await dom(`${fixtureBProbe}.click()`)
  assert.notEqual(await waitFor(() => requests.at(-1)?.action === 'probe', { timeout: 8000 }), null)
  assert.deepEqual(requests.at(-1), { kind: 'nodes', action: 'probe', id: 'node-b', revision })

  const viewport = async (width, height, mobile) => {
    await page.call('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
    await page.call('Emulation.setTouchEmulationEnabled', { enabled: mobile })
  }
  async function tap(x, y) {
    await page.call('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] })
    await page.call('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
  }
  await page.goto(`${origin}/#/traffic/subscriptions`)
  for (const [width, height, touch] of [[390, 844, true], [1440, 900, false]]) {
    await viewport(width, height, touch)
    for (const fraction of [0, 0.5, 1]) {
      await clickVisible(testSaved, 'Could not open the saved preview')
      await expect(`${preview}?.querySelectorAll('tbody tr').length === 28`, 'Long preview table missing')
      const point = await dom(`
        const dialog = ${preview}, close = ${closePreview}
        const r = close.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2
        const scroller = dialog.querySelector('[role="region"]')
        if (!scroller || scroller.scrollHeight <= scroller.clientHeight) return null
        const position = (scroller.scrollHeight - scroller.clientHeight) * ${fraction}
        scroller.scrollTop = position
        if (Math.abs(scroller.scrollTop - position) > 1) return null
        if (!close.contains(document.elementFromPoint(x, y)) || dialog.scrollTop !== 0) return null
        return [x, y]
      `)
      assert.ok(point, `Close button covered at ${fraction * 100}% on ${width}px`)
      if (touch) await tap(...point)
      else await page.click(...point)
      await expect(`!${preview}`, 'One click at the fixed close button did not dismiss the table')
    }
  }

  await viewport(844, 390, true)
  await page.goto(`${origin}/#/monitor/diagnostics`)
  await expect(`el('.sidebar nav a[aria-current="page"]')`, 'Missing landscape navigation')
  for (const expanded of [false, true]) {
    const toggle = `el('.sidebar button[aria-label="Toggle sidebar"]')`
    if (expanded) {
      const center = await dom(`const r = ${toggle}.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]`)
      await tap(...center)
    }
    await expect(`${toggle}.getAttribute('aria-expanded') === '${expanded}'`, 'Sidebar state mismatch')
    for (const path of ['/monitor/diagnostics', '/monitor/logs', '/traffic/proxies', '/traffic/exits', '/system/settings']) {
      const target = `el('.sidebar nav a[href="#${path}"]')`
      const geometry = () => dom(`
        const r = ${target}.getBoundingClientRect()
        const nav = el('.sidebar nav').getBoundingClientRect()
        const x = r.x + r.width / 2, y = r.y + r.height / 2
        return { x, y, navTop: nav.top, navBottom: nav.bottom, navHeight: nav.height,
          visible: ${target}.contains(document.elementFromPoint(x, y)) }
      `)
      const settledGeometry = async () => {
        let last
        const settled = await waitFor(async () => {
          const current = await geometry()
          const stable = last && current.x === last.x && current.y === last.y && current.navBottom === last.navBottom
          last = current
          return stable
        }, { interval: 100, timeout: 3000 })
        assert.notEqual(settled, null, 'Landscape navigation did not finish scrolling')
        return last
      }
      let item = await settledGeometry()
      assert(item.navHeight >= 3 * 44, 'Sidebar statistics crowded out the landscape navigation')
      for (let i = 0; !item.visible && i < 8; i++) {
        const movingUp = item.y < item.navTop
        const startY = movingUp ? item.navTop + 20 : item.navBottom - 20
        const offset = Math.abs(item.y - (item.navTop + item.navBottom) / 2)
        const distance = (movingUp ? 1 : -1) * Math.min(item.navHeight - 40, offset)
        await page.call('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: item.x, y: startY }] })
        for (let step = 1; step <= 6; step++) {
          await page.call('Input.dispatchTouchEvent', {
            type: 'touchMove', touchPoints: [{ x: item.x, y: startY + distance * step / 6 }],
          })
        }
        // Pause before lifting the finger so the list stops on the intended row.
        await sleep(200)
        await page.call('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
        item = await settledGeometry()
      }
      assert(item.visible, `Could not reach ${path} by touch`)
      await tap(item.x, item.y)
      await expect(`location.hash === '#${path}'`, `Tapping ${path} did not navigate`)
    }
  }
  console.log('Short landscape touch navigation and fixed preview close targets passed')
  console.log('Managed Panel browser smoke passed')
} finally {
  browser?.close()
  await chrome?.close()
  server.closeAllConnections?.()
  await new Promise((done) => server.close(done))
  await assets.close()
}

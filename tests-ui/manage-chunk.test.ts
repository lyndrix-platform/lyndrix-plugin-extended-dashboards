import test from 'node:test'
import assert from 'node:assert/strict'
import { createOnce, manageChunkUrl } from '../app/ui/react/dash/entry/chunkUrl'

test('the chunk address is the bundle address with the file swapped, query kept', () => {
  assert.equal(
    manageChunkUrl('https://lyndrix.example/api/plugins/lyndrix.plugin.extended_dashboards/static/ui_bundle.js?v=1.2.3', '/x'),
    'https://lyndrix.example/api/plugins/lyndrix.plugin.extended_dashboards/static/ui_manage.js?v=1.2.3',
  )
  assert.equal(manageChunkUrl('http://127.0.0.1:8777/ui_bundle.js', '/x'), 'http://127.0.0.1:8777/ui_manage.js')
  assert.equal(manageChunkUrl('/static/ui_bundle.js?v=2#frag', '/x'), '/static/ui_manage.js?v=2#frag')
})

test('without a usable bundle address the static route of the plugin is used', () => {
  assert.equal(manageChunkUrl(null, '/api/plugins/p/static'), '/api/plugins/p/static/ui_manage.js')
  assert.equal(manageChunkUrl('', '/api/plugins/p/static'), '/api/plugins/p/static/ui_manage.js')
  assert.equal(manageChunkUrl('https://h/other.js?v=1', '/api/plugins/p/static'), '/api/plugins/p/static/ui_manage.js')
})

test('the chunk is loaded once; a failed try is forgotten so the next call tries again', async () => {
  let registered: { n: number } | undefined
  let injects = 0
  let failNext = true
  const once = createOnce(
    async () => {
      injects++
      if (failNext) throw new Error('503')
      registered = { n: injects }
    },
    () => registered,
  )
  await assert.rejects(once.load())
  assert.equal(once.peek(), undefined)
  const [a, b] = await Promise.all([(failNext = false, once.load()), once.load()])
  assert.equal(injects, 2)
  assert.equal(a, b)
  assert.equal(await once.load(), a)
  assert.equal(injects, 2, 'a loaded chunk is not fetched again')
})

test('a script that ran without registering the chunk counts as a failure', async () => {
  let injects = 0
  const once = createOnce(async () => { injects++ }, () => undefined)
  await assert.rejects(once.load())
  await assert.rejects(once.load())
  assert.equal(injects, 2)
})

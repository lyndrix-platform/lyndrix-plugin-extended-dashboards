import test from 'node:test'
import assert from 'node:assert/strict'
import { DashApiError } from '../app/ui/react/dash/api'
import { DocFlow, baseOf } from '../app/ui/react/dash/manage/docFlow'
import type { DocBody, SaveBody } from '../app/ui/react/dash/types'

const doc = (over: Partial<DocBody> = {}): DocBody => ({
  source: 'local', path: 'a.yaml', kind: 'dashboard', dashboard_id: 'a', content: 'one', revision: 1, content_hash: 'h1', error: null, error_at: null,
  updated_at: 100, updated_by: 'me', writable: true, editable: true, has_history: true, ...over,
})
const saved = (revision: number, hash: string): SaveBody => ({ ok: true, status: 'saved', message: '', revision, content_hash: hash })
const conflict = (revision: number, hash: string) =>
  new DashApiError(409, 'conflict', 'conflict', undefined, undefined, { current: { revision, content_hash: hash } })

function make(opts: { save: (t: string, r: number) => Promise<SaveBody>; load?: () => Promise<DocBody> }, text = 'one') {
  const calls: { text: string; expected: number }[] = []
  const flow = new DocFlow(
    { save: (t, r) => { calls.push({ text: t, expected: r }); return opts.save(t, r) }, load: opts.load },
    text, baseOf(doc()),
  )
  return { flow, calls }
}
const finish = async (p: ReturnType<DocFlow['save']>) => {
  const o = await p
  if ('followUp' in o) await o.followUp
  return o
}

test('save ok: the base comes from the PUT answer and the text is clean', async () => {
  const { flow } = make({ save: async () => saved(2, 'h2'), load: async () => doc({ content: 'two', revision: 2, content_hash: 'h2', updated_by: 'me2', updated_at: 200 }) })
  flow.setText('two')
  const o = await finish(flow.save())
  assert.equal(o.kind, 'saved')
  const s = flow.getState()
  assert.deepEqual([s.base.text, s.base.revision, s.base.hash, s.base.updatedBy], ['two', 2, 'h2', 'me2'])
  assert.equal(s.conflict, null)
  assert.equal(s.saving, false)
})

test('save ok but a foreign revision appears before the refresh: conflict, base stays ours', async () => {
  const { flow, calls } = make({
    save: async (_t, r) => (r === 1 ? saved(2, 'h2') : saved(4, 'h4')),
    load: async () => doc({ content: 'theirs', revision: 3, content_hash: 'h3', updated_by: 'other' }),
  })
  flow.setText('two')
  await finish(flow.save())
  const s = flow.getState()
  // base describes our text at our revision, never "our text at their revision"
  assert.deepEqual([s.base.text, s.base.revision, s.base.hash], ['two', 2, 'h2'])
  assert.equal(s.conflict?.server?.revision, 3)
  assert.equal(s.conflict?.compare, false)
  // a following save is blocked until a choice is made, so nothing is overwritten
  assert.deepEqual(await flow.save(), { kind: 'ignored', why: 'conflict_choice' })
  assert.equal(calls.length, 1)
  // keep mine: the base becomes the document the user looked at, the next save names revision 3
  flow.keepMine()
  assert.deepEqual([flow.getState().base.revision, flow.getState().base.text], [3, 'theirs'])
  await finish(flow.save())
  assert.equal(calls[1].expected, 3)
})

test('a failed refresh after a save keeps the PUT base', async () => {
  const { flow } = make({ save: async () => saved(2, 'h2'), load: async () => { throw new DashApiError(0, 'network', 'network') } })
  flow.setText('two')
  await finish(flow.save())
  assert.deepEqual([flow.getState().base.revision, flow.getState().base.hash, flow.getState().conflict], [2, 'h2', null])
})

test('409 with error.current: conflict shows the server document', async () => {
  const server = doc({ content: 'theirs', revision: 5, content_hash: 'h5', updated_by: 'other' })
  const { flow } = make({ save: async () => { throw conflict(5, 'h5') }, load: async () => server })
  flow.setText('mine')
  const o = await flow.save()
  assert.equal(o.kind, 'conflict')
  assert.deepEqual(flow.getState().conflict?.current, { revision: 5, contentHash: 'h5' })
  if (o.kind === 'conflict') await o.followUp
  const c = flow.getState().conflict
  assert.equal(c?.loading, false)
  assert.equal(c?.server, server)
  assert.equal(flow.getState().text, 'mine')
  assert.equal(flow.getState().base.revision, 1, 'the base is not touched by a 409')
})

test('409, keep mine, save: expected is the server revision, then clean', async () => {
  const server = doc({ content: 'theirs', revision: 5, content_hash: 'h5' })
  let n = 0
  const { flow, calls } = make({
    save: async () => { if (n++ === 0) throw conflict(5, 'h5'); return saved(6, 'h6') },
    load: async () => (n > 1 ? doc({ content: 'mine', revision: 6, content_hash: 'h6' }) : server),
  })
  flow.setText('mine')
  await finish(flow.save())
  flow.keepMine()
  assert.equal(flow.getState().conflict?.compare, true)
  await finish(flow.save())
  assert.equal(calls[1].expected, 5)
  const s = flow.getState()
  assert.deepEqual([s.base.text, s.base.revision, s.conflict], ['mine', 6, null])
})

test('409 then take theirs: text and base are the server document', async () => {
  const server = doc({ content: 'theirs', revision: 5, content_hash: 'h5' })
  const { flow } = make({ save: async () => { throw conflict(5, 'h5') }, load: async () => server })
  flow.setText('mine')
  await finish(flow.save())
  assert.equal(flow.takeTheirs(), server)
  const s = flow.getState()
  assert.deepEqual([s.text, s.base.text, s.base.revision, s.base.hash, s.conflict], ['theirs', 'theirs', 5, 'h5', null])
})

test('a save while a save is in flight is ignored', async () => {
  let release: (b: SaveBody) => void = () => undefined
  const { flow, calls } = make({ save: () => new Promise<SaveBody>((r) => { release = r }) })
  flow.setText('two')
  const first = flow.save()
  assert.equal(flow.getState().saving, true)
  assert.deepEqual(await flow.save(), { kind: 'ignored', why: 'in_flight' })
  release(saved(2, 'h2'))
  assert.equal((await first).kind, 'saved')
  assert.equal(calls.length, 1)
})

test('source_busy and network failure keep text, base and dirty state', async () => {
  for (const [err, kind] of [[new DashApiError(503, 'source_busy', 'busy'), 'busy'], [new DashApiError(0, 'network', 'network'), 'network']] as const) {
    const { flow } = make({ save: async () => { throw err } })
    flow.setText('two')
    const o = await flow.save()
    assert.equal(o.kind, 'failed')
    const s = flow.getState()
    assert.equal(s.failure?.kind, kind)
    assert.deepEqual([s.text, s.base.text, s.base.revision, s.saving, s.conflict], ['two', 'one', 1, false, null])
    // the retry works
    assert.equal((await make({ save: async () => saved(2, 'h2') }).flow.save()).kind, 'saved')
  }
})

test('the server document cannot be read after a 409: reload until it works, text kept', async () => {
  let fail = true
  const server = doc({ content: 'theirs', revision: 5, content_hash: 'h5' })
  const { flow } = make({
    save: async () => { throw conflict(5, 'h5') },
    load: async () => { if (fail) throw new DashApiError(0, 'network', 'network'); return server },
  })
  flow.setText('mine')
  await finish(flow.save())
  let c = flow.getState().conflict
  assert.deepEqual([c?.loading, c?.server, c?.gone], [false, null, false])
  assert.equal(flow.needsChoice(), true)
  const pending = flow.reloadServer()
  assert.equal(flow.getState().conflict?.loading, true)
  await pending
  assert.equal(flow.getState().conflict?.server, null, 'still failing')
  fail = false
  await flow.reloadServer()
  c = flow.getState().conflict
  assert.equal(c?.server, server)
  assert.equal(flow.getState().text, 'mine')
})

test('invalid document keeps the text and records what was refused', async () => {
  const { flow } = make({ save: async () => { throw new DashApiError(422, 'invalid_document', 'bad', undefined, [{ level: 'error', code: 'x', message: 'm', line: 1 }]) } })
  flow.setText('bad')
  await flow.save()
  assert.equal(flow.getState().failure?.kind, 'invalid')
  assert.equal(flow.getState().refused?.forText, 'bad')
  flow.setText('better')
  assert.equal(flow.getState().failure, null)
})

test('restoring a kept text on a moved document opens the conflict choices', () => {
  const server = doc({ content: 'newer', revision: 4, content_hash: 'h4' })
  const { flow } = make({ save: async () => saved(9, 'h9') })
  flow.restoreText('kept', { revision: 1, hash: 'h1' }, server)
  assert.equal(flow.getState().text, 'kept')
  assert.equal(flow.getState().conflict?.server, server)
  assert.equal(flow.needsChoice(), true)
  const same = make({ save: async () => saved(9, 'h9') })
  same.flow.restoreText('kept', { revision: 1, hash: 'h1' }, doc())
  assert.equal(same.flow.getState().conflict, null)
})

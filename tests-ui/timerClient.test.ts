import test from 'node:test'
import assert from 'node:assert/strict'
import { DashApiError } from '../app/ui/react/dash/api'
import { createTimerFor, resetUnregistered } from '../app/ui/react/dash/cards/side/client'

const refused = () => new DashApiError(404, 'not_found', "tablet 'x' is not registered")

test('without a client id nothing is named', async () => {
  resetUnregistered()
  const sent: (string | null)[] = []
  await createTimerFor(null, async (id) => { sent.push(id) })
  assert.deepEqual(sent, [null])
})

test('a refused tablet is retried once without it and not named again', async () => {
  resetUnregistered()
  const sent: (string | null)[] = []
  const create = async (id: string | null) => {
    sent.push(id)
    if (id) throw refused()
  }
  await createTimerFor('tablet-x', create)
  await createTimerFor('tablet-x', create)
  assert.deepEqual(sent, ['tablet-x', null, null])
})

const fails = async (run: () => Promise<void>): Promise<boolean> => {
  try {
    await run()
    return false
  } catch {
    return true
  }
}

test('other errors are not retried', async () => {
  resetUnregistered()
  let calls = 0
  assert.equal(await fails(() => createTimerFor('tablet-x', async () => { calls++; throw new DashApiError(422, 'invalid_body', 'bad') })), true)
  assert.equal(calls, 1)
  assert.equal(await fails(() => createTimerFor('tablet-x', async () => { calls++; throw new Error('boom') })), true)
  assert.equal(calls, 2)
})

test('a known tablet is named', async () => {
  resetUnregistered()
  const sent: (string | null)[] = []
  await createTimerFor('tablet-x', async (id) => { sent.push(id) })
  assert.deepEqual(sent, ['tablet-x'])
})

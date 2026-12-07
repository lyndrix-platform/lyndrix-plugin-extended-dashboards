import test from 'node:test'
import assert from 'node:assert/strict'
import { SseParser } from '../app/ui/react/dash/sse'

const all = (chunks: string[]) => {
  const parser = new SseParser()
  return chunks.flatMap((chunk) => parser.push(chunk))
}

test('event name and data', () => {
  assert.deepEqual(all(['event: state\ndata: {"a":1}\n\n']), [{ event: 'state', data: '{"a":1}' }])
})

test('a frame without event is "message"', () => {
  assert.deepEqual(all(['data: hi\n\n']), [{ event: 'message', data: 'hi' }])
})

test('multi-line data is joined with a newline', () => {
  assert.deepEqual(all(['event: x\ndata: one\ndata: two\ndata:\ndata: four\n\n']), [{ event: 'x', data: 'one\ntwo\n\nfour' }])
})

test('comments and the retry frame produce no message', () => {
  const parser = new SseParser()
  assert.deepEqual(parser.push('retry: 3000\n\n: keep-alive\n\n'), [])
  assert.equal(parser.retry, 3000)
})

test('CRLF and lone CR line ends', () => {
  assert.deepEqual(all(['event: a\r\ndata: 1\r\n\r\n']), [{ event: 'a', data: '1' }])
  // a CR that ends a chunk may be half a CRLF, so the frame completes with the next bytes
  assert.deepEqual(all(['event: a\rdata: 1\r\r', 'data: 2\n\n']), [{ event: 'a', data: '1' }, { event: 'message', data: '2' }])
})

test('a CR at the end of a chunk waits for a possible LF', () => {
  assert.deepEqual(all(['event: a\r', '\ndata: 1\r', '\n\r', '\n']), [{ event: 'a', data: '1' }])
})

test('chunks split anywhere give the same result', () => {
  const text = 'retry: 1000\n\nevent: snapshot\ndata: {"states":{"demo/light.a":{"s":"on"}}}\n\n: ping\n\nevent: ping\ndata: {"now":5}\n\n'
  const whole = all([text])
  assert.equal(whole.length, 2)
  for (let cut = 1; cut < text.length; cut++) assert.deepEqual(all([text.slice(0, cut), text.slice(cut)]), whole, `cut at ${cut}`)
  assert.deepEqual(all([...text].map((c) => c)), whole)
})

test('a leading space after the colon is removed once, a missing one is fine', () => {
  assert.deepEqual(all(['data:  two\n\ndata:none\n\n']), [{ event: 'message', data: ' two' }, { event: 'message', data: 'none' }])
})

test('an unfinished frame is not delivered', () => {
  assert.deepEqual(all(['event: x\ndata: 1\n']), [])
})

test('byte order mark at the start is ignored', () => {
  assert.deepEqual(all(['﻿data: 1\n\n']), [{ event: 'message', data: '1' }])
})

test('the event name does not leak into the next frame', () => {
  assert.deepEqual(all(['event: a\ndata: 1\n\ndata: 2\n\n']), [{ event: 'a', data: '1' }, { event: 'message', data: '2' }])
})

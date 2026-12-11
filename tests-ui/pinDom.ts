// The browser the `pin` card tests run in: a DOM, a fake voice socket, a silent
// audio stack and a fake REST. Import this first: React reads `window` while it
// is being loaded, and node's mock timers must reach `window.setTimeout`.
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost/apps/x/dashboards?client=tablet-a' })
const g = globalThis as unknown as Record<string, unknown>
const win = dom.window as unknown as Record<string, unknown>
const define = (name: string, value: unknown) => Object.defineProperty(g, name, { configurable: true, writable: true, value })

for (const name of ['document', 'localStorage', 'HTMLElement', 'Element', 'Node', 'Event', 'MouseEvent', 'KeyboardEvent', 'PopStateEvent', 'MutationObserver']) define(name, win[name])
define('window', dom.window)
define('IS_REACT_ACT_ENVIRONMENT', true)
// The timers of the window are those of the test process, so `mock.timers` drives them.
for (const name of ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval']) {
  win[name] = (...args: unknown[]) => (g[name] as (...a: unknown[]) => unknown)(...args)
}

// In a bundle, React's async `act` opens a MessageChannel per flush and never closes it, which keeps the
// test process alive.
define('MessageChannel', class {
  port1: { onmessage: (() => void) | null } = { onmessage: null }
  port2 = { postMessage: () => void setImmediate(() => this.port1.onmessage?.()) }
})

export class FakeSocket {
  static readonly OPEN = 1
  static all: FakeSocket[] = []
  static get last(): FakeSocket {
    return FakeSocket.all[FakeSocket.all.length - 1]
  }
  readyState = 0
  binaryType = 'blob'
  /** every text message the page sent, parsed */
  sent: Record<string, unknown>[] = []
  onopen: (() => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  constructor(readonly url: string) {
    FakeSocket.all.push(this)
  }
  send(data: unknown) {
    if (typeof data === 'string') this.sent.push(JSON.parse(data))
  }
  close(code = 1000) {
    this.drop(code)
  }
  drop(code = 1006) {
    if (this.readyState === 3) return
    this.readyState = 3
    this.onclose?.({ code })
  }
  open() {
    this.readyState = 1
    this.onopen?.()
  }
  say(message: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
  /** the messages of the approval, without hello and the like */
  get commands() {
    return this.sent.filter((m) => !['hello', 'pong', 'mute'].includes(String(m.type)))
  }
}
define('WebSocket', FakeSocket)

define('AudioContext', class {
  state = 'running'
  currentTime = 0
  destination = {}
  audioWorklet = { addModule: async () => undefined }
  resume = async () => undefined
  close = async () => undefined
})
// The microphone never answers: no audio nodes are needed.
Object.defineProperty(g, 'navigator', { configurable: true, value: { userAgent: 'node', mediaDevices: { getUserMedia: () => new Promise(() => undefined) } } })

export interface Call { method: string; path: string; body: unknown }
export type Answer = [status: number, body?: unknown] | 'offline'
export const rest = {
  calls: [] as Call[],
  /** by "METHOD /path"; a function is asked each time */
  routes: new Map<string, Answer | (() => Answer | Promise<Answer>)>(),
  to(method: string, path: string): Call[] {
    return rest.calls.filter((c) => c.method === method && c.path === path)
  },
}
define('fetch', async (url: string, init: RequestInit = {}) => {
  const method = init.method ?? 'GET'
  const path = url.replace('/api/plugins/lyndrix.plugin.pin_approval', 'pin:').replace('/api/plugins/lyndrix.plugin.extended_dashboards', 'host:').split('?')[0]
  rest.calls.push({ method, path, body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined })
  const route = rest.routes.get(`${method} ${path}`)
  const answer = typeof route === 'function' ? await route() : route ?? [404, { detail: 'Not Found' }]
  if (answer === 'offline') throw new TypeError('offline')
  const [status, body] = answer
  return new Response(body === undefined ? null : JSON.stringify(body), { status })
})

export default dom

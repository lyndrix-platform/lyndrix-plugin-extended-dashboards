// The tests run under Node's runner; the repo carries no @types/node, so the
// few modules the tests use are declared here, loosely.
declare module 'node:test' {
  const test: (name: string, fn: () => void | Promise<void>) => void
  export { test }
  export default test
  export const beforeEach: (fn: () => void | Promise<void>) => void
  export const afterEach: (fn: () => void | Promise<void>) => void
  export const mock: {
    timers: { enable(options: { apis: string[]; now?: number }): void; tick(ms: number): void; reset(): void }
  }
  export const describe: (name: string, fn: () => void) => void
}
declare module 'node:assert/strict' {
  const assert: {
    (value: unknown, message?: string): void
    equal(actual: unknown, expected: unknown, message?: string): void
    deepEqual(actual: unknown, expected: unknown, message?: string): void
    notEqual(actual: unknown, expected: unknown, message?: string): void
    ok(value: unknown, message?: string): void
    throws(fn: () => unknown, expected?: unknown): void
    rejects(promise: Promise<unknown>, expected?: unknown): Promise<void>
    match(actual: string, expected: RegExp, message?: string): void
    doesNotMatch(actual: string, expected: RegExp, message?: string): void
  }
  export default assert
}
declare module 'node:fs' {
  export function readFileSync(path: string | URL, encoding: string): string
}
declare module 'node:crypto' {
  export function createHash(algorithm: string): { update(data: string, encoding: 'utf8'): { digest(encoding: 'hex'): string } }
}
declare module 'node:url' {
  export function fileURLToPath(url: string | URL): string
}
declare module 'jsdom' {
  export class JSDOM {
    constructor(html?: string, options?: { url?: string })
    window: Window & typeof globalThis
  }
}
// Not mocked by the tests: used to let pending promises run.
declare function setImmediate(callback: (value?: unknown) => void): unknown

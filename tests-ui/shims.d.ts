// The tests run under Node's runner; the repo carries no @types/node, so the
// few modules the tests use are declared here, loosely.
declare module 'node:test' {
  const test: (name: string, fn: () => void | Promise<void>) => void
  export default test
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
  }
  export default assert
}
declare module 'node:fs' {
  export function readFileSync(path: string | URL, encoding: string): string
}
declare module 'node:url' {
  export function fileURLToPath(url: string | URL): string
}

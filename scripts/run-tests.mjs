// Runs tests-ui/*.test.ts with Node's built-in test runner. The repo ships no
// test framework; this bundles the tests with esbuild (already installed as a
// Vite dependency) so they can import the TypeScript sources, then hands the
// result to `node --test`.
import { build } from 'esbuild'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const dir = 'tests-ui'
const entries = readdirSync(dir).filter((f) => f.endsWith('.test.ts')).map((f) => join(dir, f))
const out = mkdtempSync(join(tmpdir(), 'extended-dashboards-ui-tests-'))
try {
  await build({
    entryPoints: entries,
    outdir: out,
    bundle: true,
    platform: 'node',
    format: 'esm',
    outExtension: { '.js': '.mjs' },
    logLevel: 'warning',
    // `import css from './x.css?inline'` is a Vite feature; tests never load a stylesheet.
    loader: { '.css': 'text' },
    // The shell provides these at runtime; tests that need them import them from node_modules.
    banner: { js: "import { createRequire as __cr } from 'node:module'; const require = __cr(import.meta.url);" },
  })
  const files = entries.map((e) => join(out, e.slice(dir.length + 1).replace(/\.ts$/, '.mjs')))
  const r = spawnSync(process.execPath, ['--test', ...files], { stdio: 'inherit' })
  process.exitCode = r.status ?? 1
} finally {
  rmSync(out, { recursive: true, force: true })
}

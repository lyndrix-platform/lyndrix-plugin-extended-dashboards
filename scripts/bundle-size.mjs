// Prints the size of the built UI bundle and fails above the budget.
// The budget is part of the plugin's performance rules (README, "Performance").
import { readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

// What the bundle holds: the old wall, the dashboard runtime with its 22 built-in
// cards and the features (night, safety), the Jarvis satellite and the
// lucide icon subset. The card schemas are not in it: the host serves
// them (`GET /cards`). Measured 97.9 KB gzip (366 KB raw); budget = that rounded
// up to the next 10 KB (100) plus 20 KB headroom.
const BUDGET_GZIP_KB = 120
const file = new URL('../app/ui/static/ui_bundle.js', import.meta.url)
const raw = readFileSync(file)
const gzip = gzipSync(raw, { level: 9 })
const kb = (bytes) => (bytes / 1024).toFixed(1)
console.log(`ui_bundle.js  ${kb(raw.length)} KB raw, ${kb(gzip.length)} KB gzip (budget ${BUDGET_GZIP_KB} KB gzip)`)
if (gzip.length > BUDGET_GZIP_KB * 1024) {
  console.error('Bundle is over budget.')
  process.exit(1)
}

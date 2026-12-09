// Prints the size of the built UI files and fails above their budgets.
// The budgets are part of the plugin's performance rules (README, "Performance").
import { readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

// ui_bundle.js: what every page load parses. The old wall, the dashboard runtime with its
// 22 built-in cards and the features (night, safety), the Jarvis satellite, the lucide icon
// subset, and the loader of the management chunk. The card schemas are not in it: the host
// serves them (`GET /cards`). Budget 120 KB gzip (measured 100.8 KB, 374 KB raw).
//
// ui_manage.js: the management UI (documents, editor, sources, access, accounts), fetched only when
// ?manage=1 is opened; the wall tablets never load it. Budget = its measured size (29.8 KB
// gzip, 119 KB raw) rounded up to the next 10 KB (30) plus 10 KB.
const FILES = [
  { name: 'ui_bundle.js', budgetKb: 120 },
  { name: 'ui_manage.js', budgetKb: 40 },
]
const kb = (bytes) => (bytes / 1024).toFixed(1)
let failed = false
for (const { name, budgetKb } of FILES) {
  const raw = readFileSync(new URL(`../app/ui/static/${name}`, import.meta.url))
  const gzip = gzipSync(raw, { level: 9 })
  console.log(`${name.padEnd(13)} ${kb(raw.length).padStart(6)} KB raw, ${kb(gzip.length).padStart(6)} KB gzip (budget ${budgetKb} KB gzip)`)
  if (gzip.length > budgetKb * 1024) {
    console.error(`${name} is over budget.`)
    failed = true
  }
}
if (failed) process.exit(1)

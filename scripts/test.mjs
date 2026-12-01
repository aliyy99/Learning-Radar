// All automated checks:  npm test  (in the project root)
// 1. Backend tests (pytest)   2. Frontend production build (vite build)
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { IS_WIN } from './devtools.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const PY = path.join(ROOT, 'backend', '.venv', IS_WIN ? 'Scripts/python.exe' : 'bin/python')
const VITE = path.join(ROOT, 'frontend', 'node_modules', 'vite', 'bin', 'vite.js')

const steps = [
  ['Backend tests (pytest)', PY, ['-m', 'pytest', '-q'], path.join(ROOT, 'backend')],
  ['Frontend build (vite build)', process.execPath, [VITE, 'build'], path.join(ROOT, 'frontend')],
]
let failed = 0
for (const [label, cmd, args, cwd] of steps) {
  console.log(`\n▶ ${label}`)
  const r = spawnSync(cmd, args, { cwd, stdio: 'inherit', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } })
  if (r.status !== 0) {
    failed++
    console.error(`✗ ${label} failed${r.error ? `: ${r.error.message}` : ''}`)
  } else {
    console.log(`✓ ${label}`)
  }
}
console.log(failed ? `\n✗ ${failed} step(s) failed.` : '\n✓ All checks passed.')
process.exit(failed ? 1 : 0)

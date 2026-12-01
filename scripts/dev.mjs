// Learning Radar — one-command development environment:  npm run dev  (in the project root)
//
// 1. Pre-checks: Python virtual environment, frontend dependencies, .env, free ports
// 2. The backend (FastAPI, :8000) is started and we wait until /api/health is ready
// 3. The frontend (Vite, :5173) is started
// 4. On Ctrl+C or if either process crashes, BOTH are shut down with their child processes (no orphans left)

import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { IS_WIN, describeBusyPort, killTree, waitForHttp } from './devtools.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const BACKEND = path.join(ROOT, 'backend')
const FRONTEND = path.join(ROOT, 'frontend')
const PY = path.join(BACKEND, '.venv', IS_WIN ? 'Scripts/python.exe' : 'bin/python')
const VITE = path.join(FRONTEND, 'node_modules', 'vite', 'bin', 'vite.js')
const BACKEND_PORT = 8000
const FRONTEND_PORT = 5173

const c = (code) => (s) => (process.stdout.isTTY ? `\x1b[${code}m${s}\x1b[0m` : s)
const blue = c('34')
const magenta = c('35')
const red = c('31')
const green = c('32')
const dim = c('2')

function fail(msg) {
  console.error(red(msg))
  process.exit(1)
}

// --- 1. Pre-checks -------------------------------------------------------------
const problems = []
if (!existsSync(PY)) {
  problems.push(
    '✗ Python virtual environment not found (backend/.venv). Setup:\n' +
      '    cd backend\n    python -m venv .venv\n    .venv\\Scripts\\python -m pip install -r requirements.txt',
  )
}
if (!existsSync(VITE)) {
  problems.push('✗ Frontend dependencies are not installed. Setup:\n    cd frontend\n    npm install')
}
for (const [port, label] of [
  [BACKEND_PORT, 'Backend'],
  [FRONTEND_PORT, 'Frontend'],
]) {
  const msg = await describeBusyPort(port, label)
  if (msg) problems.push(msg)
}
if (problems.length) fail(problems.join('\n\n'))
if (!existsSync(path.join(BACKEND, '.env'))) {
  console.log(dim('⚠ No backend/.env — AI is not configured, so analyses cannot run (see .env.example).'))
}

// --- 2-3. Start the processes -----------------------------------------------
const children = []
let shuttingDown = false

function prefixStream(stream, tag) {
  let buf = ''
  stream.on('data', (chunk) => {
    buf += chunk.toString()
    const lines = buf.split(/\r?\n/)
    buf = lines.pop()
    for (const line of lines) if (line.trim()) console.log(`${tag} ${line}`)
  })
}

function start(name, tag, cmd, args, cwd) {
  const child = spawn(cmd, args, {
    cwd,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1', FORCE_COLOR: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
    detached: !IS_WIN, // POSIX: so the process group can be terminated together
  })
  prefixStream(child.stdout, tag)
  prefixStream(child.stderr, tag)
  child.on('exit', (code, signal) => {
    if (shuttingDown) return
    console.error(red(`\n✗ ${name} exited unexpectedly (code ${code ?? signal}). Shutting down the other server too.`))
    shutdown(1)
  })
  child.on('error', (err) => {
    if (shuttingDown) return
    console.error(red(`\n✗ ${name} could not be started: ${err.message}`))
    shutdown(1)
  })
  children.push(child)
  return child
}

function shutdown(code = 0) {
  if (shuttingDown) return
  shuttingDown = true
  console.log(dim('\nShutting down servers…'))
  for (const child of children) killTree(child)
  setTimeout(() => process.exit(code), 300)
}

process.on('SIGINT', () => shutdown(0))
process.on('SIGTERM', () => shutdown(0))
process.on('SIGHUP', () => shutdown(0))
process.on('exit', () => children.forEach(killTree))

console.log(blue('▶ Starting backend (FastAPI, port 8000)…'))
start('Backend', blue('[backend ]'), PY, ['-m', 'uvicorn', 'app.main:app', '--reload', '--port', String(BACKEND_PORT)], BACKEND)

const health = await waitForHttp(`http://127.0.0.1:${BACKEND_PORT}/api/health`, { timeoutMs: 45000 })
if (shuttingDown) process.exit(1)
if (!health) {
  console.error(red('✗ Backend was not ready within 45 seconds. Check the [backend] logs above.'))
  shutdown(1)
} else {
  const llm = health.llm ?? {}
  console.log(
    green('✓ Backend ready. ') +
      dim(llm.enabled ? `AI: ${llm.model} (fallback: ${(llm.fallback_models ?? []).join(', ') || '-'})` : `AI disabled${llm.issue ? ` — ${llm.issue}` : ''}`),
  )
  console.log(magenta('▶ Starting frontend (Vite, port 5173)…'))
  start('Frontend', magenta('[frontend]'), process.execPath, [VITE, '--port', String(FRONTEND_PORT), '--strictPort'], FRONTEND)
  const ok = await waitForHttp(`http://localhost:${FRONTEND_PORT}/api/health`, { timeoutMs: 30000 })
  if (ok && !shuttingDown) {
    console.log(green(`\n✓ Learning Radar ready →  http://localhost:${FRONTEND_PORT}`))
    console.log(dim('  API docs: http://localhost:8000/docs  ·  Press Ctrl+C to stop\n'))
  }
}

// Development environment helpers: port check, finding the process holding a port, killing a process tree.
// No external dependencies (Node.js built-in modules only).

import { execFileSync, spawnSync } from 'node:child_process'
import net from 'node:net'

export const IS_WIN = process.platform === 'win32'

/** Is a server listening on the port? (tries IPv4 and IPv6 localhost) */
export function isPortInUse(port, timeoutMs = 400) {
  const tryHost = (host) =>
    new Promise((resolve) => {
      const sock = net.connect({ port, host })
      const done = (busy) => {
        sock.destroy()
        resolve(busy)
      }
      sock.setTimeout(timeoutMs, () => done(false))
      sock.once('connect', () => done(true))
      sock.once('error', () => done(false))
    })
  return Promise.all([tryHost('127.0.0.1'), tryHost('::1')]).then(([a, b]) => a || b)
}

/**
 * PID listening on the port on Windows. Because netstat's state column is localized to the system language
 * ("LISTENING" is spelled differently on non-English Windows), the language-independent Get-NetTCPConnection is
 * tried first; otherwise netstat rows whose remote address is "0.0.0.0:0" / "[::]:0" (listening) are searched.
 */
function windowsListeningPid(port) {
  try {
    const out = execFileSync(
      'powershell',
      [
        '-NoProfile',
        '-Command',
        `(Get-NetTCPConnection -LocalPort ${port} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess`,
      ],
      { encoding: 'utf8' },
    ).trim()
    if (/^\d+$/.test(out) && out !== '0') return Number(out)
  } catch {
    /* fall back to netstat if PowerShell is unavailable */
  }
  const out = execFileSync('netstat', ['-ano', '-p', 'tcp'], { encoding: 'utf8' })
  for (const line of out.split(/\r?\n/)) {
    const cols = line.trim().split(/\s+/)
    if (cols.length < 5) continue
    const [, local, remote] = cols
    if (local.endsWith(`:${port}`) && /^(0\.0\.0\.0|\[::\]):0$/.test(remote)) {
      const pid = Number(cols[cols.length - 1])
      if (pid) return pid
    }
  }
  return null
}

/** PID and command line of the process listening on the port (null if not found). */
export function findPortOwner(port) {
  try {
    if (IS_WIN) {
      const pid = windowsListeningPid(port)
      if (!pid) return null
      let command = ''
      try {
        command = execFileSync(
          'powershell',
          ['-NoProfile', '-Command', `(Get-CimInstance Win32_Process -Filter "ProcessId=${pid}").CommandLine`],
          { encoding: 'utf8' },
        ).trim()
      } catch {
        /* could not get the command line */
      }
      return { pid, command }
    }
    const pid = execFileSync('lsof', ['-t', `-iTCP:${port}`, '-sTCP:LISTEN'], { encoding: 'utf8' }).trim().split('\n')[0]
    if (!pid) return null
    const command = execFileSync('ps', ['-o', 'command=', '-p', pid], { encoding: 'utf8' }).trim()
    return { pid: Number(pid), command }
  } catch {
    return null
  }
}

export function killCommandHint(pid) {
  return IS_WIN ? `Stop-Process -Id ${pid}   (PowerShell)  or  taskkill /PID ${pid} /T /F` : `kill ${pid}`
}

/** Kills a process together with all its child processes (so no orphaned node/python is left on Windows). */
export function killTree(child) {
  if (!child || child.exitCode !== null || child.killed) return
  if (IS_WIN) {
    spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
  } else {
    try {
      process.kill(-child.pid, 'SIGTERM')
    } catch {
      child.kill('SIGTERM')
    }
  }
}

/** Produces a descriptive message if the port is busy; null if free. */
export async function describeBusyPort(port, label) {
  if (!(await isPortInUse(port))) return null
  const owner = findPortOwner(port)
  const lines = [`✗ Port ${port}, needed by ${label}, is being used by another process.`]
  if (owner) {
    lines.push(`  PID ${owner.pid}: ${owner.command || '(could not get the command line)'}`)
    if (/vite|uvicorn|Ogrenme-Radari|learning-radar/i.test(owner.command)) {
      lines.push('  This is most likely a Learning Radar server that was started earlier and left running.')
      lines.push('  Close the other terminal with Ctrl+C or kill the process:')
    } else {
      lines.push('  Close this process or use another port. To kill it:')
    }
    lines.push(`    ${killCommandHint(owner.pid)}`)
  }
  return lines.join('\n')
}

export async function waitForHttp(url, { timeoutMs = 30000, intervalMs = 400 } = {}) {
  const until = Date.now() + timeoutMs
  while (Date.now() < until) {
    try {
      const res = await fetch(url)
      if (res.ok) return await res.json().catch(() => ({}))
    } catch {
      /* not ready yet */
    }
    await new Promise((r) => setTimeout(r, intervalMs))
  }
  return null
}

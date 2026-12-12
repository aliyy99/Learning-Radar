import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../services/api'
import { statusInfo } from '../utils/format'

export function Card({ title, subtitle, actions, children, className = '' }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <div>
            {title && <h2 className="text-base font-semibold text-slate-900">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  )
}

export function PageHeader({ title, subtitle, eyebrow, actions }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && <p className="text-xs font-semibold uppercase tracking-wide text-brand">{eyebrow}</p>}
        <h1 className="mt-1 text-2xl font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-slate-600">{subtitle}</p>}
      </div>
      {actions && <div className="no-print flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

const BTN = {
  primary: 'bg-brand text-white hover:bg-brand-dark disabled:bg-slate-300',
  secondary: 'bg-white text-slate-800 ring-1 ring-slate-300 hover:bg-slate-50 disabled:text-slate-400',
  ghost: 'text-brand hover:bg-blue-50 disabled:text-slate-400',
}

export function Button({ variant = 'primary', className = '', ...props }) {
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed ${BTN[variant]} ${className}`}
      {...props}
    />
  )
}

export function ButtonLink({ variant = 'primary', className = '', ...props }) {
  return (
    <Link
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${BTN[variant]} ${className}`}
      {...props}
    />
  )
}

export function StatTile({ label, value, hint }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-1 text-3xl font-semibold tabular-nums text-slate-900">{value}</p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  )
}

export function StatusBadge({ status, className = '' }) {
  const s = statusInfo(status)
  return (
    <span
      title={s.hint}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${s.badge} ${className}`}
    >
      <span aria-hidden>{s.icon}</span>
      {s.label}
    </span>
  )
}

export function CodeBadge({ code, name }) {
  if (!code) return null
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
      <span className="font-mono">{code}</span>
      {name && <span>· {name}</span>}
    </span>
  )
}

export function ConfidenceMeter({ value }) {
  if (value === null || value === undefined) return <span className="text-xs text-slate-500">Confidence: —</span>
  const p = Math.round(value * 100)
  return (
    <div className="flex items-center gap-2" title="The AI's own confidence estimate — not measured diagnostic accuracy.">
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200">
        <div className="h-full rounded-full bg-ev-likely" style={{ width: `${p}%` }} />
      </div>
      <span className="text-xs tabular-nums text-slate-600">Estimated confidence {p}%</span>
    </div>
  )
}

export function AnalysisModeBadge() {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full bg-violet-50 px-3 py-1 text-xs font-medium text-violet-800 ring-1 ring-violet-200"
      title="Each solution was read from the paper and judged by a local AI model (Gemma 3); the kinds of mistakes were found from this class's answers."
    >
      <span aria-hidden>✦</span>
      AI analysis
    </span>
  )
}

export function AnalysisProgress({ job }) {
  if (!job || (job.state !== 'queued' && job.state !== 'running')) return null
  const label =
    job.state === 'queued'
      ? 'Waiting for another analysis to finish…'
      : job.phase === 'reading'
        ? 'Reading the solutions on the papers'
        : job.phase === 'solving'
          ? 'Gemini is finding the correct answers'
          : job.phase === 'grouping'
            ? 'Grouping the mistakes and writing activities'
            : 'Checking the answers'
  const p = job.total ? Math.round((100 * job.done) / job.total) : 0
  return (
    <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900" role="status">
      <div className="flex items-center justify-between gap-3">
        <span className="flex items-center gap-2">
          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-blue-300 border-t-brand" />
          {label}
        </span>
        {job.total > 0 && job.phase !== 'grouping' && job.phase !== 'solving' && (
          <span className="tabular-nums text-xs">
            {job.done} / {job.total}
          </span>
        )}
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-blue-100">
        <div className="h-full rounded-full bg-brand transition-all" style={{ width: `${p}%` }} />
      </div>
    </div>
  )
}

export function Spinner({ label = 'Loading…' }) {
  return (
    <div className="flex items-center gap-3 py-10 text-sm text-slate-500" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-brand" />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800" role="alert">
      <span className="font-medium">Error: </span>
      {error.message ?? String(error)}
      {onRetry && (
        <button className="ml-3 underline" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function Notice({ children, tone = 'info' }) {
  const tones = {
    info: 'border-blue-200 bg-blue-50 text-blue-900',
    success: 'border-emerald-200 bg-emerald-50 text-emerald-900',
    warn: 'border-amber-200 bg-amber-50 text-amber-900',
  }
  return <div className={`rounded-lg border px-4 py-3 text-sm ${tones[tone]}`}>{children}</div>
}

export function EmptyState({ title, children, action }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center">
      <p className="font-medium text-slate-800">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function Disclaimers({ items }) {
  if (!items?.length) return null
  return (
    <ul className="space-y-1 rounded-lg bg-slate-100 px-4 py-3 text-xs text-slate-600">
      {items.map((d) => (
        <li key={d}>ⓘ {d}</li>
      ))}
    </ul>
  )
}

export function DocumentIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
      <path d="M14 3v5h5" />
      <path d="M12 12v6M9 15h6" />
    </svg>
  )
}

export function DeleteAssessmentButton({ assessment, onDeleted, onError, className = '' }) {
  const [busy, setBusy] = useState(false)

  async function remove() {
    const ok = window.confirm(
      `Delete assessment #${assessment.id} ${assessment.title}?\n\nIts questions, ${assessment.answer_count} answer(s), ` +
        'uploaded student papers and analysis results are deleted too. This cannot be undone.',
    )
    if (!ok) return
    setBusy(true)
    try {
      await api.deleteAssessment(assessment.id)
      onDeleted()
    } catch (err) {
      onError?.(err)
      setBusy(false)
    }
  }

  return (
    <button
      type="button"
      onClick={remove}
      disabled={busy}
      aria-label={`Delete assessment #${assessment.id}`}
      className={`text-sm font-medium text-red-700 hover:underline disabled:text-slate-400 ${className}`}
    >
      {busy ? 'Deleting…' : 'Delete'}
    </button>
  )
}

export function DocumentButton({ onFiles, busy = false, disabled = false, variant = 'primary', children = 'Add document', className = '' }) {
  const off = busy || disabled
  return (
    <label
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors focus-within:ring-2 focus-within:ring-brand/40 ${
        off ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'
      } ${BTN[variant]} ${className}`}
    >
      {busy ? <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden /> : <DocumentIcon />}
      {busy ? 'Reading document…' : children}
      <input
        type="file"
        multiple
        disabled={off}
        className="sr-only"
        onChange={(e) => {
          const files = e.target.files
          if (files?.length) onFiles(files)
          e.target.value = '' // the same file can be chosen again
        }}
      />
    </label>
  )
}

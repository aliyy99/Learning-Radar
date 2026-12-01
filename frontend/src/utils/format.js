// Diagnosis statuses — wording that describes evidence strength without labeling the student.
export const STATUS = {
  confirmed_pattern: {
    label: 'Recurring pattern',
    short: 'Recurring',
    hint: 'The same possible misconception was seen in more than one independent question.',
    rank: 4,
    cell: 'bg-ev-confirmed text-white',
    badge: 'bg-ev-confirmed text-white',
    icon: '◆',
  },
  likely_misconception: {
    label: 'Likely misconception',
    short: 'Likely',
    hint: 'The answer and/or reasoning provide meaningful evidence.',
    rank: 3,
    cell: 'bg-ev-likely text-white',
    badge: 'bg-ev-likely text-white',
    icon: '●',
  },
  needs_followup: {
    label: 'Follow-up needed',
    short: 'Follow-up',
    hint: 'Insufficient evidence; a follow-up question or short conversation is recommended.',
    rank: 2,
    cell: 'bg-ev-followup text-slate-900',
    badge: 'bg-ev-followup text-slate-900',
    icon: '◐',
  },
  unknown: {
    label: 'Undetermined',
    short: 'Unclear',
    hint: 'Cannot be interpreted from the available data.',
    rank: 1,
    cell: 'bg-slate-200 text-slate-700',
    badge: 'bg-slate-200 text-slate-700',
    icon: '?',
  },
  no_issue_detected: {
    label: 'No clear error',
    short: 'No issue',
    hint: 'No clear error was detected in this question.',
    rank: 0,
    cell: 'bg-slate-50 text-slate-500',
    badge: 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200',
    icon: '✓',
  },
}

export const EVIDENCE_COLORS = {
  confirmed: '#0e3d7e',
  likely: '#2370cd',
  followup: '#84b9f3',
}

export function statusInfo(status) {
  return STATUS[status] ?? STATUS.unknown
}

export function pct(value) {
  if (value === null || value === undefined) return '—'
  return `${Math.round(value * 100)}%`
}

export function formatDate(iso) {
  if (!iso) return '—'
  // The backend returns UTC timestamps; assume UTC if there is no time zone.
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`)
  return d.toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })
}

export const SOURCE_LABEL = {
  llm: 'AI',
  blank: 'Blank answer',
  failed: 'Not analyzed',
}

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

/**
 * Class names are written as "<grade>/<section>", e.g. 7/B. The "/" is added automatically while typing:
 * "7" -> "7/", "7b" -> "7/B". "1" waits for the next key, since it may become 10, 11 or 12.
 * Deleting is never undone, so the teacher can still erase the "/".
 */
export function autoSlashClassName(prev, next) {
  if (next.length <= prev.length) return next // the user is deleting
  next = next.replace(/^(\d{1,2})\/[\s/]+/, '$1/') // a "/" or space typed out of habit after the automatic one
  const withSection = next.match(/^(\d{1,2})\s*([A-Za-zÇĞİÖŞÜçğıöşü].*)$/)
  if (withSection) {
    const [, num, rest] = withSection
    return `${num}/${rest.length === 1 ? rest.toLocaleUpperCase('tr') : rest}`
  }
  if (/^\d{1,2}$/.test(next)) {
    const n = Number(next)
    if ((n >= 2 && n <= 9) || (n >= 10 && n <= 12)) return `${next}/`
  }
  const afterSlash = next.match(/^(\d{1,2}\/)([a-zçğıöşü])$/)
  if (afterSlash) return afterSlash[1] + afterSlash[2].toLocaleUpperCase('tr')
  return next
}

/** The grade at the start of a class name ("7/B" -> 7), or null. */
export function gradeFromClassName(name) {
  const m = name.match(/^(\d{1,2})\//)
  const n = m ? Number(m[1]) : NaN
  return n >= 1 && n <= 12 ? n : null
}

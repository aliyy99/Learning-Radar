import { useEffect } from 'react'

export function solutionOf(sheet, questionId) {
  return sheet?.solutions.find((s) => s.question_id === questionId) ?? null
}

export function isWholePage(solution) {
  return solution?.crops.some((c) => c.method === 'page') ?? false
}

export default function SolutionPreview({ student, sheet, questions, view, onView, onClose }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [onClose])

  const solution = solutionOf(sheet, view)
  const question = questions.find((q) => q.id === view)
  const images = (solution?.crops ?? []).map((c, i) => ({ key: `c${c.id}`, src: c.url, alt: `${question?.label} part ${i + 1}` }))
  const who = student ? `${student.student_code} ${student.name}` : sheet.name_on_paper || 'Unrecognized student'

  const tab = (active, disabled) =>
    `rounded-md px-2.5 py-1 text-xs font-semibold transition-colors ${
      active ? 'bg-brand text-white' : disabled ? 'cursor-not-allowed text-slate-300' : 'text-slate-700 hover:bg-slate-100'
    }`

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`${who} — ${question?.label}`}
        className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl"
      >
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3">
          <div>
            <p className="text-xs text-slate-500">{who}</p>
            <h2 className="text-base font-semibold text-slate-900">{question?.label} solution</h2>
          </div>
          <div className="flex flex-wrap items-center gap-1">
            {questions.map((q) => {
              const has = !!solutionOf(sheet, q.id)
              return (
                <button key={q.id} type="button" disabled={!has} className={tab(view === q.id, !has)} onClick={() => onView(q.id)}>
                  {q.label}
                </button>
              )
            })}
            <button
              type="button"
              aria-label="Close"
              onClick={onClose}
              className="ml-2 rounded-md px-2 py-1 text-lg leading-none text-slate-500 hover:bg-slate-100"
            >
              ×
            </button>
          </div>
        </header>
        <div className="overflow-y-auto bg-slate-100 p-4">
          {isWholePage(solution) && (
            <p className="mb-3 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900">
              No separate area was found for this question on the paper; the whole page is shown.
            </p>
          )}
          {images.length ? (
            <div className="space-y-3">
              {images.map((img) => (
                <img key={img.key} src={img.src} alt={img.alt} loading="lazy" className="mx-auto block max-w-full rounded bg-white shadow" />
              ))}
            </div>
          ) : (
            <p className="py-10 text-center text-sm text-slate-500">No solution was found for this question.</p>
          )}
        </div>
      </div>
    </div>
  )
}

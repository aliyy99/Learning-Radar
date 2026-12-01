import { Link, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, ButtonLink, CodeBadge, Disclaimers, EmptyState, ErrorBox, PageHeader, Spinner } from '../components/ui'
import { statusInfo } from '../utils/format'

function studentsFor(code, groups) {
  const seen = new Map()
  groups.forEach((g) =>
    g.students.forEach((s) => {
      if (s.codes.includes(code) && !seen.has(s.id)) seen.set(s.id, s)
    }),
  )
  return [...seen.values()].sort((a, b) => statusInfo(b.status).rank - statusInfo(a.status).rank || a.student_code.localeCompare(b.student_code))
}

function RecommendationCard({ rec, groups, assessmentId }) {
  const students = studentsFor(rec.misconception_code, groups)
  return (
    <article className="break-inside-avoid rounded-xl border border-slate-200 bg-white shadow-sm">
      <header className="border-b border-slate-100 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <CodeBadge code={rec.misconception_code} name={rec.misconception_name} />
          <span className="text-xs text-slate-500">
            {rec.student_count} students · {rec.strong_evidence_count} strong evidence · {rec.followup_count} follow-up
          </span>
        </div>
        <h2 className="mt-2 text-lg font-semibold text-slate-900">{rec.title}</h2>
        {rec.description && <p className="mt-1 text-sm text-slate-600">{rec.description}</p>}
        <p className="mt-1 text-sm text-slate-700">{rec.message}</p>
      </header>
      <div className="grid gap-5 p-5 md:grid-cols-3">
        <div className="space-y-3 text-sm md:col-span-2">
          {rec.method && (
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Recommended teaching method</p>
              <p className="mt-1 text-slate-800">{rec.method}</p>
            </div>
          )}
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Activity steps</p>
            <ol className="mt-1 list-decimal space-y-1 pl-5 text-slate-800">
              {rec.steps.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
          </div>
          {rec.followup_questions.length > 0 && (
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Suggested questions for a follow-up assessment</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-slate-800">
                {rec.followup_questions.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <div className="space-y-4 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Duration</p>
              <p className="text-lg font-semibold tabular-nums">{rec.duration_minutes ? `${rec.duration_minutes} min` : '—'}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Students</p>
              <p className="text-lg font-semibold tabular-nums">{rec.student_count}</p>
            </div>
          </div>
          {rec.materials.length > 0 && (
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Required materials</p>
              <ul className="mt-1 space-y-0.5 text-slate-800">
                {rec.materials.map((m) => (
                  <li key={m}>• {m}</li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Recommended students</p>
            <div className="mt-1 flex flex-wrap gap-1.5">
              {students.map((s) => {
                const st = statusInfo(s.status)
                return (
                  <Link
                    key={s.id}
                    to={`/assessments/${assessmentId}/students/${s.id}`}
                    title={`${s.name} — ${st.label}`}
                    className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ${st.badge}`}
                  >
                    <span aria-hidden>{st.icon}</span>
                    {s.student_code}
                  </Link>
                )
              })}
            </div>
          </div>
        </div>
      </div>
    </article>
  )
}

export default function RecommendationsPage() {
  const { assessmentId } = useParams()
  const dash = useApi(() => api.getDashboard(assessmentId), [assessmentId])
  if (dash.loading) return <Spinner />
  if (dash.error) return <ErrorBox error={dash.error} onRetry={dash.reload} />
  const d = dash.data

  return (
    <>
      <PageHeader
        eyebrow={`${d.assessment.class_name} · ${d.assessment.topic}`}
        title="Teaching recommendations"
        subtitle="Activities written by AI for each error category found in this class. Review them and adapt them to your class context."
        actions={
          <>
            <ButtonLink variant="secondary" to={`/assessments/${assessmentId}/diagnosis`}>
              ← Learning map
            </ButtonLink>
            <Button variant="secondary" onClick={() => window.print()}>
              Print
            </Button>
          </>
        }
      />
      {!d.has_results ? (
        <EmptyState title="Run the analysis first to generate recommendations" action={<ButtonLink to={`/assessments/${assessmentId}/diagnosis`}>Go to learning map</ButtonLink>} />
      ) : d.recommendations.length === 0 ? (
        <EmptyState title="No clear learning need detected">No pattern requiring an intervention recommendation was found in this assessment.</EmptyState>
      ) : (
        <div className="space-y-5">
          {d.recommendations.map((r) => (
            <RecommendationCard key={r.misconception_code} rec={r} groups={d.groups} assessmentId={assessmentId} />
          ))}
          <Disclaimers items={d.disclaimers} />
        </div>
      )}
    </>
  )
}

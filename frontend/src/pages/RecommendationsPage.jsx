import { Link, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, ButtonLink, CodeBadge, Disclaimers, EmptyState, ErrorBox, PageHeader, Spinner } from '../components/ui'
import { statusInfo } from '../utils/format'

const KIND = {
  misconception: { label: 'Misconception', cls: 'bg-blue-50 text-blue-800 ring-blue-200' },
  slip: { label: 'Careless error', cls: 'bg-amber-50 text-amber-800 ring-amber-200' },
}

function RecommendationCard({ rec, assessmentId }) {
  const kind = KIND[rec.kind] ?? KIND.misconception
  return (
    <article className="break-inside-avoid rounded-xl border border-slate-200 bg-white shadow-sm">
      <header className="border-b border-slate-100 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <CodeBadge code={rec.misconception_code} name={rec.misconception_name} />
          <span className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${kind.cls}`}>{kind.label}</span>
          <span className="text-xs text-slate-500">
            {rec.student_count === 1 ? '1 student' : `${rec.student_count} students`}
            {rec.recurring_count > 0 && ` · ${rec.recurring_count} recurring`}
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
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Follow-up questions to check the error is gone</p>
              <ul className="mt-1 space-y-2 pl-5 text-slate-800">
                {rec.followup_questions.map((q) => (
                  <li key={q.question} className="list-disc">
                    {q.question}
                    {(q.answer || q.error_answer) && (
                      <p className="mt-0.5 text-xs text-slate-600">
                        {q.answer && (
                          <>
                            Answer: <span className="font-mono text-slate-900">{q.answer}</span>
                          </>
                        )}
                        {q.answer && q.error_answer && ' · '}
                        {q.error_answer && (
                          <>
                            If the error remains: <span className="font-mono text-red-700">{q.error_answer}</span>
                          </>
                        )}
                      </p>
                    )}
                  </li>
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
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Students and what they wrote</p>
            <ul className="mt-1 space-y-2">
              {rec.students.map((s) => {
                const st = statusInfo(s.status)
                return (
                  <li key={s.id}>
                    <Link
                      to={`/assessments/${assessmentId}/students/${s.id}`}
                      title={st.label}
                      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ${st.badge}`}
                    >
                      <span aria-hidden>{st.icon}</span>
                      {s.student_code} · {s.name}
                    </Link>
                    <span className="ml-1.5 text-xs text-slate-500">{s.questions.join(', ')}</span>
                    <p className="mt-0.5 text-xs text-slate-700">
                      {s.questions[0]} answer: <span className="font-mono text-red-700">{s.example_answer || '—'}</span>
                    </p>
                    <p className="font-mono text-xs text-slate-600">{s.example}</p>
                  </li>
                )
              })}
            </ul>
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
            <RecommendationCard key={r.misconception_code} rec={r} assessmentId={assessmentId} />
          ))}
          <Disclaimers items={d.disclaimers} />
        </div>
      )}
    </>
  )
}

import { Link, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import {
  ButtonLink,
  Card,
  CodeBadge,
  ConfidenceMeter,
  ErrorBox,
  Notice,
  PageHeader,
  Spinner,
  StatusBadge,
} from '../components/ui'
import { SOURCE_LABEL, statusInfo } from '../utils/format'

function QuestionDiagnosis({ d }) {
  const st = statusInfo(d.status)
  const issue = d.status !== 'no_issue_detected'
  return (
    <article className={`rounded-xl border bg-white shadow-sm ${issue ? 'border-slate-300' : 'border-slate-200'}`}>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-brand">{d.question_label}</span>
          <StatusBadge status={d.status} />
          {d.misconception_code && <CodeBadge code={d.misconception_code} name={d.misconception_name} />}
        </div>
        <span className="text-xs text-slate-500">{SOURCE_LABEL[d.source] ?? d.source} diagnosis</span>
      </header>
      <div className="grid gap-5 p-5 lg:grid-cols-2">
        <div className="space-y-3 text-sm">
          <p className="text-slate-800">{d.question_text}</p>
          <div className="grid grid-cols-2 gap-3">
            <div className={`rounded-lg p-3 ${d.source === 'failed' ? 'bg-slate-50' : d.is_correct ? 'bg-emerald-50' : 'bg-red-50'}`}>
              <p className="text-xs text-slate-600">Student's answer</p>
              <p className="mt-0.5 font-mono text-lg font-semibold text-slate-900">
                {d.student_answer || <span className="text-sm font-normal italic text-slate-400">blank</span>}
                <span className="ml-2 text-sm">{d.source === 'failed' ? '— not analyzed' : d.is_correct ? '✓ correct' : '✗ wrong'}</span>
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-600">Correct answer</p>
              <p className="mt-0.5 font-mono text-lg font-semibold text-slate-900">{d.correct_answer}</p>
            </div>
          </div>
          <div>
            <p className="text-xs font-medium text-slate-600">Student's reasoning / working steps</p>
            <p className="mt-1 rounded-lg border-l-4 border-slate-300 bg-slate-50 px-3 py-2 italic text-slate-800">
              {d.reasoning ? `“${d.reasoning}”` : 'No reasoning written.'}
            </p>
          </div>
        </div>
        <div className="space-y-3 text-sm">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Evidence</p>
            <p className="mt-1 text-slate-800">{d.evidence}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Possible explanation</p>
            <p className="mt-1 text-slate-800">{d.explanation}</p>
          </div>
          {issue && (
            <div className="rounded-lg bg-blue-50 p-3">
              <p className="text-xs font-medium uppercase tracking-wide text-blue-800">Recommended intervention</p>
              <p className="mt-1 text-blue-950">{d.recommendation}</p>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <ConfidenceMeter value={d.confidence} />
            {issue && <span className="text-xs text-slate-500">{st.hint}</span>}
          </div>
        </div>
      </div>
    </article>
  )
}

export default function StudentDetailPage() {
  const { assessmentId, studentId } = useParams()
  const diags = useApi(() => api.getDiagnoses(assessmentId, studentId), [assessmentId, studentId])
  const dash = useApi(() => api.getDashboard(assessmentId), [assessmentId])

  if (diags.loading) return <Spinner />
  if (diags.error) return <ErrorBox error={diags.error} onRetry={diags.reload} />
  if (!diags.data.length)
    return (
      <Notice tone="warn">
        No diagnosis found for this student. <Link className="underline" to={`/assessments/${assessmentId}/diagnosis`}>Back to learning map</Link>
      </Notice>
    )

  const first = diags.data[0]
  const row = dash.data?.students.find((s) => String(s.id) === studentId)
  const ordered = dash.data
    ? [...dash.data.students].sort((a, b) => a.student_code.localeCompare(b.student_code))
    : []
  const idx = ordered.findIndex((s) => String(s.id) === studentId)
  const prev = idx > 0 ? ordered[idx - 1] : null
  const next = idx >= 0 && idx < ordered.length - 1 ? ordered[idx + 1] : null
  const issues = diags.data.filter((d) => d.status !== 'no_issue_detected')

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={`/assessments/${assessmentId}/diagnosis`} className="hover:underline">
            ← Learning map
          </Link>
        }
        title={`${first.student_name} (${first.student_code})`}
        subtitle={row ? `${row.correct_count} / ${row.question_count} correct answers · review suggested for ${issues.length} question(s)` : undefined}
        actions={
          <>
            {prev && (
              <ButtonLink variant="secondary" to={`/assessments/${assessmentId}/students/${prev.id}`}>
                ← {prev.student_code}
              </ButtonLink>
            )}
            {next && (
              <ButtonLink variant="secondary" to={`/assessments/${assessmentId}/students/${next.id}`}>
                {next.student_code} →
              </ButtonLink>
            )}
          </>
        }
      />

      <div className="mb-6 grid gap-4 lg:grid-cols-3">
        <Card title="Summary of findings" className="lg:col-span-2">
          {row?.findings.length ? (
            <ul className="space-y-2">
              {row.findings.map((f) => (
                <li key={f.code} className="flex flex-wrap items-center gap-2 text-sm">
                  <StatusBadge status={f.status} />
                  <CodeBadge code={f.code} name={f.name} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-slate-600">No clear error pattern was detected in this assessment.</p>
          )}
        </Card>
        <Notice>
          <b>The final decision belongs to the teacher.</b> These diagnoses are possible hypotheses based on the student's answers in this assessment; they
          contain no judgment about the student's ability or long-term achievement.
        </Notice>
      </div>

      <div className="space-y-4">
        {diags.data.map((d) => (
          <QuestionDiagnosis key={d.id} d={d} />
        ))}
      </div>
    </>
  )
}

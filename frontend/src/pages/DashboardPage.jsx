import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import {
  AnalysisModeBadge,
  Button,
  ButtonLink,
  Card,
  DeleteAssessmentButton,
  EmptyState,
  ErrorBox,
  PageHeader,
  Spinner,
  StatTile,
} from '../components/ui'
import { autoSlashClassName, formatDate, gradeFromClassName, pct } from '../utils/format'

function assessmentState(a) {
  if (a.diagnosis_count > 0) return { label: 'Analyzed', cls: 'bg-blue-50 text-blue-800 ring-blue-200', to: `/assessments/${a.id}/diagnosis` }
  if (a.answer_count > 0) return { label: 'Answers entered', cls: 'bg-amber-50 text-amber-800 ring-amber-200', to: `/assessments/${a.id}/answers` }
  return { label: 'Awaiting answers', cls: 'bg-slate-100 text-slate-700 ring-slate-300', to: `/assessments/${a.id}/answers` }
}

function LatestAnalysis({ assessment }) {
  const { data, loading, error } = useApi(() => api.getDashboard(assessment.id), [assessment.id])
  if (loading) return <Spinner />
  if (error) return <ErrorBox error={error} />
  const s = data.summary
  const top = [...data.distribution].filter((d) => d.total > 0).sort((a, b) => b.total - a.total).slice(0, 3)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-slate-600">
          <span className="font-medium text-slate-900">{assessment.class_name}</span> · {assessment.title} ·{' '}
          {formatDate(s.analyzed_at)}
        </p>
        <AnalysisModeBadge />
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatTile label="Students analyzed" value={s.analyzed_students} />
        <StatTile label="No clear error" value={s.no_issue_students} />
        <StatTile label="Students needing follow-up" value={s.students_needing_followup} />
        <StatTile label="Overall correct rate" value={pct(s.overall_success_rate)} />
      </div>
      {top.length > 0 && (
        <ul className="divide-y divide-slate-100 text-sm">
          {top.map((d) => (
            <li key={d.code} className="flex justify-between py-2">
              <span>
                <span className="font-mono text-xs text-slate-500">{d.code}</span> {d.name}
              </span>
              <span className="tabular-nums text-slate-700">{d.total} students</span>
            </li>
          ))}
        </ul>
      )}
      <ButtonLink to={`/assessments/${assessment.id}/diagnosis`} variant="secondary">
        Open learning map →
      </ButtonLink>
    </div>
  )
}

function CreateClassForm({ onCreated }) {
  const [name, setName] = useState('')
  const [grade, setGrade] = useState(7)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.createClass({ name, grade: Number(grade) })
      setName('')
      onCreated()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={submit} className="mt-4 space-y-2 border-t border-slate-100 pt-4">
      <p className="text-sm font-medium text-slate-700">Add a new class</p>
      <div className="flex gap-2">
        <input
          required
          value={name}
          onChange={(e) => {
            const next = autoSlashClassName(name, e.target.value)
            setName(next)
            const g = gradeFromClassName(next)
            if (g) setGrade(g)
          }}
          placeholder="e.g. 7/B"
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />
        <select value={grade} onChange={(e) => setGrade(e.target.value)} className="rounded-lg border border-slate-300 px-2 text-sm">
          {Array.from({ length: 12 }, (_, i) => i + 1).map((g) => (
            <option key={g} value={g}>
              Grade {g}
            </option>
          ))}
        </select>
        <Button type="submit" variant="secondary" disabled={busy || !name.trim()}>
          Add
        </Button>
      </div>
      <ErrorBox error={error} />
    </form>
  )
}

export default function DashboardPage() {
  const classes = useApi(() => api.listClasses(), [])
  const assessments = useApi(() => api.listAssessments(), [])
  const health = useApi(() => api.health(), [])
  const [deleteError, setDeleteError] = useState(null)
  const latestAnalyzed = assessments.data?.find((a) => a.diagnosis_count > 0)
  const notReady = Object.values(health.data?.engines ?? {}).filter((e) => !e.ready)

  return (
    <>
      <PageHeader
        eyebrow="Welcome"
        title="Overview of your class's learning status"
        subtitle="Learning Radar shows the possible misconceptions behind student answers along with their evidence, and offers actionable teaching recommendations. The final decision always belongs to the teacher."
        actions={<ButtonLink to="/assessments/new">+ New assessment</ButtonLink>}
      />
      <div className="mb-4 space-y-2">
        <ErrorBox error={health.error} />
        {notReady.length > 0 && (
          <p className="text-xs text-amber-700">
            ⚠ Being rebuilt, not available yet: {notReady.map((e) => e.label.toLowerCase()).join(' · ')}. Classes, students and saved
            results work as usual.
          </p>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="My classes" className="lg:col-span-1">
          {classes.loading && <Spinner />}
          <ErrorBox error={classes.error} onRetry={classes.reload} />
          {classes.data && (
            <ul className="divide-y divide-slate-100">
              {classes.data.map((c) => (
                <li key={c.id}>
                  <Link to={`/classes/${c.id}`} className="flex items-center justify-between py-3 hover:text-brand">
                    <span>
                      <span className="font-medium">{c.name}</span>
                      <span className="ml-2 text-sm text-slate-500">Grade {c.grade}</span>
                    </span>
                    <span className="text-sm tabular-nums text-slate-600">{c.student_count} students</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <CreateClassForm onCreated={classes.reload} />
        </Card>

        <Card title="Latest analysis" subtitle="Summary of the most recently analyzed assessment" className="lg:col-span-2">
          {assessments.loading && <Spinner />}
          {!assessments.loading && !latestAnalyzed && (
            <EmptyState title="No analysis yet">
              After creating an assessment and entering student answers, click “Start Analysis” to see the results here.
            </EmptyState>
          )}
          {latestAnalyzed && <LatestAnalysis assessment={latestAnalyzed} />}
        </Card>

        <Card title="Previous assessments" className="lg:col-span-3">
          <ErrorBox error={assessments.error} onRetry={assessments.reload} />
          <ErrorBox error={deleteError} />
          {assessments.data?.length === 0 && (
            <EmptyState title="No assessments created yet" action={<ButtonLink to="/assessments/new">Create assessment</ButtonLink>} />
          )}
          {assessments.data?.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-4">Assessment</th>
                    <th className="py-2 pr-4">Class</th>
                    <th className="py-2 pr-4">Created</th>
                    <th className="py-2 pr-4 text-right">Answers</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {assessments.data.map((a) => {
                    const st = assessmentState(a)
                    return (
                      <tr key={a.id}>
                        <td className="py-3 pr-4">
                          <p className="font-medium">#{a.id} {a.title}</p>
                          <p className="text-xs text-slate-500">{a.topic} · {a.questions.length} questions</p>
                        </td>
                        <td className="py-3 pr-4">{a.class_name}</td>
                        <td className="py-3 pr-4 text-slate-600">{formatDate(a.created_at)}</td>
                        <td className="py-3 pr-4 text-right tabular-nums">{a.answer_count}</td>
                        <td className="py-3 pr-4">
                          <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${st.cls}`}>{st.label}</span>
                        </td>
                        <td className="whitespace-nowrap py-3 text-right">
                          <Link to={st.to} className="text-sm font-medium text-brand hover:underline">
                            Open →
                          </Link>
                          <DeleteAssessmentButton
                            assessment={a}
                            className="ml-4"
                            onError={setDeleteError}
                            onDeleted={() => {
                              setDeleteError(null)
                              assessments.reload()
                            }}
                          />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  )
}

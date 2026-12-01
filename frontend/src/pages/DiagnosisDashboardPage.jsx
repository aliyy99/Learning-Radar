import { useMemo, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import {
  AnalysisModeBadge,
  Button,
  ButtonLink,
  Card,
  Disclaimers,
  EmptyState,
  ErrorBox,
  PageHeader,
  Spinner,
  StatTile,
} from '../components/ui'
import { MisconceptionChart, QuestionMapChart } from '../components/charts'
import { STATUS, formatDate, pct, statusInfo } from '../utils/format'

function GroupCard({ group, assessmentId }) {
  const isNoIssue = group.key === 'no_issue'
  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-medium text-slate-900">{group.title}</p>
          {group.codes.length > 0 && <p className="font-mono text-xs text-slate-500">{group.codes.join(', ')}</p>}
        </div>
        <span className="text-2xl font-semibold tabular-nums text-slate-900">{group.count}</span>
      </div>
      {group.students.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {group.students.map((s) => {
            const st = statusInfo(s.status)
            return (
              <Link
                key={s.id}
                to={`/assessments/${assessmentId}/students/${s.id}`}
                title={`${s.name} — ${st.label}`}
                className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ${
                  isNoIssue ? 'bg-slate-100 text-slate-700' : st.badge
                } hover:opacity-80`}
              >
                {!isNoIssue && <span aria-hidden>{st.icon}</span>}
                {s.student_code}
              </Link>
            )
          })}
        </div>
      ) : (
        <p className="mt-3 text-xs text-slate-400">No students in this group.</p>
      )}
    </div>
  )
}

function StatusLegend() {
  return (
    <div className="flex flex-wrap gap-2 text-xs">
      {['confirmed_pattern', 'likely_misconception', 'needs_followup', 'unknown', 'no_issue_detected'].map((k) => (
        <span key={k} className="flex items-center gap-1.5" title={STATUS[k].hint}>
          <span className={`inline-flex h-5 w-7 items-center justify-center rounded text-[10px] ${STATUS[k].cell}`}>{STATUS[k].icon}</span>
          {STATUS[k].label}
        </span>
      ))}
    </div>
  )
}

function StudentMatrix({ data, assessmentId }) {
  const navigate = useNavigate()
  const [filter, setFilter] = useState('all')
  const groupMembers = useMemo(
    () => Object.fromEntries(data.groups.map((g) => [g.key, new Set(g.students.map((s) => s.id))])),
    [data.groups],
  )
  const rows = data.students
    .filter((s) => filter === 'all' || groupMembers[filter]?.has(s.id))
    .sort((a, b) => statusInfo(b.overall_status).rank - statusInfo(a.overall_status).rank || a.student_code.localeCompare(b.student_code))

  return (
    <Card
      title="Diagnoses by student"
      subtitle="Each cell shows the diagnosis for one question. Click a row to review the evidence and recommendations."
      actions={
        <select value={filter} onChange={(e) => setFilter(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
          <option value="all">All students ({data.students.length})</option>
          {data.groups.map((g) => (
            <option key={g.key} value={g.key}>
              {g.title} ({g.count})
            </option>
          ))}
        </select>
      }
    >
      <div className="mb-3">
        <StatusLegend />
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-2 pr-3">Student</th>
              {data.question_stats.map((q) => (
                <th key={q.question_id} className="px-1 py-2 text-center" title={q.question_text}>
                  {q.label}
                </th>
              ))}
              <th className="py-2 pl-3 text-right">Correct</th>
              <th className="py-2 pl-3">Possible learning needs</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr
                key={s.id}
                onClick={() => navigate(`/assessments/${assessmentId}/students/${s.id}`)}
                className="cursor-pointer border-t border-slate-100 hover:bg-blue-50/50"
              >
                <td className="py-1.5 pr-3">
                  <span className="font-mono text-xs text-slate-500">{s.student_code}</span> {s.name}
                </td>
                {s.cells.map((c) => {
                  const st = statusInfo(c.status)
                  return (
                    <td key={c.question_id} className="px-1 py-1.5">
                      <div
                        title={`${st.label}${c.misconception_code ? ` · ${c.misconception_code}` : ''}${c.is_correct ? ' · correct answer' : ''}`}
                        className={`flex h-8 items-center justify-center gap-1 rounded-md text-xs font-medium ${st.cell}`}
                      >
                        {c.status === 'no_issue_detected' ? '✓' : <span className="font-mono">{c.misconception_code ?? '?'}</span>}
                        {c.is_correct && c.status !== 'no_issue_detected' && <span title="Correct answer, but the reasoning should be questioned">✓</span>}
                      </div>
                    </td>
                  )
                })}
                <td className="py-1.5 pl-3 text-right tabular-nums text-slate-700">
                  {s.correct_count}/{s.question_count}
                </td>
                <td className="py-1.5 pl-3">
                  <div className="flex flex-wrap gap-1">
                    {s.findings.length === 0 && <span className="text-xs text-slate-400">—</span>}
                    {s.findings
                      .filter((f) => f.code !== 'M06')
                      .slice(0, 2)
                      .map((f) => (
                        <span key={f.code} className="whitespace-nowrap text-xs text-slate-700">
                          <span className="font-mono text-slate-500">{f.code}</span> {f.name}
                        </span>
                      ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-slate-500">
        A ✓ in a cell marks a correct answer. If a colored cell has a ✓, the answer is correct but the reasoning may point to a flawed strategy.
      </p>
    </Card>
  )
}

export default function DiagnosisDashboardPage() {
  const { assessmentId } = useParams()
  const dash = useApi(() => api.getDashboard(assessmentId), [assessmentId])
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState(null)
  const location = useLocation()
  const [runInfo, setRunInfo] = useState(location.state?.runInfo ?? null)

  async function run() {
    setRunning(true)
    setRunError(null)
    try {
      setRunInfo(await api.runDiagnosis(assessmentId))
      await dash.reload()
    } catch (err) {
      setRunError(err)
    } finally {
      setRunning(false)
    }
  }

  if (dash.loading && !dash.data) return <Spinner label="Preparing learning map…" />
  if (dash.error) return <ErrorBox error={dash.error} onRetry={dash.reload} />
  const d = dash.data
  const s = d.summary

  return (
    <>
      <PageHeader
        eyebrow={`${d.assessment.class_name} · ${d.assessment.subject} · ${d.assessment.topic}`}
        title="Learning Map"
        subtitle={`Learning objective: ${d.assessment.learning_objective}`}
        actions={
          <>
            <ButtonLink to={`/assessments/${assessmentId}/answers`} variant="secondary">
              Edit answers
            </ButtonLink>
            <Button variant="secondary" onClick={run} disabled={running}>
              {running ? 'Analyzing… (~30-60 s if AI is enabled)' : d.has_results ? '↻ Re-run analysis' : 'Start Analysis'}
            </Button>
            {d.has_results && <ButtonLink to={`/assessments/${assessmentId}/recommendations`}>Teaching recommendations →</ButtonLink>}
          </>
        }
      />
      <div className="mb-4 space-y-2">
        <ErrorBox error={runError} />
        {runInfo && (
          <div className="text-xs text-slate-500">
            <p>
              Last run: {runInfo.analyzed_students} students, {runInfo.diagnoses_created} diagnoses ·{' '}
              {runInfo.llm_enabled === false
                ? 'LLM disabled, rule-based engine used'
                : runInfo.analysis_mode === 'hybrid'
                  ? `AI (${Object.keys(runInfo.llm_models_used ?? {}).join(', ') || runInfo.llm_provider}) interpreted ${runInfo.llm_used_for} diagnoses · ${runInfo.llm_calls} calls, ${runInfo.llm_failures} failed, ${runInfo.llm_cache_hits} from cache (rule result used for failures)`
                  : runInfo.llm_calls > 0
                    ? `AI enabled but no response received (${runInfo.llm_calls} calls, ${runInfo.llm_failures} failed); all diagnoses are rule-based`
                    : 'AI enabled; there were no uncertain answers needing AI interpretation in this analysis'}
            </p>
            {runInfo.llm_notes?.map((n) => (
              <p key={n} className="text-amber-700">⚠ {n}</p>
            ))}
          </div>
        )}
      </div>

      {!d.has_results ? (
        <EmptyState
          title="This assessment has not been analyzed yet"
          action={
            s.students_with_answers > 0 ? (
              <Button onClick={run} disabled={running}>
                Start Analysis
              </Button>
            ) : (
              <ButtonLink to={`/assessments/${assessmentId}/answers`}>Enter answers first</ButtonLink>
            )
          }
        >
          {s.students_with_answers > 0
            ? `Answers are saved for ${s.students_with_answers} students. Run the diagnosis engine to see possible misconceptions.`
            : 'Student answers are required for the analysis.'}
        </EmptyState>
      ) : (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <AnalysisModeBadge mode={s.analysis_mode} />
            <p className="text-xs text-slate-500">Analyzed at: {formatDate(s.analyzed_at)}</p>
          </div>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <StatTile label="Students analyzed" value={s.analyzed_students} hint={`Class size ${s.class_size}`} />
            <StatTile label="No clear error detected" value={s.no_issue_students} hint="In this assessment" />
            <StatTile label="Possible learning need" value={s.students_with_findings} hint="At least one finding" />
            <StatTile label="Follow-up recommended" value={s.students_needing_followup} hint="Evidence not yet sufficient" />
            <StatTile label="Overall correct rate" value={pct(s.overall_success_rate)} hint="All answers" />
          </div>

          <div className="grid gap-6 xl:grid-cols-5">
            <Card
              title="Misconception distribution"
              subtitle="Number of students, by evidence strength (each student is counted once per category)"
              className="xl:col-span-3"
            >
              <MisconceptionChart distribution={d.distribution} />
            </Card>
            <Card title="Learning objective map" subtitle="Correct-answer rate per question / concept" className="xl:col-span-2">
              <QuestionMapChart stats={d.question_stats} />
              <ul className="mt-3 space-y-1 text-xs text-slate-600">
                {d.question_stats.map((q) => (
                  <li key={q.question_id}>
                    <b>{q.label}</b> {q.concept}
                    {q.flagged_correct > 0 && (
                      <span className="ml-1 text-slate-500">· flawed reasoning in {q.flagged_correct} correct answer(s)</span>
                    )}
                  </li>
                ))}
              </ul>
            </Card>
          </div>

          <Card
            title="Learning need groups"
            subtitle="Groups only show the learning need in this assessment; a student can appear in more than one group."
          >
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {d.groups.map((g) => (
                <GroupCard key={g.key} group={g} assessmentId={assessmentId} />
              ))}
            </div>
          </Card>

          <StudentMatrix data={d} assessmentId={assessmentId} />

          <Disclaimers items={d.disclaimers} />
        </div>
      )}
    </>
  )
}


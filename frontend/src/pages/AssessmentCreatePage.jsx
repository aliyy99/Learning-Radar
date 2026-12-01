import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, CodeBadge, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'

export default function AssessmentCreatePage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const classes = useApi(() => api.listClasses(), [])
  const bank = useApi(() => api.questionBank(), [])
  const mis = useApi(() => api.misconceptions(), [])

  const [classId, setClassId] = useState(params.get('classId') ?? '')
  const [objective, setObjective] = useState('')
  const [title, setTitle] = useState('')
  const [selected, setSelected] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!classId && classes.data?.length) setClassId(String(classes.data[0].id))
  }, [classes.data, classId])
  useEffect(() => {
    if (bank.data) {
      setObjective((o) => o || bank.data.learning_objectives[0])
      setSelected((s) => (s.length ? s : bank.data.questions.map((q) => q.bank_key)))
    }
  }, [bank.data])

  const misName = Object.fromEntries((mis.data ?? []).map((m) => [m.code, m.name]))

  function toggle(key) {
    setSelected((s) => (s.includes(key) ? s.filter((k) => k !== key) : [...s, key]))
  }

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const ordered = bank.data.questions.map((q) => q.bank_key).filter((k) => selected.includes(k))
      const a = await api.createAssessment({
        class_id: Number(classId),
        title: title.trim() || undefined,
        subject: bank.data.subject,
        topic: bank.data.topic,
        learning_objective: objective,
        question_keys: ordered,
      })
      navigate(`/assessments/${a.id}/answers`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (classes.loading || bank.loading) return <Spinner />

  return (
    <>
      <PageHeader
        eyebrow="Step 1 / 3"
        title="New diagnostic assessment"
        subtitle="Choose the learning objective; the system offers diagnostic questions designed to distinguish possible misconceptions related to it."
      />
      <ErrorBox error={classes.error || bank.error} />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Assessment details" className="lg:col-span-1">
          <div className="space-y-4 text-sm">
            <label className="block">
              <span className="font-medium text-slate-700">Class</span>
              <select value={classId} onChange={(e) => setClassId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2">
                {classes.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.student_count} students)
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <span className="font-medium text-slate-700">Subject</span>
                <p className="mt-1 rounded-lg bg-slate-100 px-3 py-2">{bank.data?.subject}</p>
              </div>
              <div>
                <span className="font-medium text-slate-700">Topic</span>
                <p className="mt-1 rounded-lg bg-slate-100 px-3 py-2">{bank.data?.topic}</p>
              </div>
            </div>
            <label className="block">
              <span className="font-medium text-slate-700">Learning objective</span>
              <select value={objective} onChange={(e) => setObjective(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2">
                {bank.data?.learning_objectives.map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-medium text-slate-700">Title (optional)</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Fractions Diagnostic Assessment" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
            </label>
            <Button className="w-full" onClick={submit} disabled={busy || !classId || selected.length === 0}>
              {busy ? 'Creating…' : 'Start assessment →'}
            </Button>
            <ErrorBox error={error} />
          </div>
        </Card>

        <Card
          title="Diagnostic questions"
          subtitle={`${selected.length} / ${bank.data?.questions.length} questions selected`}
          className="lg:col-span-2"
        >
          <Notice>
            The targeted error categories are <b>hypotheses about possible errors</b>. A wrong answer alone does not prove a misconception; the analysis
            considers the student's reasoning and their answers to the other questions together.
          </Notice>
          <ol className="mt-4 space-y-3">
            {bank.data?.questions.map((q) => (
              <li key={q.bank_key}>
                <label className="flex cursor-pointer gap-3 rounded-lg border border-slate-200 p-4 hover:border-brand">
                  <input type="checkbox" checked={selected.includes(q.bank_key)} onChange={() => toggle(q.bank_key)} className="mt-1" />
                  <div className="flex-1">
                    <p className="text-xs font-semibold text-brand">
                      {q.label} · {q.concept}
                    </p>
                    <p className="mt-1 text-slate-900">{q.question_text}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-600">
                      <span>
                        Correct answer: <b className="font-mono text-slate-900">{q.correct_answer}</b>
                      </span>
                      <span className="text-slate-300">|</span>
                      <span>Targeted possible errors:</span>
                      {q.target_misconception_codes.map((c) => (
                        <CodeBadge key={c} code={c} name={misName[c]} />
                      ))}
                    </div>
                  </div>
                </label>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </>
  )
}

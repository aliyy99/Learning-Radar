import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'

const INPUT = 'mt-1 w-full rounded-lg border border-slate-300 px-3 py-2'
const EMPTY_DRAFT = { question_text: '', correct_answer: '', concept: '' }

function CustomQuestionForm({ onAdd }) {
  const [draft, setDraft] = useState(EMPTY_DRAFT)
  const set = (k) => (e) => setDraft((d) => ({ ...d, [k]: e.target.value }))
  const ready = draft.question_text.trim() && draft.correct_answer.trim()

  function add() {
    onAdd({
      question_text: draft.question_text.trim(),
      correct_answer: draft.correct_answer.trim(),
      concept: draft.concept.trim(),
    })
    setDraft(EMPTY_DRAFT)
  }

  return (
    <div className="space-y-3 rounded-lg border border-dashed border-slate-300 p-4 text-sm">
      <label className="block">
        <span className="font-medium text-slate-700">Question</span>
        <textarea value={draft.question_text} onChange={set('question_text')} rows={2} placeholder="e.g. What is 2/3 + 1/6?" className={INPUT} />
      </label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block">
          <span className="font-medium text-slate-700">Correct answer</span>
          <input value={draft.correct_answer} onChange={set('correct_answer')} placeholder="e.g. 5/6" className={INPUT} />
        </label>
        <label className="block">
          <span className="font-medium text-slate-700">Concept (optional)</span>
          <input value={draft.concept} onChange={set('concept')} placeholder="e.g. Adding with unlike denominators" className={INPUT} />
        </label>
      </div>
      <Button variant="secondary" onClick={add} disabled={!ready}>
        + Add question
      </Button>
    </div>
  )
}

export default function AssessmentCreatePage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const classes = useApi(() => api.listClasses(), [])
  const bank = useApi(() => api.questionBank(), [])

  const [classId, setClassId] = useState(params.get('classId') ?? '')
  const [subject, setSubject] = useState('')
  const [topic, setTopic] = useState('')
  const [objective, setObjective] = useState('')
  const [title, setTitle] = useState('')
  const [selected, setSelected] = useState(null)
  const [custom, setCustom] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!classId && classes.data?.length) setClassId(String(classes.data[0].id))
  }, [classes.data, classId])
  useEffect(() => {
    if (bank.data) {
      setSubject((s) => s || bank.data.subject)
      setTopic((t) => t || bank.data.topic)
      setObjective((o) => o || bank.data.learning_objectives[0])
      setSelected((s) => s ?? bank.data.questions.map((q) => q.bank_key))
    }
  }, [bank.data])

  const chosen = selected ?? []
  const total = chosen.length + custom.length

  function toggle(key) {
    setSelected((s) => ((s ?? []).includes(key) ? s.filter((k) => k !== key) : [...(s ?? []), key]))
  }

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const ordered = bank.data.questions.map((q) => q.bank_key).filter((k) => chosen.includes(k))
      const a = await api.createAssessment({
        class_id: Number(classId),
        title: title.trim() || undefined,
        subject: subject.trim(),
        topic: topic.trim(),
        learning_objective: objective.trim(),
        question_keys: ordered,
        custom_questions: custom,
      })
      navigate(`/assessments/${a.id}/answers`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (classes.loading || bank.loading) return <Spinner />

  const canSubmit = !busy && classId && total > 0 && subject.trim() && topic.trim() && objective.trim()

  return (
    <>
      <PageHeader
        eyebrow="Step 1 / 3"
        title="New diagnostic assessment"
        subtitle="Pick ready-made questions, write your own, or both. AI analyzes every student answer and groups the errors it finds into categories."
      />
      <ErrorBox error={classes.error || bank.error} />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Assessment details" className="lg:col-span-1">
          <div className="space-y-4 text-sm">
            <label className="block">
              <span className="font-medium text-slate-700">Class</span>
              <select value={classId} onChange={(e) => setClassId(e.target.value)} className={INPUT}>
                {classes.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.student_count} students)
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="font-medium text-slate-700">Subject</span>
                <input value={subject} onChange={(e) => setSubject(e.target.value)} className={INPUT} />
              </label>
              <label className="block">
                <span className="font-medium text-slate-700">Topic</span>
                <input value={topic} onChange={(e) => setTopic(e.target.value)} className={INPUT} />
              </label>
            </div>
            <label className="block">
              <span className="font-medium text-slate-700">Learning objective</span>
              <input value={objective} onChange={(e) => setObjective(e.target.value)} list="objectives" className={INPUT} />
              <datalist id="objectives">
                {bank.data?.learning_objectives.map((o) => (
                  <option key={o} value={o} />
                ))}
              </datalist>
            </label>
            <label className="block">
              <span className="font-medium text-slate-700">Title (optional)</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={`${topic || 'Topic'} Diagnostic Assessment`} className={INPUT} />
            </label>
            <Button className="w-full" onClick={submit} disabled={!canSubmit}>
              {busy ? 'Creating…' : `Start assessment (${total} questions) →`}
            </Button>
            <ErrorBox error={error} />
          </div>
        </Card>

        <div className="space-y-6 lg:col-span-2">
          <Notice>
            Every answer is analyzed by <b>AI</b>: it decides whether the answer is correct (equivalent forms are accepted) and groups the
            errors it finds into categories created from your students' answers. Write the correct answer clearly. A wrong answer alone does
            not prove a misconception; the analysis also considers the student's reasoning and their answers to the other questions.
          </Notice>

          <Card title="Your own questions" subtitle={`${custom.length} question(s) added`}>
            {custom.length > 0 && (
              <ol className="mb-4 space-y-2">
                {custom.map((q, i) => (
                  <li key={i} className="flex gap-3 rounded-lg border border-slate-200 p-3 text-sm">
                    <div className="flex-1">
                      {q.concept && <p className="text-xs font-semibold text-brand">{q.concept}</p>}
                      <p className="text-slate-900">{q.question_text}</p>
                      <p className="mt-1 text-xs text-slate-600">
                        Correct answer: <b className="font-mono text-slate-900">{q.correct_answer}</b>
                      </p>
                    </div>
                    <button
                      className="self-start text-xs text-slate-500 hover:text-red-600"
                      onClick={() => setCustom((c) => c.filter((_, j) => j !== i))}
                      aria-label="Remove question"
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ol>
            )}
            <CustomQuestionForm onAdd={(q) => setCustom((c) => [...c, q])} />
          </Card>

          <Card
            title="Ready-made questions"
            subtitle={`${chosen.length} / ${bank.data?.questions.length} selected · ${bank.data?.subject} · ${bank.data?.topic}`}
          >
            <ol className="space-y-3">
              {bank.data?.questions.map((q) => (
                <li key={q.bank_key}>
                  <label className="flex cursor-pointer gap-3 rounded-lg border border-slate-200 p-4 hover:border-brand">
                    <input type="checkbox" checked={chosen.includes(q.bank_key)} onChange={() => toggle(q.bank_key)} className="mt-1" />
                    <div className="flex-1">
                      <p className="text-xs font-semibold text-brand">{q.concept}</p>
                      <p className="mt-1 text-slate-900">{q.question_text}</p>
                      <p className="mt-2 text-xs text-slate-600">
                        Correct answer: <b className="font-mono text-slate-900">{q.correct_answer}</b>
                      </p>
                    </div>
                  </label>
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
    </>
  )
}

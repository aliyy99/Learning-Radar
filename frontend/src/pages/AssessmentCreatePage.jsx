import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, ErrorBox, Notice, PageHeader, PhotoButton, Spinner } from '../components/ui'
import { preparePhotos } from '../utils/photo'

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

const SOURCE_BADGE = {
  solved: { text: 'Answer worked out by AI — check it', cls: 'bg-amber-50 text-amber-800 ring-amber-200' },
  unknown: { text: 'Correct answer needed', cls: 'bg-red-50 text-red-700 ring-red-200' },
  on_page: { text: 'From photo', cls: 'bg-emerald-50 text-emerald-800 ring-emerald-200' },
}

// One teacher question, editable in place (questions read from a photo may need a fix).
function CustomQuestionItem({ index, q, onChange, onRemove }) {
  const set = (k) => (e) => onChange({ ...q, [k]: e.target.value, ...(k === 'correct_answer' ? { answer_source: 'checked' } : {}) })
  const missing = !q.correct_answer.trim()
  const badge = SOURCE_BADGE[missing ? 'unknown' : q.answer_source]
  return (
    <li className={`rounded-lg border p-3 text-sm ${missing ? 'border-red-300' : 'border-slate-200'}`}>
      <div className="mb-2 flex items-center gap-2">
        <span className="text-xs font-semibold text-slate-500">Question {index + 1}</span>
        {badge && <span className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${badge.cls}`}>{badge.text}</span>}
        <button className="ml-auto text-xs text-slate-500 hover:text-red-600" onClick={onRemove} aria-label={`Remove question ${index + 1}`}>
          Remove
        </button>
      </div>
      <textarea aria-label={`Question ${index + 1} text`} value={q.question_text} onChange={set('question_text')} rows={2} className="w-full rounded-md border border-slate-300 px-2 py-1" />
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label className="block text-xs text-slate-600">
          Correct answer
          <input aria-label={`Question ${index + 1} correct answer`} value={q.correct_answer} onChange={set('correct_answer')} className="mt-0.5 w-full rounded-md border border-slate-300 px-2 py-1 font-mono text-sm text-slate-900" />
        </label>
        <label className="block text-xs text-slate-600">
          Concept (optional)
          <input aria-label={`Question ${index + 1} concept`} value={q.concept} onChange={set('concept')} className="mt-0.5 w-full rounded-md border border-slate-300 px-2 py-1 text-sm text-slate-900" />
        </label>
      </div>
    </li>
  )
}

export default function AssessmentCreatePage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const classes = useApi(() => api.listClasses(), [])

  const [classId, setClassId] = useState(params.get('classId') ?? '')
  const [subject, setSubject] = useState('')
  const [topic, setTopic] = useState('')
  const [objective, setObjective] = useState('')
  const [title, setTitle] = useState('')
  const [custom, setCustom] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [manualOpen, setManualOpen] = useState(false)
  const [reading, setReading] = useState(false)
  const [photoError, setPhotoError] = useState(null)
  const [photoNote, setPhotoNote] = useState(null)

  useEffect(() => {
    if (!classId && classes.data?.length) setClassId(String(classes.data[0].id))
  }, [classes.data, classId])

  const total = custom.length
  const missingAnswers = custom.filter((q) => !q.correct_answer.trim()).length

  async function addFromPhoto(files) {
    setReading(true)
    setPhotoError(null)
    setPhotoNote(null)
    try {
      const images = await preparePhotos(files)
      const grade = classes.data?.find((c) => String(c.id) === String(classId))?.grade
      const res = await api.questionsFromPhoto({ images, subject: subject.trim(), topic: topic.trim(), grade })
      setCustom((c) => [...c, ...res.questions])
      const solved = res.questions.filter((q) => q.answer_source === 'solved').length
      const unknown = res.questions.filter((q) => q.answer_source === 'unknown').length
      const parts = [`${res.questions.length} question(s) read from the photo.`]
      if (solved) parts.push(`${solved} answer(s) were worked out by AI — check them.`)
      if (unknown) parts.push(`${unknown} question(s) need a correct answer.`)
      if (res.notes) parts.push(`AI note: ${res.notes}`)
      setPhotoNote({ tone: solved || unknown ? 'warn' : 'success', text: parts.join(' ') })
    } catch (err) {
      setPhotoError(err)
    } finally {
      setReading(false)
    }
  }

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const a = await api.createAssessment({
        class_id: Number(classId),
        title: title.trim() || undefined,
        subject: subject.trim(),
        topic: topic.trim(),
        learning_objective: objective.trim(),
        question_keys: [],
        custom_questions: custom.map(({ question_text, correct_answer, concept }) => ({
          question_text: question_text.trim(),
          correct_answer: correct_answer.trim(),
          concept: concept.trim(),
        })),
      })
      navigate(`/assessments/${a.id}/answers`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (classes.loading) return <Spinner />

  const canSubmit =
    !busy && !reading && classId && total > 0 && !missingAnswers && custom.every((q) => q.question_text.trim()) &&
    subject.trim() && topic.trim() && objective.trim()

  return (
    <>
      <PageHeader
        eyebrow="Step 1 / 3"
        title="New diagnostic assessment"
        subtitle="Add your questions from a photo of your worksheet (or type them). AI analyzes every student answer and groups the errors it finds into categories."
      />
      <ErrorBox error={classes.error} />
      {classes.data?.length === 0 && (
        <div className="mb-4">
          <Notice tone="warn">There is no class yet. Create a class and add its students on the home page first.</Notice>
        </div>
      )}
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
                <input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="e.g. Mathematics" className={INPUT} />
              </label>
              <label className="block">
                <span className="font-medium text-slate-700">Topic</span>
                <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Fractions" className={INPUT} />
              </label>
            </div>
            <label className="block">
              <span className="font-medium text-slate-700">Learning objective</span>
              <input
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
                placeholder="What should the students be able to do?"
                className={INPUT}
              />
            </label>
            <label className="block">
              <span className="font-medium text-slate-700">Title (optional)</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={`${topic || 'Topic'} Diagnostic Assessment`} className={INPUT} />
            </label>
            <Button className="w-full" onClick={submit} disabled={!canSubmit}>
              {busy ? 'Creating…' : `Start assessment (${total} questions) →`}
            </Button>
            {missingAnswers > 0 && (
              <p className="text-xs text-red-700">Write the correct answer for {missingAnswers} of your question(s) first.</p>
            )}
            <ErrorBox error={error} />
          </div>
        </Card>

        <div className="space-y-6 lg:col-span-2">
          <Notice>
            Every answer is analyzed by <b>AI</b>: it decides whether the answer is correct (equivalent forms are accepted) and groups the
            errors it finds into categories created from your students' answers. Write the correct answer clearly. A wrong answer alone does
            not prove a misconception; the analysis also considers the student's reasoning and their answers to the other questions.
          </Notice>

          <Card
            title="Questions"
            subtitle={`${custom.length} question(s) added · photograph your worksheet and AI reads the questions and answers`}
            actions={<PhotoButton onFiles={addFromPhoto} busy={reading} disabled={busy} />}
          >
            <div className="mb-4 space-y-2 empty:hidden">
              {photoNote && <Notice tone={photoNote.tone}>{photoNote.text}</Notice>}
              <ErrorBox error={photoError} />
            </div>
            {custom.length > 0 ? (
              <ol className="mb-4 space-y-2">
                {custom.map((q, i) => (
                  <CustomQuestionItem
                    key={i}
                    index={i}
                    q={q}
                    onChange={(next) => setCustom((c) => c.map((x, j) => (j === i ? next : x)))}
                    onRemove={() => setCustom((c) => c.filter((_, j) => j !== i))}
                  />
                ))}
              </ol>
            ) : (
              !reading && (
                <p className="mb-4 text-sm text-slate-500">
                  Take a photo of your question sheet (or answer key) — several pages at once are fine. The questions appear here for
                  you to check before the assessment is created.
                </p>
              )
            )}
            {manualOpen ? (
              <CustomQuestionForm onAdd={(q) => setCustom((c) => [...c, { ...q, answer_source: 'checked' }])} />
            ) : (
              <Button variant="ghost" className="px-0" onClick={() => setManualOpen(true)}>
                + Type a question instead
              </Button>
            )}
          </Card>

        </div>
      </div>
    </>
  )
}

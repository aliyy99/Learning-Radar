import { Fragment, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, DocumentButton, DocumentIcon, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'
import { prepareDocuments } from '../utils/documents'

const key = (sid, qid) => `${sid}:${qid}`

// Answers are not typed in: they come only from the students' papers (read by the AI). A cell that was read from a
// document (or saved earlier) can still be corrected, because the AI may misread something.
export default function AnswerEntryPage() {
  const { assessmentId } = useParams()
  const navigate = useNavigate()
  const assessment = useApi(() => api.getAssessment(assessmentId), [assessmentId])
  const classId = assessment.data?.class_id
  const students = useApi(() => (classId ? api.listStudents(classId) : Promise.resolve(null)), [classId])

  const [cells, setCells] = useState({})
  const [expanded, setExpanded] = useState({})
  const [dirty, setDirty] = useState(false)
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [readKeys, setReadKeys] = useState(() => new Set()) // cells that came from a document or were saved
  const [docOpen, setDocOpen] = useState(true)
  const [docStudent, setDocStudent] = useState('') // '' = recognize from the name on the paper
  const [reading, setReading] = useState(false)
  const [docError, setDocError] = useState(null)
  const [pendingDoc, setPendingDoc] = useState(null) // read, but the student is not known yet
  const [docLog, setDocLog] = useState([])

  const questions = assessment.data?.questions ?? []

  useEffect(() => {
    let cancelled = false
    api
      .getAnswers(assessmentId)
      .then((rows) => {
        if (cancelled) return
        const c = {}
        rows.forEach((r) => (c[key(r.student_id, r.question_id)] = { answer: r.answer, reasoning: r.reasoning ?? '' }))
        setCells(c)
        setReadKeys(new Set(Object.keys(c)))
      })
      .catch(setError)
    return () => {
      cancelled = true
    }
  }, [assessmentId])

  const filled = useMemo(() => Object.values(cells).filter((c) => c.answer?.trim()).length, [cells])
  const total = questions.length * (students.data?.length ?? 0)

  function update(sid, qid, field, value) {
    setCells((c) => ({ ...c, [key(sid, qid)]: { ...(c[key(sid, qid)] ?? { answer: '', reasoning: '' }), [field]: value } }))
    setDirty(true)
  }

  function applyDocumentAnswers(res, studentId) {
    const sid = Number(studentId)
    const s = students.data.find((x) => x.id === sid)
    setCells((c) => {
      const next = { ...c }
      res.answers.forEach((a) => (next[key(sid, a.question_id)] = { answer: a.answer, reasoning: a.reasoning ?? '' }))
      return next
    })
    setReadKeys((k) => new Set([...k, ...res.answers.map((a) => key(sid, a.question_id))]))
    if (res.answers.some((a) => a.reasoning)) setExpanded((e) => ({ ...e, [sid]: true }))
    setDirty(true)
    setPendingDoc(null)
    setDocStudent('')
    const labels = res.answers.map((a) => a.label).join(', ')
    setDocLog((log) => [
      {
        id: Date.now(),
        student: s ? `${s.student_code} ${s.name}` : `#${sid}`,
        text: res.answers.length ? `${labels} filled${res.student_detected ? ' (student recognized from the paper)' : ''}` : 'no answers found',
        notes: res.notes.filter((n) => !n.includes('choose the student')),
      },
      ...log.slice(0, 9),
    ])
    setStatus({ tone: 'info', text: `Answers read from the document were put in the table for ${s?.student_code ?? 'the student'}. Check them, then save.` })
  }

  async function readDocument(fileList) {
    setReading(true)
    setDocError(null)
    setPendingDoc(null)
    try {
      const files = await prepareDocuments(fileList)
      const res = await api.answersFromDocument(assessmentId, { files, student_id: docStudent ? Number(docStudent) : null })
      if (res.student_id == null) setPendingDoc(res)
      else applyDocumentAnswers(res, res.student_id)
    } catch (err) {
      setDocError(err)
    } finally {
      setReading(false)
    }
  }

  async function save() {
    const answers = []
    students.data.forEach((s) =>
      questions.forEach((q) => {
        const c = cells[key(s.id, q.id)] ?? { answer: '', reasoning: '' }
        answers.push({ student_id: s.id, question_id: q.id, answer: c.answer ?? '', reasoning: c.reasoning || null })
      }),
    )
    const res = await api.saveAnswers(Number(assessmentId), answers)
    setDirty(false)
    return res
  }

  async function onSave() {
    setBusy(true)
    setError(null)
    try {
      const res = await save()
      setStatus({ tone: 'success', text: `${res.saved} answers saved. Correctness is decided by the AI analysis.` })
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function onSaveAndAnalyze() {
    setBusy(true)
    setError(null)
    try {
      await save()
      setStatus({ tone: 'info', text: 'AI is analyzing every answer… (calls are spaced out for the free quota; this may take a few minutes)' })
      const runInfo = await api.runDiagnosis(assessmentId)
      navigate(`/assessments/${assessmentId}/diagnosis`, { state: { runInfo } })
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (assessment.loading || (classId && students.loading)) return <Spinner />
  if (assessment.error) return <ErrorBox error={assessment.error} />

  return (
    <>
      <PageHeader
        eyebrow={`Step 2 / 3 · ${assessment.data.class_name}`}
        title="Student answers"
        subtitle="Upload each student's paper (PDF, Word, a scan or a photo). AI copies the answers and the working steps into the table; you can correct what it misread. Reasoning is used to distinguish different causes behind the same wrong answer."
        actions={
          <>
            <Button variant={docOpen ? 'primary' : 'secondary'} onClick={() => setDocOpen((o) => !o)} disabled={busy}>
              <DocumentIcon />
              Add document
            </Button>
            <Button variant="secondary" onClick={onSave} disabled={busy || !dirty}>
              Save
            </Button>
            <Button onClick={onSaveAndAnalyze} disabled={busy || filled === 0}>
              {busy ? 'Working…' : 'Save and Start Analysis →'}
            </Button>
          </>
        }
      />

      <div className="mb-4 space-y-3">
        {status && <Notice tone={status.tone}>{status.text}</Notice>}
        <ErrorBox error={error} />
        {docOpen && (
          <Card
            title="Read answers from a student's paper"
            subtitle="Upload one student's paper at a time — PDF, Word, a scan or photos (several files or pages are fine). AI copies each final answer and the working steps / explanation into the table — it does not correct them."
          >
            <div className="flex flex-wrap items-end gap-3 text-sm">
              <label className="block">
                <span className="font-medium text-slate-700">Student</span>
                <select
                  value={docStudent}
                  onChange={(e) => setDocStudent(e.target.value)}
                  disabled={reading}
                  className="mt-1 block w-80 rounded-lg border border-slate-300 px-3 py-2"
                >
                  <option value="">Recognize from the name on the paper</option>
                  {students.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.student_code} {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <DocumentButton onFiles={readDocument} busy={reading} disabled={busy || !!pendingDoc}>
                Choose file(s)
              </DocumentButton>
              <Button variant="ghost" onClick={() => setDocOpen(false)} disabled={reading}>
                Close
              </Button>
            </div>
            <div className="mt-3 space-y-2">
              <ErrorBox error={docError} />
              {pendingDoc && (
                <Notice tone="warn">
                  <p>
                    {pendingDoc.answers.length} answer(s) were read
                    {pendingDoc.name_on_paper ? ` (name on the paper: “${pendingDoc.name_on_paper}”)` : ''}, but the student could not be
                    recognized. Whose paper is this?
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <select
                      aria-label="Student for the paper"
                      defaultValue=""
                      onChange={(e) => e.target.value && applyDocumentAnswers(pendingDoc, e.target.value)}
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-slate-900"
                    >
                      <option value="">Choose the student…</option>
                      {students.data?.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.student_code} {s.name}
                        </option>
                      ))}
                    </select>
                    <Button variant="ghost" onClick={() => setPendingDoc(null)}>
                      Discard
                    </Button>
                  </div>
                </Notice>
              )}
              {docLog.length > 0 && (
                <ul className="space-y-1 text-xs text-slate-600">
                  {docLog.map((l) => (
                    <li key={l.id}>
                      <b className="text-slate-800">{l.student}</b>: {l.text}
                      {l.notes.map((n) => (
                        <span key={n} className="ml-1 text-amber-800">
                          · {n}
                        </span>
                      ))}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>
        )}
      </div>

      <Card
        title={assessment.data.title}
        subtitle={`${filled} / ${total} answers filled${dirty ? ' · there are unsaved changes' : ''}`}
      >
        <div className="mb-4 grid gap-2 text-xs text-slate-600 md:grid-cols-2 xl:grid-cols-5">
          {questions.map((q) => (
            <div key={q.id} className="rounded-lg bg-slate-50 p-2">
              <b className="text-brand">{q.label}</b> {q.question_text}
            </div>
          ))}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="py-2 pr-3">Student</th>
                {questions.map((q) => (
                  <th key={q.id} className="px-1 py-2">
                    {q.label}
                  </th>
                ))}
                <th className="py-2 pl-2 text-right">Reasoning</th>
              </tr>
            </thead>
            <tbody>
              {students.data?.map((s) => {
                const hasRead = questions.some((q) => readKeys.has(key(s.id, q.id)))
                const open = expanded[s.id] && hasRead
                const reasonCount = questions.filter((q) => cells[key(s.id, q.id)]?.reasoning?.trim()).length
                return (
                  <Fragment key={s.id}>
                    <tr className="border-t border-slate-100">
                      <td className="py-1.5 pr-3">
                        <span className="font-mono text-xs text-slate-500">{s.student_code}</span> {s.name}
                      </td>
                      {questions.map((q) => (
                        <td key={q.id} className="px-1 py-1.5">
                          {readKeys.has(key(s.id, q.id)) ? (
                            <input
                              aria-label={`${s.student_code} ${q.label} answer`}
                              value={cells[key(s.id, q.id)]?.answer ?? ''}
                              onChange={(e) => update(s.id, q.id, 'answer', e.target.value)}
                              className="w-full min-w-20 rounded-md border border-slate-300 px-2 py-1 font-mono text-sm focus:border-brand focus:outline-none"
                            />
                          ) : (
                            <span className="block min-w-20 px-2 py-1 text-slate-300" aria-label={`${s.student_code} ${q.label}: no answer`}>
                              —
                            </span>
                          )}
                        </td>
                      ))}
                      <td className="py-1.5 pl-2 text-right">
                        {hasRead && (
                          <button
                            className="whitespace-nowrap text-xs font-medium text-brand hover:underline"
                            onClick={() => setExpanded((e) => ({ ...e, [s.id]: !open }))}
                          >
                            {open ? 'Hide' : reasonCount ? `${reasonCount} reasoning` : 'Reasoning'}
                          </button>
                        )}
                      </td>
                    </tr>
                    {open && (
                      <tr className="bg-slate-50">
                        <td className="py-2 pr-3 align-top text-xs text-slate-500">Working step / reasoning</td>
                        {questions.map((q) => (
                          <td key={q.id} className="px-1 py-2 align-top">
                            {readKeys.has(key(s.id, q.id)) && (
                              <textarea
                                aria-label={`${s.student_code} ${q.label} reasoning`}
                                rows={3}
                                value={cells[key(s.id, q.id)]?.reasoning ?? ''}
                                onChange={(e) => update(s.id, q.id, 'reasoning', e.target.value)}
                                className="w-full rounded-md border border-slate-300 px-2 py-1 text-xs"
                              />
                            )}
                          </td>
                        ))}
                        <td />
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  )
}

import { Fragment, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'

const key = (sid, qid) => `${sid}:${qid}`

function parsePasted(text, students, questions) {
  const byCode = Object.fromEntries(students.map((s) => [s.student_code.toUpperCase(), s.id]))
  const byLabel = Object.fromEntries(questions.map((q) => [q.label.toUpperCase(), q.id]))
  const cells = {}
  const errors = []
  text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
    .forEach((line, i) => {
      const parts = line.split(/\t|;/).map((p) => p.trim())
      const [code, label, answer = '', ...rest] = parts
      const sid = byCode[code?.toUpperCase()]
      const qid = byLabel[label?.toUpperCase()]
      if (!sid || !qid) {
        errors.push(`Line ${i + 1}: student code or question label not recognized (“${line.slice(0, 40)}”)`)
        return
      }
      cells[key(sid, qid)] = { answer, reasoning: rest.join(' ; ') }
    })
  return { cells, errors }
}

export default function AnswerEntryPage() {
  const { assessmentId } = useParams()
  const [params] = useSearchParams()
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
  const [pasteOpen, setPasteOpen] = useState(false)
  const [pasteText, setPasteText] = useState('')
  const [pasteErrors, setPasteErrors] = useState([])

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

  async function loadDemo() {
    setError(null)
    try {
      const demo = await api.getDemoAnswers(assessmentId)
      const c = {}
      demo.answers.forEach((a) => (c[key(a.student_id, a.question_id)] = { answer: a.answer, reasoning: a.reasoning ?? '' }))
      setCells(c)
      setDirty(true)
      setStatus({ tone: 'info', text: `${demo.answers.length} synthetic demo answers loaded. Review them and click “Save” to store them.` })
    } catch (err) {
      setError(err)
    }
  }

  function applyPaste() {
    const { cells: pasted, errors } = parsePasted(pasteText, students.data, questions)
    setPasteErrors(errors)
    const n = Object.keys(pasted).length
    if (n) {
      setCells((c) => ({ ...c, ...pasted }))
      setDirty(true)
      setStatus({ tone: 'info', text: `${n} answers pasted${errors.length ? `, ${errors.length} lines skipped` : ''}. Don't forget to save.` })
      if (!errors.length) setPasteOpen(false)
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
        title="Enter student answers"
        subtitle="For each student, enter the answer and any working steps/reasoning. Reasoning is used to distinguish different causes behind the same wrong answer."
        actions={
          <>
            <Button variant="secondary" onClick={loadDemo} disabled={busy}>
              Load demo answers
            </Button>
            <Button variant="secondary" onClick={() => setPasteOpen((o) => !o)} disabled={busy}>
              Bulk paste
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
        {params.get('demo') && filled === 0 && (
          <Notice>
            Demo scenario: load the answers of 30 synthetic students in class 7/A with <b>“Load demo answers”</b>. This data is fictional.
          </Notice>
        )}
        {status && <Notice tone={status.tone}>{status.text}</Notice>}
        <ErrorBox error={error} />
        {pasteOpen && (
          <Card title="Bulk paste" subtitle="Each line: student code ; question label ; answer ; reasoning (tab-separated spreadsheet rows are also accepted)">
            <textarea
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
              rows={6}
              placeholder={'S011;Q2;4/10;I added the numerators and I also added the denominators.\nS011;Q3;2/6;1+1=2, 2+4=6'}
              className="w-full rounded-lg border border-slate-300 p-3 font-mono text-sm"
            />
            {pasteErrors.length > 0 && (
              <ul className="mt-2 text-xs text-red-700">
                {pasteErrors.slice(0, 5).map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            )}
            <div className="mt-3 flex gap-2">
              <Button onClick={applyPaste} disabled={!pasteText.trim()}>
                Apply to table
              </Button>
              <Button variant="ghost" onClick={() => setPasteOpen(false)}>
                Close
              </Button>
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
                const open = expanded[s.id]
                const reasonCount = questions.filter((q) => cells[key(s.id, q.id)]?.reasoning?.trim()).length
                return (
                  <Fragment key={s.id}>
                    <tr className="border-t border-slate-100">
                      <td className="py-1.5 pr-3">
                        <span className="font-mono text-xs text-slate-500">{s.student_code}</span> {s.name}
                      </td>
                      {questions.map((q) => (
                        <td key={q.id} className="px-1 py-1.5">
                          <input
                            aria-label={`${s.student_code} ${q.label} answer`}
                            value={cells[key(s.id, q.id)]?.answer ?? ''}
                            onChange={(e) => update(s.id, q.id, 'answer', e.target.value)}
                            className="w-full min-w-20 rounded-md border border-slate-300 px-2 py-1 font-mono text-sm focus:border-brand focus:outline-none"
                          />
                        </td>
                      ))}
                      <td className="py-1.5 pl-2 text-right">
                        <button
                          className="whitespace-nowrap text-xs font-medium text-brand hover:underline"
                          onClick={() => setExpanded((e) => ({ ...e, [s.id]: !open }))}
                        >
                          {open ? 'Hide' : reasonCount ? `${reasonCount} reasoning` : '+ Add'}
                        </button>
                      </td>
                    </tr>
                    {open && (
                      <tr className="bg-slate-50">
                        <td className="py-2 pr-3 align-top text-xs text-slate-500">Working step / reasoning</td>
                        {questions.map((q) => (
                          <td key={q.id} className="px-1 py-2 align-top">
                            <textarea
                              aria-label={`${s.student_code} ${q.label} reasoning`}
                              rows={3}
                              value={cells[key(s.id, q.id)]?.reasoning ?? ''}
                              onChange={(e) => update(s.id, q.id, 'reasoning', e.target.value)}
                              className="w-full rounded-md border border-slate-300 px-2 py-1 text-xs"
                            />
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

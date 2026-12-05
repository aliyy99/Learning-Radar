import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, Card, DocumentButton, DocumentIcon, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'
import SolutionPreview, { isWholePage, solutionOf } from '../components/SolutionPreview'
import { prepareDocuments } from '../utils/documents'

const studentLabel = (s) => (s ? `${s.student_code} ${s.name}` : '')

function TrashIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden>
      <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6" />
    </svg>
  )
}

// Answers are read from the uploaded papers and saved on the server; the table only shows each student's paper.
export default function AnswerEntryPage() {
  const { assessmentId } = useParams()
  const navigate = useNavigate()
  const assessment = useApi(() => api.getAssessment(assessmentId), [assessmentId])
  const classId = assessment.data?.class_id
  const students = useApi(() => (classId ? api.listStudents(classId) : Promise.resolve(null)), [classId])

  const [sheets, setSheets] = useState([])
  const [answerCount, setAnswerCount] = useState(0)
  const [status, setStatus] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [docOpen, setDocOpen] = useState(true)
  const [docStudent, setDocStudent] = useState('') // '' = none chosen; the server then matches the name on the paper
  const [reading, setReading] = useState(false)
  const [docError, setDocError] = useState(null)
  const [docLog, setDocLog] = useState([])
  const [preview, setPreview] = useState(null) // { sheetId, view: questionId }

  const questions = assessment.data?.questions ?? []

  const reload = useCallback(async () => {
    const [list, answers] = await Promise.all([api.listAnswerSheets(assessmentId), api.getAnswers(assessmentId)])
    setSheets(list)
    setAnswerCount(answers.length)
    return list
  }, [assessmentId])

  useEffect(() => {
    reload().catch(setError)
  }, [reload])

  const studentById = useMemo(() => new Map((students.data ?? []).map((s) => [s.id, s])), [students.data])
  const sheetByStudent = useMemo(
    () => new Map(sheets.filter((s) => s.student_id != null).map((s) => [s.student_id, s])),
    [sheets],
  )
  const pending = sheets.filter((s) => s.student_id == null)
  const previewSheet = preview && sheets.find((s) => s.id === preview.sheetId)

  function log(student, text, notes = []) {
    setDocLog((l) => [{ id: Date.now() + Math.random(), student, text, notes }, ...l.slice(0, 9)])
  }

  function foundText(sheet) {
    const labels = sheet?.solutions.map((s) => s.label) ?? []
    return labels.length ? `solutions found for ${labels.join(', ')}` : 'no solutions were found on the paper'
  }

  async function readDocument(fileList) {
    const chosen = docStudent ? studentById.get(Number(docStudent)) : null
    if (chosen && sheetByStudent.has(chosen.id) && !window.confirm(`${studentLabel(chosen)} already has a paper. Replace it?`)) return
    setReading(true)
    setDocError(null)
    try {
      const files = await prepareDocuments(fileList)
      const res = await api.answersFromDocument(assessmentId, { files, student_id: chosen?.id ?? null })
      const list = await reload()
      const notes = res.notes.filter((n) => !n.includes('choose the student'))
      if (res.student_id == null) {
        log(res.name_on_paper || 'Unrecognized paper', 'waiting for you to choose the student', notes)
      } else {
        const s = studentById.get(res.student_id)
        const sheet = list.find((x) => x.id === res.sheet_id)
        log(studentLabel(s), `${foundText(sheet)}${res.student_detected ? ' (student recognized from the paper)' : ''}`, notes)
        setStatus({ tone: 'success', text: `The paper of ${studentLabel(s)} was saved. Use the buttons in the table to see the solutions.` })
      }
      setDocStudent('')
    } catch (err) {
      setDocError(err)
    } finally {
      setReading(false)
    }
  }

  async function assign(sheet, studentId) {
    const s = studentById.get(Number(studentId))
    if (!s) return
    if (sheetByStudent.has(s.id) && !window.confirm(`${studentLabel(s)} already has a paper. Replace it?`)) return
    setDocError(null)
    try {
      const saved = await api.assignAnswerSheet(sheet.id, s.id)
      await reload()
      log(studentLabel(s), foundText(saved))
    } catch (err) {
      setDocError(err)
    }
  }

  async function discard(sheet) {
    setDocError(null)
    try {
      await api.deleteAnswerSheet(sheet.id)
      await reload()
    } catch (err) {
      setDocError(err)
    }
  }

  async function removePaper(student, sheet) {
    if (!window.confirm(`Delete the paper of ${studentLabel(student)}? Its answers and analysis results are deleted too.`)) return
    setError(null)
    try {
      await api.deleteAnswerSheet(sheet.id)
      if (preview?.sheetId === sheet.id) setPreview(null)
      await reload()
      setStatus({ tone: 'info', text: `The paper of ${studentLabel(student)} was deleted.` })
    } catch (err) {
      setError(err)
    }
  }

  async function onAnalyze() {
    setBusy(true)
    setError(null)
    try {
      setStatus({ tone: 'info', text: 'Analyzing every answer…' })
      const runInfo = await api.runDiagnosis(assessmentId)
      navigate(`/assessments/${assessmentId}/diagnosis`, { state: { runInfo } })
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (assessment.loading || (classId && students.loading)) return <Spinner />
  if (assessment.error) return <ErrorBox error={assessment.error} />

  const solutionButtons = (sheet, prefix) => (
    <div className="flex flex-wrap gap-1.5">
      {questions.map((q) => {
        const sol = solutionOf(sheet, q.id)
        const whole = isWholePage(sol)
        return (
          <button
            key={q.id}
            type="button"
            disabled={!sol}
            aria-label={`${prefix} ${q.label} solution`}
            title={!sol ? 'No solution found for this question' : whole ? 'The area was not found; the whole page is shown' : undefined}
            onClick={() => setPreview({ sheetId: sheet.id, view: q.id })}
            className={`relative rounded-md px-2.5 py-1 text-xs font-semibold ring-1 transition-colors ${
              sol ? 'bg-blue-50 text-brand ring-blue-200 hover:bg-blue-100' : 'cursor-not-allowed bg-white text-slate-300 ring-slate-200'
            }`}
          >
            {q.label}
            {whole && <span className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-amber-400" aria-hidden />}
          </button>
        )
      })}
    </div>
  )

  return (
    <>
      <PageHeader
        eyebrow={`Step 2 / 3 · ${assessment.data.class_name}`}
        title="Student answers"
        subtitle="Upload each student's paper (PDF, a scan or a photo). Every solution is cut out by the question number the student wrote next to it, and the answers are saved for the analysis. Use the buttons next to a student to look at their work."
        actions={
          <>
            <Button variant={docOpen ? 'primary' : 'secondary'} onClick={() => setDocOpen((o) => !o)} disabled={busy}>
              <DocumentIcon />
              Add paper
            </Button>
            <Button onClick={onAnalyze} disabled={busy || reading || answerCount === 0}>
              {busy ? 'Working…' : 'Start Analysis →'}
            </Button>
          </>
        }
      />

      <div className="mb-4 space-y-3">
        {status && <Notice tone={status.tone}>{status.text}</Notice>}
        <ErrorBox error={error} />
        {docOpen && (
          <Card
            title="Upload a student's paper"
            subtitle="One student at a time — PDF, a scan or photos (several files or pages are fine). If the paper has several questions, the student should write the question number (1), 2. or Soru 3) before each solution. A new paper replaces the student's earlier one."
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
                  <option value="">Choose a student</option>
                  {students.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {studentLabel(s)}
                    </option>
                  ))}
                </select>
              </label>
              <DocumentButton onFiles={readDocument} busy={reading} disabled={busy}>
                Choose file(s)
              </DocumentButton>
              <Button variant="ghost" onClick={() => setDocOpen(false)} disabled={reading}>
                Close
              </Button>
            </div>
            <div className="mt-3 space-y-2">
              <ErrorBox error={docError} />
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
        {pending.map((sheet) => (
          <Notice key={sheet.id} tone="warn">
            <p>
              A paper with {sheet.answer_count} answer(s)
              {sheet.name_on_paper ? ` (name on the paper: “${sheet.name_on_paper}”)` : ''} could not be matched to a
              student. Whose paper is this?
            </p>
            <div className="mt-2">{solutionButtons(sheet, 'Unrecognized paper')}</div>
            <div className="mt-2 flex flex-wrap gap-2">
              <select
                aria-label="Student for the paper"
                defaultValue=""
                onChange={(e) => e.target.value && assign(sheet, e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-slate-900"
              >
                <option value="">Choose the student…</option>
                {students.data?.map((s) => (
                  <option key={s.id} value={s.id}>
                    {studentLabel(s)}
                  </option>
                ))}
              </select>
              <Button variant="ghost" onClick={() => discard(sheet)}>
                Discard
              </Button>
            </div>
          </Notice>
        ))}
      </div>

      <Card
        title={assessment.data.title}
        subtitle={`${sheetByStudent.size} / ${students.data?.length ?? 0} students have a paper`}
      >
        <div className="mb-4 grid gap-2 text-xs text-slate-600 md:grid-cols-2 xl:grid-cols-5">
          {questions.map((q) => (
            <div key={q.id} className="rounded-lg bg-slate-50 p-2">
              <b className="text-brand">{q.label}</b> {q.question_text}
            </div>
          ))}
        </div>
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-2 pr-3">Student</th>
              <th className="py-2">Solutions</th>
              <th className="py-2" aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {students.data?.map((s) => {
              const sheet = sheetByStudent.get(s.id)
              return (
                <tr key={s.id} className="border-t border-slate-100">
                  <td className="py-2 pr-3">
                    <span className="font-mono text-xs text-slate-500">{s.student_code}</span> {s.name}
                  </td>
                  <td className="py-2">
                    {sheet ? solutionButtons(sheet, s.student_code) : <span className="text-xs text-slate-400">No paper yet</span>}
                  </td>
                  <td className="py-2 pl-2 text-right">
                    {sheet && (
                      <button
                        type="button"
                        aria-label={`Delete the paper of ${s.student_code}`}
                        title="Delete this paper"
                        onClick={() => removePaper(s, sheet)}
                        className="rounded-md p-1.5 text-slate-400 transition-colors hover:bg-red-50 hover:text-red-600"
                      >
                        <TrashIcon />
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Card>

      {previewSheet && (
        <SolutionPreview
          student={studentById.get(previewSheet.student_id)}
          sheet={previewSheet}
          questions={questions}
          view={preview.view}
          onView={(view) => setPreview((p) => ({ ...p, view }))}
          onClose={() => setPreview(null)}
        />
      )}
    </>
  )
}

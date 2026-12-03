import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, ButtonLink, Card, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'
import { autoSlashClassName, formatDate, gradeFromClassName } from '../utils/format'

const INPUT = 'rounded-lg border border-slate-300 px-3 py-2 text-sm'
const GRADES = Array.from({ length: 12 }, (_, i) => i + 1)

function AddStudentForm({ classId, onCreated }) {
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState(null)
  async function submit(e) {
    e.preventDefault()
    setError(null)
    try {
      await api.createStudent({ class_id: Number(classId), name, student_code: code })
      setName('')
      setCode('')
      onCreated()
    } catch (err) {
      setError(err)
    }
  }
  return (
    <form onSubmit={submit} className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <input required value={code} onChange={(e) => setCode(e.target.value)} placeholder="Student code (e.g. S031)" className={`w-40 ${INPUT}`} />
        <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Name or nickname" className={`min-w-0 flex-1 ${INPUT}`} />
        <Button type="submit" variant="secondary" disabled={!name.trim() || !code.trim()}>
          Add student
        </Button>
      </div>
      <ErrorBox error={error} />
    </form>
  )
}

function EditClassForm({ cls, onSaved, onCancel }) {
  const [name, setName] = useState(cls.name)
  const [grade, setGrade] = useState(cls.grade)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.updateClass(cls.id, { name: name.trim(), grade: Number(grade) })
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }
  return (
    <Card title="Edit class">
      <form onSubmit={submit} className="space-y-2">
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm">
            <span className="block font-medium text-slate-700">Class name</span>
            <input
              aria-label="Class name"
              required
              value={name}
              onChange={(e) => {
                const next = autoSlashClassName(name, e.target.value)
                setName(next)
                const g = gradeFromClassName(next)
                if (g) setGrade(g)
              }}
              className={`mt-1 w-48 ${INPUT}`}
            />
          </label>
          <label className="text-sm">
            <span className="block font-medium text-slate-700">Grade</span>
            <select aria-label="Grade" value={grade} onChange={(e) => setGrade(e.target.value)} className={`mt-1 ${INPUT}`}>
              {GRADES.map((g) => (
                <option key={g} value={g}>
                  Grade {g}
                </option>
              ))}
            </select>
          </label>
          <Button type="submit" disabled={busy || !name.trim()}>
            {busy ? 'Saving…' : 'Save'}
          </Button>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
        <ErrorBox error={error} />
      </form>
    </Card>
  )
}

function StudentRow({ student, onChanged }) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(student.name)
  const [code, setCode] = useState(student.student_code)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  function startEdit() {
    setName(student.name)
    setCode(student.student_code)
    setError(null)
    setEditing(true)
  }

  async function save(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.updateStudent(student.id, { name: name.trim(), student_code: code.trim() })
      setEditing(false)
      onChanged()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    const ok = window.confirm(
      `Delete ${student.student_code} ${student.name}?\n\nTheir answers and analysis results in every assessment are deleted too. This cannot be undone.`,
    )
    if (!ok) return
    setBusy(true)
    setError(null)
    try {
      await api.deleteStudent(student.id)
      onChanged()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (editing) {
    return (
      <li className="py-2">
        <form onSubmit={save} className="flex flex-wrap items-center gap-2">
          <input aria-label="Student code" required value={code} onChange={(e) => setCode(e.target.value)} className={`w-32 font-mono ${INPUT}`} />
          <input aria-label="Student name" required value={name} onChange={(e) => setName(e.target.value)} className={`min-w-0 flex-1 ${INPUT}`} />
          <Button type="submit" disabled={busy || !name.trim() || !code.trim()}>
            Save
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setEditing(false)
              setError(null)
            }}
            disabled={busy}
          >
            Cancel
          </Button>
        </form>
        <div className="mt-1">
          <ErrorBox error={error} />
        </div>
      </li>
    )
  }
  return (
    <li className="py-2">
      <div className="flex items-center gap-3 text-sm">
        <span className="w-20 shrink-0 font-mono text-xs text-slate-500">{student.student_code}</span>
        <span className="flex-1">{student.name}</span>
        <button className="text-xs font-medium text-brand hover:underline disabled:text-slate-400" onClick={startEdit} disabled={busy}>
          Edit
        </button>
        <button
          className="text-xs font-medium text-slate-500 hover:text-red-600 disabled:text-slate-400"
          onClick={remove}
          disabled={busy}
          aria-label={`Delete ${student.student_code}`}
        >
          Delete
        </button>
      </div>
      <ErrorBox error={error} />
    </li>
  )
}

export default function ClassPage() {
  const { classId } = useParams()
  const navigate = useNavigate()
  const classes = useApi(() => api.listClasses(), [])
  const students = useApi(() => api.listStudents(classId), [classId])
  const assessments = useApi(() => api.listAssessments(classId), [classId])
  const cls = classes.data?.find((c) => String(c.id) === classId)
  const [editing, setEditing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(null)

  function studentsChanged() {
    students.reload()
    classes.reload() // student count
  }

  async function deleteClass() {
    const nStudents = students.data?.length ?? 0
    const nAssessments = assessments.data?.length ?? 0
    const ok = window.confirm(
      `Delete class ${cls.name}?\n\n${nStudents} student(s) and ${nAssessments} assessment(s) of this class are deleted too, ` +
        'with all their questions, answers and analysis results. This cannot be undone.',
    )
    if (!ok) return
    setDeleting(true)
    setDeleteError(null)
    try {
      await api.deleteClass(cls.id)
      navigate('/')
    } catch (err) {
      setDeleteError(err)
      setDeleting(false)
    }
  }

  if (classes.loading && !classes.data) return <Spinner />
  if (classes.data && !cls) return <ErrorBox error={new Error('Class not found. It may have been deleted.')} />

  return (
    <>
      <PageHeader
        eyebrow="Class"
        title={cls ? `${cls.name} · Grade ${cls.grade}` : 'Class'}
        subtitle={students.data ? `${students.data.length} students` : undefined}
        actions={
          <>
            <Button variant="secondary" onClick={() => setEditing(true)} disabled={editing || deleting}>
              Edit class
            </Button>
            <Button
              variant="secondary"
              className="text-red-700! hover:bg-red-50"
              onClick={deleteClass}
              disabled={deleting || students.loading || assessments.loading}
            >
              {deleting ? 'Deleting…' : 'Delete class'}
            </Button>
            <ButtonLink to={`/assessments/new?classId=${classId}`}>+ Assessment for this class</ButtonLink>
          </>
        }
      />
      <div className="mb-4 space-y-3 empty:hidden">
        <ErrorBox error={deleteError} />
        {editing && cls && (
          <EditClassForm
            cls={cls}
            onCancel={() => setEditing(false)}
            onSaved={() => {
              setEditing(false)
              classes.reload()
            }}
          />
        )}
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Student list" className="lg:col-span-2">
          {students.loading && !students.data && <Spinner />}
          <ErrorBox error={students.error} onRetry={students.reload} />
          {students.data && (
            <>
              <Notice>Using anonymous student codes instead of full names is recommended.</Notice>
              {students.data.length === 0 ? (
                <p className="mt-4 text-sm text-slate-500">No students in this class yet.</p>
              ) : (
                <ul className="mt-4 divide-y divide-slate-100">
                  {students.data.map((s) => (
                    <StudentRow key={s.id} student={s} onChanged={studentsChanged} />
                  ))}
                </ul>
              )}
              <div className="mt-5">
                <AddStudentForm classId={classId} onCreated={studentsChanged} />
              </div>
            </>
          )}
        </Card>
        <Card title="Assessments">
          {assessments.data?.length === 0 && <p className="text-sm text-slate-500">No assessments for this class yet.</p>}
          <ul className="divide-y divide-slate-100">
            {assessments.data?.map((a) => (
              <li key={a.id} className="py-3 text-sm">
                <p className="font-medium">#{a.id} {a.title}</p>
                <p className="text-xs text-slate-500">{formatDate(a.created_at)} · {a.answer_count} answers</p>
                <div className="mt-1 flex gap-3">
                  <Link className="text-brand hover:underline" to={`/assessments/${a.id}/answers`}>Answers</Link>
                  {a.diagnosis_count > 0 && (
                    <Link className="text-brand hover:underline" to={`/assessments/${a.id}/diagnosis`}>Learning map</Link>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  )
}

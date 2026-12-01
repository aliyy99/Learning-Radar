import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Button, ButtonLink, Card, ErrorBox, Notice, PageHeader, Spinner } from '../components/ui'
import { formatDate } from '../utils/format'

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
        <input required value={code} onChange={(e) => setCode(e.target.value)} placeholder="Student code (e.g. S031)" className="w-40 rounded-lg border border-slate-300 px-3 py-2 text-sm" />
        <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Name or nickname" className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm" />
        <Button type="submit" variant="secondary" disabled={!name.trim() || !code.trim()}>
          Add student
        </Button>
      </div>
      <ErrorBox error={error} />
    </form>
  )
}

export default function ClassPage() {
  const { classId } = useParams()
  const classes = useApi(() => api.listClasses(), [])
  const students = useApi(() => api.listStudents(classId), [classId])
  const assessments = useApi(() => api.listAssessments(classId), [classId])
  const cls = classes.data?.find((c) => String(c.id) === classId)

  return (
    <>
      <PageHeader
        eyebrow="Class"
        title={cls ? `${cls.name} · Grade ${cls.grade} Mathematics` : 'Class'}
        subtitle={students.data ? `${students.data.length} students` : undefined}
        actions={<ButtonLink to={`/assessments/new?classId=${classId}`}>+ Assessment for this class</ButtonLink>}
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Student list" className="lg:col-span-2">
          {students.loading && <Spinner />}
          <ErrorBox error={students.error} onRetry={students.reload} />
          {students.data && (
            <>
              <Notice>Student names in the demo class are fictional (synthetic data). Anonymous student codes are recommended for real use.</Notice>
              <div className="mt-4 grid grid-cols-1 gap-x-6 sm:grid-cols-2">
                {students.data.map((s) => (
                  <div key={s.id} className="flex justify-between border-b border-slate-100 py-2 text-sm">
                    <span>{s.name}</span>
                    <span className="font-mono text-xs text-slate-500">{s.student_code}</span>
                  </div>
                ))}
              </div>
              <div className="mt-5">
                <AddStudentForm classId={classId} onCreated={students.reload} />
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

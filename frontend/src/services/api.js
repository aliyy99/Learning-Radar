export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

async function request(path, { method = 'GET', body, params } = {}) {
  let url = `/api${path}`
  if (params) {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    if ([...qs].length) url += `?${qs}`
  }
  let res
  try {
    res = await fetch(url, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError('Cannot reach the server. Is the backend running? (uvicorn, port 8000)', 0)
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    let msg = data?.detail ?? `Request failed (${res.status})`
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join('; ')
    throw new ApiError(msg, res.status)
  }
  return data
}

export const api = {
  health: () => request('/health'),
  listClasses: () => request('/classes'),
  createClass: (payload) => request('/classes', { method: 'POST', body: payload }),
  listStudents: (classId) => request(`/classes/${classId}/students`),
  createStudent: (payload) => request('/students', { method: 'POST', body: payload }),
  updateClass: (id, payload) => request(`/classes/${id}`, { method: 'PATCH', body: payload }),
  deleteClass: (id) => request(`/classes/${id}`, { method: 'DELETE' }),
  updateStudent: (id, payload) => request(`/students/${id}`, { method: 'PATCH', body: payload }),
  deleteStudent: (id) => request(`/students/${id}`, { method: 'DELETE' }),
  previewStudentImport: (payload) => request('/students/import', { method: 'POST', body: payload }),
  createStudentsBulk: (payload) => request('/students/bulk', { method: 'POST', body: payload }),
  listAssessments: (classId) => request('/assessments', { params: { class_id: classId } }),
  createAssessment: (payload) => request('/assessments', { method: 'POST', body: payload }),
  getAssessment: (id) => request(`/assessments/${id}`),
  deleteAssessment: (id) => request(`/assessments/${id}`, { method: 'DELETE' }),
  getAnswers: (id) => request(`/assessments/${id}/answers`),
  questionsFromDocument: (payload) => request('/document-import/questions', { method: 'POST', body: payload }),
  answersFromDocument: (assessmentId, payload) =>
    request(`/assessments/${assessmentId}/document-answers`, { method: 'POST', body: payload }),
  listAnswerSheets: (assessmentId) => request(`/assessments/${assessmentId}/answer-sheets`),
  assignAnswerSheet: (sheetId, studentId) =>
    request(`/answer-sheets/${sheetId}/assign`, { method: 'POST', body: { student_id: studentId } }),
  deleteAnswerSheet: (sheetId) => request(`/answer-sheets/${sheetId}`, { method: 'DELETE' }),
  runDiagnosis: (id) => request(`/diagnosis/${id}`, { method: 'POST' }),
  getDiagnosisJob: (id) => request(`/diagnosis/${id}/job`),
  getDiagnoses: (id, studentId) => request(`/diagnosis/${id}`, { params: { student_id: studentId } }),
  getDashboard: (id) => request(`/dashboard/${id}`),
}

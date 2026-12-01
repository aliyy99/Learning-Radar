import { Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import DashboardPage from './pages/DashboardPage'
import ClassPage from './pages/ClassPage'
import AssessmentCreatePage from './pages/AssessmentCreatePage'
import AnswerEntryPage from './pages/AnswerEntryPage'
import DiagnosisDashboardPage from './pages/DiagnosisDashboardPage'
import StudentDetailPage from './pages/StudentDetailPage'
import RecommendationsPage from './pages/RecommendationsPage'
import { EmptyState, ButtonLink } from './components/ui'

function NotFound() {
  return (
    <EmptyState title="Page not found" action={<ButtonLink to="/">Back to home</ButtonLink>}>
      The page you are looking for does not exist.
    </EmptyState>
  )
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<DashboardPage />} />
        <Route path="classes/:classId" element={<ClassPage />} />
        <Route path="assessments/new" element={<AssessmentCreatePage />} />
        <Route path="assessments/:assessmentId/answers" element={<AnswerEntryPage />} />
        <Route path="assessments/:assessmentId/diagnosis" element={<DiagnosisDashboardPage />} />
        <Route path="assessments/:assessmentId/students/:studentId" element={<StudentDetailPage />} />
        <Route path="assessments/:assessmentId/recommendations" element={<RecommendationsPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

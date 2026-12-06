import { Navigate, Route, Routes } from 'react-router-dom'

import AppShell from './components/AppShell'
import AnalysisProgress from './features/analysis/AnalysisProgress'
import NewAnalysis from './features/analysis/NewAnalysis'
import ReportHistory from './features/reports/ReportHistory'
import ReportPage from './features/reports/ReportPage'
import ResumeLibrary from './features/resumes/ResumeLibrary'

export default function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<ResumeLibrary />} />
        <Route path="/analysis/new" element={<NewAnalysis />} />
        <Route path="/analysis/:taskId" element={<AnalysisProgress />} />
        <Route path="/reports" element={<ReportHistory />} />
        <Route path="/reports/:taskId" element={<ReportPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}


import type { Analysis, AnalysisReport, Resume, ResumeDetail } from '../types/api'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000/api/v1'

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, init)
  } catch (error) {
    throw new ApiError(
      `无法连接后端服务或请求被浏览器拦截。请检查后端地址与 CORS 配置。${error instanceof Error ? `（${error.message}）` : ''}`,
      0,
    )
  }
  if (!response.ok) {
    let message = `请求失败（${response.status}）`
    try {
      const body = (await response.json()) as { detail?: string }
      if (body.detail) message = body.detail
    } catch {
      // Keep the status-based message when the response is not JSON.
    }
    throw new ApiError(message, response.status)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const api = {
  listResumes: () => request<Resume[]>('/resumes'),
  getResume: (id: string) => request<ResumeDetail>(`/resumes/${id}`),
  uploadResume: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<ResumeDetail>('/resumes', { method: 'POST', body: form })
  },
  deleteResume: (id: string) => request<void>(`/resumes/${id}`, { method: 'DELETE' }),
  createAnalysis: (resumeId: string, jdText: string) =>
    request<Analysis>('/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resume_id: resumeId, jd_text: jdText }),
    }),
  listAnalyses: () => request<Analysis[]>('/analyses'),
  getAnalysis: (id: string) => request<Analysis>(`/analyses/${id}`),
  getReport: (id: string) => request<AnalysisReport>(`/analyses/${id}/report`),
}


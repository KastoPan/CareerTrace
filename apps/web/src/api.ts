import type { AgentRun, AgentStep, Analysis, CareerFact, ContextPackageSummary, Conversation, ConversationTurn, Evidence, FactExtractionResponse, GuardReport, Job, JDVersion, Material, MaterialKind, MemoryProposal, Requirement, ResourceDeletionResult, ResumeVersionComparison, ResumeVersionSummary, Suggestion, SuggestionDecision, SuggestionPlan, SuggestionType, TurnAccepted } from './types'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000/api/v1'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string; error?: { message?: string } } | null
    throw new Error(body?.error?.message ?? body?.detail ?? `请求失败（${response.status}）`)
  }
  return response.json() as Promise<T>
}

export const api = {
  listMaterials: () => request<Material[]>('/materials'),
  deleteMaterial: (materialId: string) => request<ResourceDeletionResult>(`/materials/${materialId}`, { method: 'DELETE' }),
  listEvidence: (versionId: string) => request<Evidence[]>(`/evidence?material_version_id=${versionId}`),
  listFacts: () => request<CareerFact[]>('/career-facts'),
  importMaterial: (input: { displayName: string; kind: MaterialKind; content?: string; file?: File }) => {
    const form = new FormData()
    form.set('display_name', input.displayName)
    form.set('kind', input.kind)
    if (input.file) form.set('file', input.file)
    else if (input.content !== undefined) form.set('content', input.content)
    return request<{ material: Material }>('/materials', { method: 'POST', body: form })
  },
  setEvidenceEnabled: (id: string, enabled: boolean) =>
    request<Evidence>(`/evidence/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) }),
  extractFacts: (versionId: string) => request<FactExtractionResponse>(`/material-versions/${versionId}/fact-extractions`, { method: 'POST' }),
  reviewFact: (id: string, body: { action: 'confirm' | 'edit_confirm' | 'reject'; revision: number; statement?: string }) =>
    request(`/career-facts/${id}/reviews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  confirmFactsBatch: (items: Array<{ fact_id: string; revision: number }>) =>
    request<CareerFact[]>('/career-facts/batch-confirmations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) }),
  listJobs:()=>request<Job[]>('/job-descriptions'),
  deleteJob:(jobId:string)=>request<ResourceDeletionResult>(`/job-descriptions/${jobId}`,{method:'DELETE'}),
  createJob:(body:{display_name:string;raw_text:string;company?:string})=>request<{job:Job;version:JDVersion}>('/job-descriptions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),
  getJDVersion:(id:string)=>request<JDVersion>(`/job-description-versions/${id}`),
  listRequirements:(id:string)=>request<Requirement[]>(`/job-description-versions/${id}/requirements`),
  extractRequirements:(id:string)=>request<Requirement[]>(`/job-description-versions/${id}/requirement-extractions`,{method:'POST'}),
  updateRequirement:(id:string,body:Partial<Requirement>&{revision:number})=>request<Requirement>(`/requirements/${id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),
  createAnalysis:(body:{jd_version_id:string;target_material_version_id:string})=>request<Analysis>('/analyses',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),
  getAnalysis:(id:string)=>request<Analysis>(`/analyses/${id}`),
  listAnalyses:(jdVersionId:string)=>request<Analysis[]>(`/analyses?jd_version_id=${jdVersionId}`),
  listAllAnalyses:()=>request<Analysis[]>('/analyses'),
  listSuggestions:(analysisId:string)=>request<Suggestion[]>(`/analyses/${analysisId}/suggestions`),
  getSuggestion:(suggestionId:string)=>request<Suggestion>(`/suggestions/${suggestionId}`),
  getSuggestionHistory:(suggestionId:string)=>request<Suggestion[]>(`/suggestions/${suggestionId}/history`),
  generateSuggestion:(matchId:string,suggestionType:SuggestionType)=>request<Suggestion>(`/matches/${matchId}/suggestions`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({suggestion_type:suggestionType})}),
  feedbackSuggestion:(suggestionId:string,body:{action:Exclude<SuggestionDecision,'pending'>;final_text?:string;reason?:string})=>request(`/suggestions/${suggestionId}/feedback`,{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(body)}),
  listConversations: () => request<{ items: Conversation[]; next_cursor: string | null }>('/copilot/conversations'),
  deleteConversation: (conversationId: string, expectedRevision: number) =>
    request<Conversation>(`/copilot/conversations/${conversationId}`, {
      method: 'DELETE',
      headers: { 'If-Match': String(expectedRevision) },
    }),
  createConversation: (analysis?: Analysis, focus?: { analysis_id?: string; match_id?: string; target_evidence_id?: string }) => {
    const context = analysis ? { ...focus, analysis_id: focus?.analysis_id ?? analysis.id, target_material_version_id: analysis.target_material_version_id } : { ...focus }
    const entrypoint = focus?.match_id ? 'match' : analysis ? 'analysis' : 'none'
    return request<Conversation>('/copilot/conversations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ entrypoint, context }) })
  },
  focusConversationSuggestion: (conversationId: string, expectedRevision: number, suggestion: Suggestion) =>
    request<Conversation>(`/copilot/conversations/${conversationId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', 'If-Match': String(expectedRevision) },
      body: JSON.stringify({
        focus_type: 'suggestion',
        focus_ref_id: suggestion.id,
        focus_snapshot: {
          suggestion_id: suggestion.id,
          suggestion_revision: suggestion.revision,
          analysis_id: suggestion.analysis_id,
          match_id: suggestion.match_id,
          requirement_id: suggestion.requirement_id,
          target_material_version_id: suggestion.target_material_version_id,
          target_locator: suggestion.target_locator_json ?? {},
          target_text_hash: suggestion.target_text_hash,
          preference_revision: suggestion.preference_revision,
          current_decision: suggestion.current_decision,
        },
      }),
    }),
  listConversationTurns: (conversationId: string) => request<{ items: ConversationTurn[]; next_cursor: number | null }>(`/copilot/conversations/${conversationId}/turns`),
  createConversationTurn: (conversationId: string, text: string, context: { analysis_id?: string; match_id?: string; target_evidence_id?: string; suggestion_id?: string } = {}) => request<TurnAccepted>(`/copilot/conversations/${conversationId}/turns`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() }, body: JSON.stringify({ content: [{ type: 'text', text }], client_context: context }) }),
  listMemoryProposals: (conversationId: string) => request<MemoryProposal[]>(`/copilot/conversations/${conversationId}/memory-proposals`),
  editMemoryProposal: (proposalId: string, expectedRevision: number, payload: Record<string, unknown>, rationale?: string) => request<MemoryProposal>(`/copilot/memory-proposals/${proposalId}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: expectedRevision, payload, rationale }) }),
  issueConfirmationGrant: (proposalId: string, expectedRevision: number) => request<{ grant_id: string; confirmation_token: string; payload_hash: string; expires_at: string }>(`/copilot/memory-proposals/${proposalId}/confirmation-grants`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: expectedRevision }) }),
  confirmMemoryProposal: (proposalId: string, expectedRevision: number, confirmationToken: string) => request<AgentRun>(`/copilot/memory-proposals/${proposalId}/confirm`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: expectedRevision, confirmation_token: confirmationToken }) }),
  ignoreMemoryProposal: (proposalId: string, expectedRevision: number) => request<AgentRun>(`/copilot/memory-proposals/${proposalId}/ignore`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: expectedRevision }) }),
  cancelMemoryProposal: (proposalId: string, expectedRevision: number) => request<AgentRun>(`/copilot/memory-proposals/${proposalId}/cancel`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: expectedRevision }) }),
  listSuggestionPlans: (conversationId: string) => request<SuggestionPlan[]>(`/copilot/conversations/${conversationId}/suggestion-plans`),
  getSuggestionPlan: (planId: string) => request<SuggestionPlan>(`/copilot/suggestion-plans/${planId}`),
  decideSuggestionPlanItem: (itemId: string, body: { action: 'accepted' | 'ignored' | 'disliked' | 'regenerate' | 'resolve_conflict'; expected_revision: number; note?: string }) => request<SuggestionPlan>(`/copilot/suggestion-plan-items/${itemId}/decisions`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() }, body: JSON.stringify(body) }),
  reviseSuggestionPlanPriorities: (planId: string, orderedItemIds: string[]) => request<SuggestionPlan>(`/copilot/suggestion-plans/${planId}/priority-revisions`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() }, body: JSON.stringify({ ordered_item_ids: orderedItemIds }) }),
  listResumeVersions: () => request<ResumeVersionSummary[]>('/copilot/resume-versions'),
  compareResumeVersions: (body: { left_material_version_id: string; right_material_version_id: string; analysis_id?: string }) => request<ResumeVersionComparison>('/copilot/resume-version-comparisons', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  getCopilotRun: (runId: string) => request<AgentRun>(`/copilot/runs/${runId}`),
  listCopilotRunSteps: (runId: string) => request<AgentStep[]>(`/copilot/runs/${runId}/steps`),
  listCopilotContextPackages: (runId: string) => request<ContextPackageSummary[]>(`/copilot/runs/${runId}/context-packages`),
  listCopilotGuardReports: (runId: string) => request<GuardReport[]>(`/copilot/runs/${runId}/guard-reports`),
  cancelCopilotRun: (runId: string) => request<AgentRun>(`/copilot/runs/${runId}/cancel`, { method: 'POST' }),
  retryCopilotRun: (runId: string) => request<AgentRun>(`/copilot/runs/${runId}/retry`, { method: 'POST' }),
}

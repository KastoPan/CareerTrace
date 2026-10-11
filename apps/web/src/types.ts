export type MaterialKind = 'resume' | 'project' | 'report' | 'personal_summary' | 'other'
export type EvidenceKind = 'paragraph' | 'bullet'
export type ReviewStatus = 'candidate' | 'confirmed' | 'edited_confirmed' | 'rejected'

export interface Material {
  id: string
  kind: MaterialKind
  display_name: string
  active_version_id: string | null
  status: string
  created_at: string
}

export interface ResourceDeletionResult {
  resource_type: 'material' | 'job_description'
  resource_id: string
  deleted_counts: Record<string, number>
  invalidated_fact_ids: string[]
  invalidated_conversation_ids: string[]
}

export interface Evidence {
  id: string
  material_version_id: string
  text: string
  kind: EvidenceKind
  locator_json: {
    source_format?: 'text' | 'markdown' | 'pdf' | 'docx'
    heading_path?: string[]
    block_index?: number
    page_number?: number
    page_block_index?: number
    paragraph_index?: number
    table_index?: number
    row_index?: number
    column_index?: number
  }
  enabled: boolean
  created_at: string
}

export interface CareerFact {
  id: string
  fact_type: string
  statement: string
  attributes_json: Record<string, unknown>
  review_status: ReviewStatus
  support_status: string
  source_type: string
  source_materials: Array<{
    material_id: string
    material_version_id: string
    display_name: string
    version_no: number
  }>
  extraction_confidence: 'low' | 'medium' | 'high' | null
  enabled: boolean
  revision: number
  created_at: string
  updated_at: string
}

export interface FactExtractionResponse {
  run: { id: string; status: string; model: string; input_tokens: number | null; output_tokens: number | null }
  candidates: CareerFact[]
}
export interface Job { id:string; display_name:string; company:string|null; location:string|null; active_version_id:string|null; created_at:string }
export interface JDVersion { id:string; job_description_id:string; version_no:number; raw_text:string }
export interface Requirement { id:string; statement:string; requirement_type:string; importance:string; capability_dimension:string; keywords:string[]; explicitness:string; locator_json:{blocks?:{text:string}[]}; user_status:string; revision:number }
export type MatchConclusion = 'fully_supported' | 'partially_supported' | 'evidence_gap' | 'needs_clarification'
export interface MatchSource { id: string; role: string; text: string }
export interface Match {
  id: string; analysis_id: string; requirement_id: string; requirement_statement: string; target_evidence_id: string | null; conclusion: MatchConclusion; sufficiency: string; reason: string
  expression_boundary_json: { allowed?: string[]; forbidden?: string[] }
  clarification_question: string | null; facts: MatchSource[]; evidence: MatchSource[]
}
export interface Analysis {
  id: string; jd_version_id: string; target_material_version_id: string; corpus_revision: number
  job_display_name: string | null; company: string | null; target_material_name: string | null
  policy_version: string; status: string; created_at: string; completed_at: string | null; matches: Match[]
}
export type SuggestionType = 'rewrite_project' | 'skill_positioning' | 'gap_action'
export type SuggestionDecision = 'pending' | 'accepted' | 'edited_accepted' | 'ignored' | 'disliked'
export interface Suggestion {
  id: string; analysis_id: string; requirement_id: string; match_id: string; target_material_version_id: string
  target_locator_json: Record<string, unknown> | null; target_text_hash: string | null; preference_revision: number | null; revision: number; guard_status: 'pass' | 'revise' | 'block' | 'stale' | null
  requested_changes_json: string[]; change_summary: string | null; supersedes_suggestion_id: string | null; stale_reasons: string[]
  suggestion_type: SuggestionType; original_text: string | null; proposed_text: string; rationale: string
  expression_boundary_snapshot_json: { allowed?: string[]; forbidden?: string[] }
  generation_status: string; current_decision: SuggestionDecision; created_at: string
}

export type ConversationStatus = 'active' | 'archived' | 'deleting'
export type ConversationFocusType = 'none' | 'resume_target' | 'analysis' | 'match' | 'suggestion'
export type AgentRunState = 'created' | 'routing' | 'planning' | 'retrieving' | 'executing' | 'validating' | 'awaiting_user' | 'responding' | 'completed' | 'failed' | 'cancelled'

export interface Conversation {
  id: string
  title: string
  status: ConversationStatus
  focus_type: ConversationFocusType
  focus_ref_id: string | null
  focus_snapshot_json: Record<string, unknown>
  revision: number
  created_at: string
  updated_at: string
  archived_at: string | null
}

export interface ConversationTurn {
  id: string
  conversation_id: string
  sequence_no: number
  role: 'user' | 'assistant' | 'system_notice'
  content_json: Array<{ type: 'text'; text: string }>
  delivery_status: 'queued' | 'streaming' | 'completed' | 'failed'
  reply_to_turn_id: string | null
  agent_run_id: string | null
  source_summary_json: Record<string, unknown>
  created_at: string
}

export interface AgentRun {
  id: string
  conversation_id: string
  trigger_turn_id: string
  retry_of_run_id: string | null
  intent: string | null
  state: AgentRunState
  goal_json: Record<string, unknown>
  plan_json: Record<string, unknown>
  current_step_key: string | null
  resume_target_step: string | null
  waiting_reason: string | null
  waiting_payload_schema_json: Record<string, unknown>
  budget_json: Record<string, unknown>
  usage_json: Record<string, unknown>
  attempt_count: number
  error_code: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface TurnAccepted {
  turn: ConversationTurn
  agent_run: AgentRun
  queue_position: number
}

export type MemoryProposalStatus = 'draft' | 'pending_confirmation' | 'confirmed' | 'edited_confirmed' | 'ignored' | 'expired' | 'cancelled'
export interface MemoryProposal {
  id: string
  conversation_id: string
  agent_run_id: string
  proposal_type: 'career_fact' | 'preference_rule'
  payload_json: Record<string, unknown>
  rationale: string
  source_turn_ids_json: string[]
  evidence_ids_json: string[]
  status: MemoryProposalStatus
  revision: number
  expires_at: string | null
  result_object_type: string | null
  result_object_id: string | null
  created_at: string
  decided_at: string | null
}

export interface SuggestionPlanRequirement {
  id: string
  match_id: string
  statement: string
  importance: string
}

export interface SuggestionPlanItem {
  id: string
  priority: number
  primary_match_id: string | null
  target_evidence_id: string | null
  target_locator_json: Record<string, unknown>
  target_text_hash: string
  target_text: string
  action: string
  character_budget: number | null
  dedupe_group: string | null
  conflict_status: string | null
  source_refs_json: Array<{ type: string; id: string }>
  status: string
  guard_status: 'pass' | 'revise' | 'block' | 'stale' | null
  error_code: string | null
  current_decision: 'pending' | 'accepted' | 'ignored' | 'disliked'
  decision_revision: number
  decision_note: string | null
  suggestion_id: string | null
  suggestion_text: string | null
  suggestion_rationale: string | null
  requirements: SuggestionPlanRequirement[]
}

export interface SuggestionPlan {
  id: string
  agent_run_id: string
  analysis_id: string
  target_material_version_id: string
  supersedes_plan_id: string | null
  target_content_hash: string
  corpus_revision: number
  preference_revision: number
  policy_version: string
  budget_json: Record<string, unknown>
  status: string
  stale_reasons: string[]
  created_at: string
  items: SuggestionPlanItem[]
}

export interface ResumeVersionSummary {
  id: string
  material_id: string
  display_name: string
  version_no: number
  content_hash: string
  is_active: boolean
  created_at: string
}

export interface ResumeVersionComparison {
  id: string
  left_material_version_id: string
  right_material_version_id: string
  analysis_id: string | null
  left_context_json: Record<string, unknown>
  right_context_json: Record<string, unknown>
  result_json: {
    added: string[]
    removed: string[]
    unchanged_count: number
    left_character_count: number
    right_character_count: number
    character_delta: number
  }
  created_at: string
}

export interface ToolCallSummary {
  id: string
  tool_name: string
  tool_version: string
  permission_level: string
  status: string
  side_effect_committed: boolean
  latency_ms: number | null
  error_code: string | null
  error_message: string | null
  retryable: boolean
}

export interface AgentStep {
  id: string
  agent_run_id: string
  step_key: string
  step_type: string
  attempt_no: number
  status: string
  plan_summary_json: { purpose?: string }
  output_summary_json: Record<string, unknown>
  started_at: string | null
  completed_at: string | null
  error_code: string | null
  tool_calls: ToolCallSummary[]
}

export interface ContextPackageSummary {
  id: string
  public_plan_summary: string | null
  fact_refs_json: Array<{ id: string; revision: number }>
  evidence_refs_json: Array<{ id: string; text_hash: string }>
  preference_refs_json: Array<{ id: string; revision: number; rule_text: string }>
  budget_json: Record<string, unknown>
  token_estimate: number
  stop_reason: string | null
}

export interface GuardClaim {
  id: string
  claim_text: string | null
  verdict: 'entailed' | 'partially_supported' | 'unsupported' | 'contradicted'
  reason_code: string | null
  safe_rewrite_constraint: string | null
  sources: Array<{ source_type: string; source_ref_id: string; role: string }>
}

export interface GuardReport {
  id: string
  overall_status: 'pass' | 'revise' | 'block' | 'stale'
  guard_version: string
  rewrite_attempt: number
  supersedes_report_id: string | null
  claims: GuardClaim[]
}

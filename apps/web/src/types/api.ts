export interface DocumentBlock {
  block_id: string
  page_number: number | null
  order: number
  block_type: 'heading' | 'paragraph' | 'bullet' | 'table_cell'
  text: string
  bbox: number[] | null
  section_path: string[]
}

export interface ParsedDocument {
  document_id: string
  file_name: string
  mime_type: string
  content_hash: string
  blocks: DocumentBlock[]
  parser_name: string
  parser_version: string
  warnings: string[]
}

export interface Resume {
  id: string
  file_name: string
  mime_type: string
  content_hash: string
  status: string
  warnings: string[]
  error_message: string | null
  created_at: string
}

export interface ResumeDetail extends Resume {
  parsed_document: ParsedDocument | null
}

export interface AgentRun {
  node_name: string
  attempt: number
  status: string
  model_name: string
  input_tokens: number | null
  output_tokens: number | null
  latency_ms: number | null
  error_message: string | null
  created_at: string
  completed_at: string | null
}

export interface Analysis {
  id: string
  resume_id: string
  status: string
  current_node: string | null
  review_retry_count: number
  error_message: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  runs: AgentRun[]
}

export interface SourceReference {
  source_block_ids: string[]
  evidence_text: string
  locator_label: string | null
}

export interface CapabilityAlignment {
  requirement_id: string
  requirement_statement: string
  status: string
  matched_capability_ids: string[]
  sources: SourceReference[]
  reason: string
  suggestion_type: string
  suggestion: string
  verification_question: string | null
  learning_direction: string | null
}

export interface AlignmentReport {
  executive_summary: string
  requirement_alignments: CapabilityAlignment[]
  covered_capabilities: string[]
  underexpressed_capabilities: string[]
  verification_items: string[]
  not_observed_requirements: string[]
  do_not_claim_items: string[]
  learning_recommendations: string[]
  review_summary: string | null
  report_status: 'pending_review' | 'passed' | 'degraded'
}

export interface ReviewIssue {
  issue_id: string
  issue_type: string
  severity: 'blocker' | 'major' | 'minor'
  target: string
  reason: string
  revision_instruction: string
}

export interface ReviewResult {
  verdict: 'pass' | 'revise'
  issues: ReviewIssue[]
  revision_instructions: string[]
  rubric_version: string
}

export interface AnalysisReport {
  task_id: string
  status: string
  report: AlignmentReport | null
  review: ReviewResult | null
  error_message: string | null
}


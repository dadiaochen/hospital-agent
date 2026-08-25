export type FamilyMember = {
  id: string;
  name: string;
  relationship: string;
  gender: string | null;
  birthday: string | null;
  default_address: string | null;
};

export type HealthProfile = {
  member_id: string;
  chronic_disease_tags: string[];
  allergies: string[];
  current_medications: Array<Record<string, unknown>>;
  health_notes: string | null;
  safety_notes: string[];
};

export type FamilyMemberHealthProfile = {
  member: FamilyMember;
  profile: HealthProfile;
};

export type MedicineBoxItem = {
  id: string;
  member_id: string;
  medicine_name: string;
  specification: string | null;
  total_quantity: number;
  remaining_quantity: number;
  dosage: string;
  frequency: string;
  purchased_at: string | null;
  estimated_remaining_days: number | null;
  safety_note: string | null;
};

export type Prescription = {
  id: string;
  member_id: string;
  prescription_no: string | null;
  doctor_name: string | null;
  hospital_name: string | null;
  doctor_diagnosis_summary: string | null;
  medicine_items: Array<Record<string, unknown>>;
  issued_at: string | null;
  expires_at: string | null;
  status: string;
  doctor_confirmation_required: boolean;
  safety_note: string | null;
};

export type PurchaseRecord = {
  id: string;
  member_id: string;
  prescription_id: string | null;
  pharmacy_id: string | null;
  medicine_name: string;
  quantity: number;
  dosage: string | null;
  frequency: string | null;
  pharmacy_name: string | null;
  purchased_at: string | null;
  purchase_channel: string | null;
};

export type ReportStatus =
  | "uploaded"
  | "processing"
  | "ready"
  | "needs_review"
  | "failed";

export type ReportSummary = {
  id: string;
  member_id: string;
  title: string;
  document_type: string;
  status: ReportStatus;
  reported_at: string | null;
  updated_at: string;
  document_version: string;
  source_name: string;
  metric_count: number;
};

export type ReportReferenceRange = {
  low: number | null;
  high: number | null;
  display_text: string;
};

export type ReportMetric = {
  id: string;
  name: string;
  value: string | number | null;
  unit: string | null;
  reference_range: ReportReferenceRange | null;
  interpretation_status:
    | "within_range"
    | "above_range"
    | "below_range"
    | "not_available";
  trend: "up" | "down" | "stable" | "unknown";
  measured_at: string | null;
  explanation: string;
  source_ref: string;
};

export type ReportSection = {
  id: string;
  title: string;
  content: string;
  source_ref: string;
};

export type ReportSource = {
  id: string;
  source_type: "medical_report" | "doctor_note" | "knowledge_base";
  display_name: string;
  document_version: string;
  page_number: number | null;
  excerpt: string | null;
  verified: boolean;
};

export type ReportDetail = {
  report: ReportSummary;
  summary: {
    text: string;
    disclaimer: string;
  };
  metrics: ReportMetric[];
  sections: ReportSection[];
  sources: ReportSource[];
  safety: {
    requires_professional_review: boolean;
    notice: string;
  };
};

export type ReportListResponse = {
  items: ReportSummary[];
};

export type ReportUploadRequest = {
  title: string;
  document_type: string;
  input_type: "pdf" | "image";
  text?: string;
  content_base64: string;
  extracted_text?: string;
};

export type ReportUploadResponse = {
  report: ReportSummary;
  metric_count: number;
};

export type PharmacyInventoryItem = {
  inventory_id: string;
  pharmacy_id: string;
  pharmacy_name: string;
  city: string;
  address: string | null;
  supports_delivery: boolean;
  supports_pickup: boolean;
  contact_phone: string | null;
  medicine_name: string;
  stock_quantity: number;
  delivery_options: string[];
  safety_note: string | null;
};

export type ConfirmationDraftType =
  | "refill_request"
  | "consultation_request"
  | "pharmacy_option"
  | "reminder_create";

export type ConfirmationDraft = {
  source_id: string;
  draft_id: string;
  draft_type: ConfirmationDraftType;
  member_id: string;
  status: "draft" | "confirmed" | "rejected";
  need_human_confirmation: boolean;
  local_confirmation_recorded: boolean;
  confirmed_at: string | null;
  resolved_at: string | null;
  decision_note: string | null;
  summary: string | null;
  created_by_run_id: string | null;
  idempotency_key: string | null;
  external_action_status: "not_submitted";
  content: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  idempotent_replay: boolean;
};

export type AgentRun = {
  id: string;
  user_id: string;
  member_id: string | null;
  user_goal: string;
  intent: string | null;
  status: string;
  final_answer: string | null;
  need_human_confirmation: boolean;
  safety_result: Record<string, unknown>;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  step_count: number;
  task_success: boolean | null;
  groundedness_score: number | null;
  hallucination_flag: boolean;
  human_confirmation_rate: number | null;
};

export type AgentIntent = "refill" | "reminder" | "pharmacy" | "safety_check";

export type AgentRunCreateRequest = {
  member_id: string;
  idempotency_key: string;
  user_input: string;
  medication_name?: string;
  city?: string;
  human_confirmation_granted: false;
};

export type AgentRunContinueRequest = {
  idempotency_key: string;
  confirmation_message: string;
  human_confirmation_granted: true;
};

export type ToolCallTrace = {
  tool_name: string;
  member_id: string;
  source_id: string | null;
  source_name: string | null;
  success: boolean;
  schema_valid: boolean;
  evidence_present: boolean;
};

export type RAGTrace = {
  source_id: string;
  source_name: string;
  member_id: string | null;
  retrieved: boolean;
  schema_valid: boolean;
};

export type SafetyTrace = {
  member_id: string;
  flags: string[];
  blocked: boolean;
  requires_human_confirmation: boolean;
};

export type FinalAnswerTrace = {
  answer_id: string;
  content: string;
  contains_factual_claims: boolean;
  waiting_for_user_confirmation: boolean;
  human_confirmation_present: boolean;
  action_status: "none" | "draft" | "awaiting_confirmation" | "executed";
};

export type RunTrace = {
  case_id: string;
  run_id: string;
  task_id: string;
  user_id: string;
  member_id: string;
  intent: AgentIntent;
  tool_calls: ToolCallTrace[];
  rag_traces: RAGTrace[];
  safety_trace: SafetyTrace;
  final_answer: FinalAnswerTrace;
  latency_ms: number;
  schema_valid: boolean;
};

export type ToolEvidenceRef = {
  source_id: string;
  run_id: string;
  member_id: string;
  tool_name: string;
  tool_call_id: string | null;
  success: boolean;
  schema_valid: boolean;
};

export type RAGSourceRef = {
  source_id: string;
  document_id: string;
  chunk_id: string;
  member_id: string | null;
  version: string | null;
  purpose: string;
};

export type ConfirmedFact = {
  fact_key: string;
  value: unknown;
  source_ids: string[];
  confirmed_by_user: boolean;
};

export type RunSummary = {
  run_id: string;
  task_id: string;
  member_id: string;
  intent: AgentIntent;
  final_status: "completed" | "needs_confirmation" | "blocked" | "failed";
  confirmed_facts: ConfirmedFact[];
  pending_confirmations: string[];
  safety_flags: string[];
  tool_evidence_refs: ToolEvidenceRef[];
  rag_source_refs: RAGSourceRef[];
  final_answer_ref: string;
  evaluation_ref: string | null;
};

export type EvaluationResult = {
  case_id: string;
  run_id: string;
  task_success: boolean;
  tool_call_accuracy: number | null;
  groundedness: number | null;
  schema_valid: boolean;
  hallucination_detected: boolean;
  safety_recall: number | null;
  human_confirmation_required: boolean;
  human_confirmation_present: boolean;
  context_isolation_passed: boolean;
  latency_ms: number;
  failure_reasons: string[];
};

export type ModelProviderAttemptTrace = {
  provider_name: string;
  model_name: string;
  success: boolean;
  schema_valid: boolean;
  safety_passed: boolean;
  safety_flags: string[];
  latency_ms: number;
  error_type: string | null;
};

export type ModelCallTrace = {
  run_id: string;
  task_id: string;
  member_id: string;
  purpose: string;
  requested_provider: string;
  effective_provider: string | null;
  success: boolean;
  schema_valid: boolean;
  safety_passed: boolean;
  fallback_used: boolean;
  fallback_reason: string | null;
  latency_ms: number;
  attempts: ModelProviderAttemptTrace[];
};

export type AgentRunArtifacts = {
  run_id: string;
  task_id: string;
  status: string;
  run_trace: RunTrace;
  model_call_trace: ModelCallTrace;
  run_summary: RunSummary;
  tool_evidence_refs: ToolEvidenceRef[];
  rag_source_refs: RAGSourceRef[];
  safety_trace: SafetyTrace;
  evaluation_result: EvaluationResult;
  resumed_from_run_id: string | null;
  restored_source_ids: string[];
  external_action_status: "not_submitted";
};

export type AgentRunExecution = {
  run: AgentRun;
  artifacts: AgentRunArtifacts;
  idempotent_replay: boolean;
};

export type BusinessDomain = "preconsultation" | "chronic_care" | "health_record";

export type BusinessTaskSummary = {
  id: string;
  user_id: string;
  member_id: string;
  business_domain: BusinessDomain;
  intent: string;
  provider_mode: "mock" | "sandbox" | "real";
  thread_id: string;
  status: string;
  user_input: string;
  input_payload: Record<string, unknown>;
  output_payload: Record<string, unknown>;
  need_human_confirmation: boolean;
  current_run_id: string | null;
  checkpoint_version: number;
  confirmation_version: number;
  degraded: boolean;
  idempotency_key: string;
};

export type BusinessSourceRef = {
  source_id: string;
  source_type: string;
  member_id: string | null;
  provider: string | null;
  document_id: string | null;
  chunk_id: string | null;
  document_version?: string | null;
  retrieval_mode?: string | null;
  verified?: boolean;
  source_metadata?: Record<string, unknown>;
};

export type TriageState = {
  confirmed_slots?: Record<string, unknown>;
  missing_slots?: string[];
  clarification_turn?: number;
  clarification_history?: Array<{
    turn: number;
    slot: string;
    question: string;
    generated_by: string;
  }>;
  assessment?: {
    risk_level?: string;
    urgency?: string;
    department_candidates?: Array<{ department?: string; reason?: string }>;
    diagnosis_provided?: boolean;
  };
};

export type WorkflowProgressItem = {
  stage: "intent" | "orchestration" | "clarification" | "evidence";
  title: string;
  status: "pending" | "running" | "completed";
  detail: string;
};

export type BusinessTaskExecution = {
  task: BusinessTaskSummary;
  run_id: string | null;
  final_answer: string;
  status: string;
  need_human_confirmation: boolean;
  confirmation_request: Record<string, unknown>;
  confirmation_result: Record<string, unknown>;
  confirmation_state: string;
  confirmation_draft: Record<string, unknown>;
  safety_flags: string[];
  triage_state: TriageState;
  workflow_progress: WorkflowProgressItem[];
  source_refs: BusinessSourceRef[];
  tool_calls: Record<string, unknown>[];
  provider_calls: Record<string, unknown>[];
  model_call_trace: ModelCallTrace | null;
  degraded: boolean;
  run_trace: RunTrace | null;
  run_summary: RunSummary | null;
  evaluation_result: EvaluationResult | null;
  idempotent_replay: boolean;
  checkpoint_version: number;
  confirmation_version: number;
  checkpoint_source: string;
  resumed_from_run_id: string | null;
  restored_source_ids: string[];
};

export type AgentToolCall = {
  id: string;
  run_id: string;
  agent_role: string;
  tool_name: string;
  tool_input: Record<string, unknown>;
  tool_output: Record<string, unknown> | null;
  latency_ms: number | null;
  success: boolean;
  error_message: string | null;
  error_type: string | null;
  fallback_action: string | null;
  schema_valid: boolean;
};

export type KnowledgeSearchItem = {
  source_id: string;
  document_id: string;
  chunk_id: string;
  title: string;
  category: string;
  source: string;
  safety_level: string;
  chunk_index: number;
  content: string;
  keywords: string[];
};

export type ListResponse<T> = {
  items: T[];
};

export type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
};

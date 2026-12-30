export interface Decision {
  eligible?: boolean
  action?: string
  refundAmount?: number
  reason?: string
  confidence?: number
  needHuman?: boolean
}

export interface Quote {
  booking_amount?: number
  hours_until_start?: number
  fee_amount?: number
  refund_amount?: number
  refundable?: boolean
  refund_reason?: string
  reschedulable?: boolean
  reschedule_reason?: string
  error?: string
}

export interface Usage {
  tools?: Record<string, number>
  llm?: Record<string, number>
}

export interface Task {
  id: string
  booking_id: string
  user_id: string
  request_type: string
  reason: string
  status: string
  decision: Decision | null
  risk_reason: string | null
  approval_id: string | null
  trace_id: string
  target_session_id?: string | null
  quote?: Quote | null
  model_decision?: Decision | null
  flags?: string[]
  usage?: Usage | null
  execution?: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export interface TaskList {
  items: Task[]
  total: number
  page: number
  page_size: number
}

export interface Approval {
  id: string
  task_id: string
  booking_id: string
  user_id: string
  request_type: string
  reason: string
  action: string
  status: string
  payload: Decision | null
  override: Decision | null
  risk_reason?: string | null
  flags?: string[]
  quote?: Quote | null
  expires_at?: string | null
  decided_by: string | null
  created_at: string
  decided_at: string | null
}

export interface ApprovalList {
  items: Approval[]
  total: number
  page: number
  page_size: number
}

export interface AuditEntry {
  from_status: string | null
  to_status: string
  actor_type: string
  actor_id: string
  detail: string
  created_at: string
}

export interface TaskEvent {
  id: number
  event_type: string
  payload: Record<string, unknown>
  created_at: string
}

export interface SourceRef {
  doc_id: string
  title: string
}

export interface AskResult {
  question: string
  answer: string
  sources: SourceRef[]
  degraded: boolean
  degradation_reason: string
  retrieval_ms: number
  llm_ms: number
  citations: number[]
  invalid_citations: number[]
  citation_valid: boolean
  evidence?: Record<string, unknown>
}
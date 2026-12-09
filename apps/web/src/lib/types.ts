export interface ChatRequest {
  message: string;
  message_id?: string | null;
  conversation_id?: string | null;
  business_id?: string | null;
  image_data?: string | null;
}

export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired";
export type RiskLevel = "low" | "medium" | "moderate" | "high" | "critical";
export type UserRole = "OWNER" | "ADMIN" | "MANAGER" | "MEMBER" | "VIEWER" | "PUBLIC";

export interface TenantSummary {
  id: string;
  name: string;
  domain: string | null;
  role: UserRole;
}

export interface CurrentUser {
  id: string;
  email: string | null;
  full_name: string;
  role: UserRole;
  active_tenant_id: string;
  tenants: TenantSummary[];
}

export interface BillingUsage {
  plan: string;
  period_start: string;
  tokens_used: number;
  monthly_token_limit: number;
  tokens_remaining: number;
}

export interface SubscriptionPlan {
  id: string;
  name: string;
  description: string | null;
  price_cents: number;
  currency: string;
  billing_interval: "month" | "year";
  features: string[];
  stripe_price_id: string | null;
  is_active: boolean;
}

export interface ModelStatus {
  active_provider: string | null;
  active_model: string | null;
  configured_primary: {
    provider: string;
    model: string;
  } | null;
  fallback_count: number;
  last_fallback_provider: string | null;
  last_fallback_model: string | null;
  last_fallback_from_model: string | null;
}

export interface ManagedUser {
  id: string;
  email: string | null;
  full_name: string;
  role: UserRole;
  tenants: TenantSummary[];
  is_active: boolean;
}

export interface InviteUserRequest {
  email: string;
  role: Exclude<UserRole, "OWNER">;
  tenant_id: string;
}

export interface InvitedUserCredentials {
  user_id: string;
  email: string;
  role: Exclude<UserRole, "OWNER">;
  tenant_id: string;
  temporary_password: string | null;
}

export interface ExecutionTrace {
  id: string;
  conversation_id: string | null;
  requested_by_id: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  llm_calls: Array<Record<string, unknown>>;
  tool_calls: Array<Record<string, unknown>>;
  reasoning_steps: Array<Record<string, unknown>>;
  final_outcome: string | null;
  error_message: string | null;
  created_at: string;
}

export interface ApprovalRead {
  id: string;
  conversation_id: string;
  requested_by_id: string;
  decided_by_id: string | null;
  action_type: string;
  payload: Record<string, unknown>;
  status: ApprovalStatus;
  decision_reason: string | null;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalDecisionRequest {
  decision: "approved" | "rejected";
  reason?: string | null;
}

export interface MonitorOverview {
  monitor_enabled: boolean;
  can_toggle: boolean;
  last_cycle_at: string | null;
  erp: {
    source: string;
    revenue: number | null;
    patient_count: number;
    staff_present: number;
    staff_total: number;
  };
  inbox: { source: string; unread_count: number };
  calendar: { source: string; today_count: number };
  whatsapp_pending: number;
}

export interface MonitorNotification {
  id: string;
  category: string;
  severity: string;
  title: string;
  message: string;
  details: Record<string, unknown>;
  read_at: string | null;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  imageData?: string;
}

export interface ChatHistoryItem {
  conversation_id: string;
  thread_id: string;
  title: string;
  created_at: string;
}

export interface ChatHistoryResponse {
  conversation_id: string;
  thread_id: string;
  messages: ChatMessage[];
  artifacts: ChatArtifact[];
}

export interface ChatArtifact {
  filename: string;
  mime_type: string;
  file_type?: string;
  data_base64?: string;
  file_url?: string;
}

export interface ChatInterrupt {
  approvalId: string;
  action: string;
  payload: Record<string, unknown>;
}

export interface MemoryResult {
  id: string;
  business_id: string | null;
  content: string;
  metadata: Record<string, unknown>;
  created_at: string;
  score: number;
}

export interface MemoryUploadResponse {
  stored_count: number;
  memory_ids: string[];
}

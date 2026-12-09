import type {
  ApprovalDecisionRequest,
  ApprovalRead,
  MemoryResult,
  MemoryUploadResponse,
  CurrentUser,
  InviteUserRequest,
  InvitedUserCredentials,
  ExecutionTrace,
  ManagedUser,
  TenantSummary,
  ChatHistoryItem,
  ChatHistoryResponse,
  MonitorOverview,
  MonitorNotification,
  BillingUsage,
  SubscriptionPlan,
  ModelStatus,
} from "@/lib/types";

const API_BASE_URL = "/api/v1";

function headers(): HeadersInit {
  return {
    Accept: "application/json",
    "Content-Type": "application/json",
  };
}

export async function apiFetch(
  input: RequestInfo | URL,
  init: RequestInit = {},
  redirectOnUnauthorized = true,
  includeTenant = true,
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(input, {
      ...init,
      headers: requestHeaders(init.headers, includeTenant),
      credentials: "include",
    });
  } catch (reason: unknown) {
    if (reason instanceof TypeError) {
      throw new Error(
        `Could not reach the Bhairav API through the frontend proxy at ${API_BASE_URL}. Check that the API is running. Browser error: ${reason.message}`,
        { cause: reason },
      );
    }
    throw reason;
  }
  if (
    response.status === 401 &&
    redirectOnUnauthorized &&
    typeof window !== "undefined" &&
    !String(input).includes("/erp/") &&
    !window.location.pathname.startsWith("/login") &&
    !window.location.pathname.startsWith("/setup")
  ) {
    window.location.assign("/login");
  }
  return response;
}

function requestHeaders(initial?: HeadersInit, includeTenant = true): Headers {
  const result = new Headers(initial);
  if (includeTenant && typeof window !== "undefined") {
    const tenantId = window.sessionStorage.getItem("bhairav.activeTenant");
    if (tenantId) result.set("X-Tenant-ID", tenantId);
  }
  return result;
}

export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  return apiFetch(`${API_BASE_URL}/auth${path}`, init, false);
}

export async function initializeOwner(
  masterPassword: string,
  voicePassphrase: string,
  voiceAudio: Blob,
): Promise<void> {
  const formData = new FormData();
  formData.append("password", masterPassword);
  formData.append("passphrase", voicePassphrase);
  formData.append("voice_sample", voiceAudio, "voice.wav");

  const response = await authFetch("/setup", {
    method: "POST",
    body: formData,
  });
  if (!response.ok) throw new Error(await readError(response));
}

export interface OwnerProfile {
  email: string | null;
  username: string | null;
}

export interface PublicAccountProfile {
  email: string | null;
  username: string | null;
  full_name: string;
  phone_number: string | null;
}

function isPublicAccountProfile(value: unknown): value is PublicAccountProfile {
  return (
    typeof value === "object" &&
    value !== null &&
    "email" in value &&
    (typeof value.email === "string" || value.email === null) &&
    "username" in value &&
    (typeof value.username === "string" || value.username === null) &&
    "full_name" in value &&
    typeof value.full_name === "string" &&
    "phone_number" in value &&
    (typeof value.phone_number === "string" || value.phone_number === null)
  );
}

export async function fetchPublicAccountProfile(): Promise<PublicAccountProfile> {
  const response = await authFetch("/public/profile", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!isPublicAccountProfile(result)) {
    throw new Error("The public account profile API returned an unexpected response.");
  }
  return result;
}

export async function updatePublicAccountProfile(
  profile: Pick<PublicAccountProfile, "email" | "username" | "full_name">,
): Promise<PublicAccountProfile> {
  const response = await authFetch("/public/profile", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify(profile),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!isPublicAccountProfile(result)) {
    throw new Error("The public account profile API returned an unexpected response.");
  }
  return result;
}

export async function updatePublicAccountPassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  const response = await authFetch("/public/password", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
  if (!response.ok) throw new Error(await readError(response));
}

export interface OwnerPasskey {
  id: string;
  device_name: string;
}

export interface OwnerManagedUser {
  user_id: string;
  email: string | null;
  phone_number: string | null;
  username: string | null;
  full_name: string;
  signup_method: string;
  created_at: string;
  is_active: boolean;
}

export interface OwnerManagedUsersResponse {
  users: OwnerManagedUser[];
  require_phone_otp: boolean;
}

function isOwnerPasskey(value: unknown): value is OwnerPasskey {
  return (
    typeof value === "object" &&
    value !== null &&
    "id" in value &&
    typeof value.id === "string" &&
    "device_name" in value &&
    typeof value.device_name === "string"
  );
}

export async function fetchOwnerProfile(): Promise<OwnerProfile> {
  const response = await apiFetch("/api/v1/owner/profile", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("email" in result) ||
    (typeof result.email !== "string" && result.email !== null) ||
    !("username" in result) ||
    (result.username !== null && typeof result.username !== "string")
  ) {
    throw new Error("The owner profile API returned an unexpected response.");
  }
  return { email: result.email, username: result.username };
}

export async function updateOwnerProfile(
  profile: OwnerProfile,
): Promise<OwnerProfile> {
  const response = await apiFetch("/api/v1/owner/profile", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify(profile),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("email" in result) ||
    typeof result.email !== "string" ||
    !("username" in result) ||
    (result.username !== null && typeof result.username !== "string")
  ) {
    throw new Error("The owner profile API returned an unexpected response.");
  }
  return { email: result.email, username: result.username };
}

export async function updateOwnerPassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  const response = await apiFetch("/api/v1/owner/password", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({
      current_password: currentPassword,
      new_password: newPassword,
    }),
  });
  if (!response.ok) throw new Error(await readError(response));
}

export async function listOwnerPasskeys(): Promise<OwnerPasskey[]> {
  const response = await authFetch("/webauthn/credentials", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!Array.isArray(result) || !result.every(isOwnerPasskey)) {
    throw new Error("The passkey API returned an unexpected response.");
  }
  return result;
}

export async function deleteOwnerPasskey(credentialId: string): Promise<void> {
  const response = await authFetch(`/webauthn/credentials/${encodeURIComponent(credentialId)}`, {
    method: "DELETE",
  });
  if (!response.ok) throw new Error(await readError(response));
}

export interface OwnerVoiceAccessStatus {
  registered: boolean;
  enabled: boolean;
  revision: number;
}

export interface OwnerVoiceAccessPermit {
  verified: boolean;
  permit: string;
  expires_in: number;
  revision: number;
}

export async function fetchOwnerVoiceAccessStatus(): Promise<OwnerVoiceAccessStatus> {
  const response = await authFetch("/owner/voice-access/status", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("registered" in result) ||
    typeof result.registered !== "boolean" ||
    !("enabled" in result) ||
    typeof result.enabled !== "boolean" ||
    !("revision" in result) ||
    typeof result.revision !== "number"
  ) {
    throw new Error("The voice-access status API returned an unexpected response.");
  }
  return result as OwnerVoiceAccessStatus;
}

export async function enrollOwnerVoiceAccess(
  sentence: string,
  confirmation: string,
): Promise<OwnerVoiceAccessStatus> {
  const response = await authFetch("/owner/voice-access/enroll", {
    method: "POST",
    body: JSON.stringify({ sentence, confirmation }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("registered" in result) ||
    typeof result.registered !== "boolean" ||
    !("enabled" in result) ||
    typeof result.enabled !== "boolean" ||
    !("revision" in result) ||
    typeof result.revision !== "number"
  ) {
    throw new Error("The voice-access enrollment API returned an unexpected response.");
  }
  return result as OwnerVoiceAccessStatus;
}

export async function verifyOwnerVoiceAccess(sentence: string): Promise<OwnerVoiceAccessPermit> {
  const response = await authFetch("/owner/voice-access/verify", {
    method: "POST",
    body: JSON.stringify({ sentence }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("verified" in result) ||
    typeof result.verified !== "boolean" ||
    !("permit" in result) ||
    typeof result.permit !== "string" ||
    !("expires_in" in result) ||
    typeof result.expires_in !== "number" ||
    !("revision" in result) ||
    typeof result.revision !== "number"
  ) {
    throw new Error("The voice-access verification API returned an unexpected response.");
  }
  return result as OwnerVoiceAccessPermit;
}

export async function revokeOwnerVoiceAccess(): Promise<void> {
  const response = await authFetch("/owner/voice-access", { method: "DELETE" });
  if (!response.ok) throw new Error(await readError(response));
}

function isOwnerManagedUser(value: unknown): value is OwnerManagedUsersResponse["users"][number] {
  if (typeof value !== "object" || value === null) return false;
  return (
    "user_id" in value &&
    typeof value.user_id === "string" &&
    "email" in value &&
    (typeof value.email === "string" || value.email === null) &&
    "phone_number" in value &&
    (typeof value.phone_number === "string" || value.phone_number === null) &&
    "username" in value &&
    (typeof value.username === "string" || value.username === null) &&
    "full_name" in value &&
    typeof value.full_name === "string" &&
    "signup_method" in value &&
    typeof value.signup_method === "string" &&
    "created_at" in value &&
    typeof value.created_at === "string" &&
    "is_active" in value &&
    typeof value.is_active === "boolean"
  );
}

export async function fetchOwnerManagedUsers(): Promise<OwnerManagedUsersResponse> {
  const response = await apiFetch("/api/v1/owner/users", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("users" in result) ||
    !Array.isArray(result.users) ||
    !result.users.every(isOwnerManagedUser) ||
    !("require_phone_otp" in result) ||
    typeof result.require_phone_otp !== "boolean"
  ) {
    throw new Error("The owner users API returned an unexpected response.");
  }
  return { users: result.users, require_phone_otp: result.require_phone_otp };
}

export async function setOwnerPhoneOtpRequired(
  requirePhoneOtp: boolean,
): Promise<void> {
  const response = await apiFetch("/api/v1/owner/phone-otp", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({ require_phone_otp: requirePhoneOtp }),
  });
  if (!response.ok) throw new Error(await readError(response));
}

export async function fetchPhoneAuthConfig(): Promise<{ require_phone_otp: boolean }> {
  const response = await authFetch("/phone/config", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const value: unknown = await response.json();
  if (
    typeof value !== "object" ||
    value === null ||
    !("require_phone_otp" in value) ||
    typeof value.require_phone_otp !== "boolean"
  ) {
    throw new Error("The phone signup configuration response was invalid.");
  }
  return { require_phone_otp: value.require_phone_otp };
}

export async function uploadBrandAsset(
  kind: "logo" | "favicon",
  file: File,
): Promise<string> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await apiFetch(`/api/v1/branding/owner/assets/${kind}`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("url" in result) ||
    typeof result.url !== "string"
  ) {
    throw new Error("The branding asset upload returned an invalid response.");
  }
  return result.url;
}

export async function transcribeVoice(audio: Blob, anonymous = false): Promise<string> {
  const body = new FormData();
  body.append("audio_file", audio, "voice.wav");
  const response = anonymous
    ? await apiFetch("/api/v1/public/chat/transcribe", { method: "POST", body }, false, false)
    : await authFetch("/voice/transcribe", { method: "POST", body });
  if (!response.ok) throw new Error(await readError(response));

  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("text" in result) ||
    typeof result.text !== "string"
  ) {
    throw new Error("The voice transcription API returned an unexpected response.");
  }
  return result.text;
}

export interface BrandingSettings {
  agent_name: string;
  creator_name: string;
  agent_description: string;
  primary_color: string;
  background_color: string;
  accent_color: string;
  promo_content: string | null;
  promo_target_url: string | null;
  promo_video_url: string | null;
  promo_is_active: boolean;
  logo_url: string | null;
  favicon_url: string | null;
  allow_public_paid_models: boolean;
  require_phone_otp: boolean;
  show_public_orb: boolean;
  allow_public_voice: boolean;
  voice_presence_enabled: boolean;
  voice_spoken_responses: boolean;
  voice_barge_in: boolean;
  voice_wake_sensitivity: number;
  updated_at: string;
}

export interface AvailableChatModel {
  id: string;
  provider: string;
  model: string;
}

export interface OwnerModelConfig {
  public_model: string | null;
  owner_model: string | null;
  use_public_default: boolean;
  use_owner_default: boolean;
  model_source: "CLOUD" | "LOCAL";
  enable_pii_masking: boolean;
  available_models: AvailableChatModel[];
}

export async function fetchOwnerModelConfig(): Promise<OwnerModelConfig> {
  const response = await apiFetch("/api/v1/owner/settings/models", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as OwnerModelConfig;
}

export async function updateOwnerModelConfig(
  config: OwnerModelConfig,
): Promise<OwnerModelConfig> {
  const response = await apiFetch("/api/v1/owner/settings/models", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({
      public_model: config.public_model,
      owner_model: config.owner_model,
      use_public_default: config.use_public_default,
      use_owner_default: config.use_owner_default,
      model_source: config.model_source,
      enable_pii_masking: config.enable_pii_masking,
    }),
  });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as OwnerModelConfig;
}

export interface PublicBranding {
  agent_name: string;
  creator_name: string;
  agent_description: string;
  primary_color: string;
  background_color: string;
  accent_color: string;
  logo_url: string | null;
  favicon_url: string | null;
  allow_public_paid_models: boolean;
  require_phone_otp: boolean;
  show_public_orb: boolean;
  allow_public_voice: boolean;
}

export async function fetchOwnerBranding(): Promise<BrandingSettings> {
  const response = await apiFetch("/api/v1/branding/owner", { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as BrandingSettings;
}

export async function updateOwnerBranding(
  settings: Omit<BrandingSettings, "updated_at">,
): Promise<BrandingSettings> {
  const response = await apiFetch("/api/v1/branding/owner", {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify(settings),
  });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as BrandingSettings;
}

export async function fetchPublicBranding(): Promise<PublicBranding> {
  const response = await apiFetch("/api/v1/branding/public", { cache: "no-store" }, false, false);
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as PublicBranding;
}

export async function extractPublicDocument(
  file: File,
): Promise<{ filename: string; text: string }> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await apiFetch(
    "/api/v1/public/chat/documents",
    { method: "POST", body: formData },
    false,
    false,
  );
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("filename" in result) ||
    typeof result.filename !== "string" ||
    !("text" in result) ||
    typeof result.text !== "string"
  ) {
    throw new Error("The document extraction API returned an unexpected response.");
  }
  return { filename: result.filename, text: result.text };
}

export interface SharedMessage {
  role: "user" | "assistant";
  content: string;
}

export interface SharedConversation {
  id: string;
  messages: SharedMessage[];
  created_at: string;
}

export async function createSharedConversation(
  messages: SharedMessage[],
): Promise<string> {
  const response = await apiFetch(
    "/api/v1/public/chat/shared",
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ messages }),
    },
    false,
    false,
  );
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("id" in result) ||
    typeof result.id !== "string"
  ) {
    throw new Error("The share service returned an unexpected response.");
  }
  return result.id;
}

export async function fetchSharedConversation(
  id: string,
): Promise<SharedConversation> {
  const response = await apiFetch(
    `/api/v1/public/chat/shared/${encodeURIComponent(id)}`,
    { cache: "no-store" },
    false,
    false,
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as SharedConversation;
}

export async function synthesizeSpeech(text: string): Promise<Blob> {
  const response = await apiFetch("/api/v1/tts/speak", {
    method: "POST",
    headers: { ...headers(), Accept: "audio/mpeg" },
    body: JSON.stringify({ text }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const contentType = response.headers.get("content-type")?.split(";")[0].trim();
  if (contentType !== "audio/mpeg") {
    throw new Error("The speech synthesis API did not return an audio/mpeg response.");
  }
  return response.blob();
}

export async function fetchCurrentUser(): Promise<CurrentUser> {
  const response = await apiFetch(
    `${API_BASE_URL}/auth/me`,
    { cache: "no-store" },
    true,
    false,
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as CurrentUser;
}

export async function fetchBillingUsage(): Promise<BillingUsage> {
  const response = await apiFetch(`${API_BASE_URL}/billing/usage`, { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as BillingUsage;
}

export async function fetchSubscriptionPlans(): Promise<SubscriptionPlan[]> {
  const response = await apiFetch(`${API_BASE_URL}/billing/plans`, { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!Array.isArray(result)) throw new Error("The billing service returned invalid plans.");
  return result as SubscriptionPlan[];
}

export async function fetchOwnerSubscriptionPlans(): Promise<SubscriptionPlan[]> {
  const response = await apiFetch(
    `${API_BASE_URL}/owner/settings/billing/plans`,
    { cache: "no-store" },
  );
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!Array.isArray(result)) throw new Error("The billing service returned invalid plans.");
  return result as SubscriptionPlan[];
}

export async function saveOwnerSubscriptionPlan(
  plan: Omit<SubscriptionPlan, "id">,
  planId?: string,
): Promise<SubscriptionPlan> {
  const response = await apiFetch(
    `${API_BASE_URL}/owner/settings/billing/plans${planId ? `/${encodeURIComponent(planId)}` : ""}`,
    {
      method: planId ? "PUT" : "POST",
      headers: headers(),
      body: JSON.stringify(plan),
    },
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as SubscriptionPlan;
}

export async function deactivateOwnerSubscriptionPlan(planId: string): Promise<void> {
  const response = await apiFetch(
    `${API_BASE_URL}/owner/settings/billing/plans/${encodeURIComponent(planId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw new Error(await readError(response));
}

export async function createPlanCheckout(planId: string): Promise<string> {
  const response = await apiFetch(`${API_BASE_URL}/billing/checkout/${encodeURIComponent(planId)}`, {
    method: "POST",
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("checkout_url" in result) ||
    typeof result.checkout_url !== "string" ||
    !result.checkout_url.startsWith("https://checkout.stripe.com/")
  ) {
    throw new Error("The billing service returned an invalid checkout URL.");
  }
  return result.checkout_url;
}

export type FeedbackRating = "positive" | "negative" | "edited";

export async function submitChatFeedback(values: {
  conversationId: string;
  prompt: string;
  response: string;
  rating: FeedbackRating;
  editedResponse?: string;
}): Promise<void> {
  const response = await apiFetch(`${API_BASE_URL}/feedback`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      conversation_id: values.conversationId,
      prompt: values.prompt,
      response: values.response,
      rating: values.rating,
      ...(values.editedResponse ? { edited_response: values.editedResponse } : {}),
    }),
  });
  if (!response.ok) throw new Error(await readError(response));
}

export async function fetchModelStatus(): Promise<ModelStatus | null> {
  const response = await apiFetch(
    `${API_BASE_URL}/models/status`,
    { cache: "no-store" },
    false,
    false,
  );
  if (response.status === 401 || response.status === 403) return null;
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as ModelStatus;
}

export async function fetchTenants(): Promise<TenantSummary[]> {
  const response = await apiFetch(
    `${API_BASE_URL}/auth/tenants`,
    { cache: "no-store" },
    true,
    false,
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as TenantSummary[];
}

export async function createTenant(
  name: string,
  domain?: string,
): Promise<TenantSummary> {
  const response = await apiFetch(`${API_BASE_URL}/auth/tenants`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ name, domain: domain?.trim() || null }),
  });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as TenantSummary;
}

export async function selectTenant(tenantId: string): Promise<TenantSummary> {
  const response = await apiFetch(`${API_BASE_URL}/auth/tenants/select`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ tenant_id: tenantId }),
  }, true, false);
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as TenantSummary;
}

export async function resolveActiveTenantId(): Promise<string> {
  if (typeof window === "undefined") {
    throw new Error("Tenant selection is only available in the browser.");
  }

  const user = await fetchCurrentUser();
  const storedTenantId = window.sessionStorage.getItem("bhairav.activeTenant");
  const tenantId = user.tenants.some((tenant) => tenant.id === storedTenantId)
    ? storedTenantId
    : user.active_tenant_id;
  if (!tenantId || !user.tenants.some((tenant) => tenant.id === tenantId)) {
    throw new Error("Your account has no available tenant. Ask an administrator for access.");
  }

  if (tenantId !== user.active_tenant_id) await selectTenant(tenantId);
  window.sessionStorage.setItem("bhairav.activeTenant", tenantId);
  if (tenantId !== storedTenantId || tenantId !== user.active_tenant_id) {
    window.dispatchEvent(new Event("tenant-changed"));
  }
  return tenantId;
}

export async function fetchManagedUsers(): Promise<ManagedUser[]> {
  const response = await apiFetch(`${API_BASE_URL}/auth/users`, { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as ManagedUser[];
}

export async function inviteUser(
  body: InviteUserRequest,
): Promise<InvitedUserCredentials> {
  const response = await apiFetch(`${API_BASE_URL}/auth/users/invite`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as InvitedUserCredentials;
}

export async function updateManagedUserRole(
  userId: string,
  role: Exclude<CurrentUser["role"], "OWNER">,
): Promise<void> {
  const response = await apiFetch(
    `${API_BASE_URL}/auth/users/${encodeURIComponent(userId)}/role`,
    {
      method: "PATCH",
      headers: headers(),
      body: JSON.stringify({ role }),
    },
  );
  if (!response.ok) throw new Error(await readError(response));
}

export async function revokeManagedUserAccess(userId: string): Promise<void> {
  const response = await apiFetch(
    `${API_BASE_URL}/auth/users/${encodeURIComponent(userId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw new Error(await readError(response));
}

export async function fetchExecutionTraces(limit = 50): Promise<ExecutionTrace[]> {
  const response = await apiFetch(
    `${API_BASE_URL}/audit/traces?limit=${encodeURIComponent(String(limit))}`,
    { cache: "no-store" },
  );
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (!Array.isArray(result)) {
    throw new Error("The audit traces API returned an unexpected response.");
  }
  return result as ExecutionTrace[];
}

async function readError(response: Response): Promise<string> {
  if (response.status === 503) {
    return "The model provider is temporarily unavailable due to high demand. Please try again shortly.";
  }
  if (response.status === 429) {
    return "The model provider is temporarily rate limited. Please try again shortly.";
  }
  const body: unknown = await response.json().catch(() => null);
  if (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    typeof body.detail === "string"
  ) {
    return body.detail;
  }
  if (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    Array.isArray(body.detail)
  ) {
    const firstDetail: unknown = body.detail[0];
    if (
      typeof firstDetail === "object" &&
      firstDetail !== null &&
      "msg" in firstDetail &&
      typeof firstDetail.msg === "string"
    ) {
      const location =
        "loc" in firstDetail && Array.isArray(firstDetail.loc)
          ? firstDetail.loc.filter((part): part is string | number => typeof part === "string" || typeof part === "number").join(".")
          : "";
      return location ? `${location}: ${firstDetail.msg}` : firstDetail.msg;
    }
  }
  if (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof body.error === "object" &&
    body.error !== null &&
    "message" in body.error &&
    typeof body.error.message === "string"
  ) {
    return body.error.message;
  }
  if (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof body.error === "object" &&
    body.error !== null &&
    "details" in body.error &&
    Array.isArray(body.error.details)
  ) {
    const firstDetail: unknown = body.error.details[0];
    if (
      typeof firstDetail === "object" &&
      firstDetail !== null &&
      "message" in firstDetail &&
      typeof firstDetail.message === "string"
    ) {
      const location =
        "location" in firstDetail && Array.isArray(firstDetail.location)
          ? firstDetail.location
              .filter(
                (part): part is string | number =>
                  typeof part === "string" || typeof part === "number",
              )
              .join(".")
          : "";
      return location
        ? `${location}: ${firstDetail.message}`
        : firstDetail.message;
    }
  }
  return `Request failed (${response.status} ${response.statusText})`;
}

export async function responseError(response: Response): Promise<string> {
  return readError(response);
}

export async function fetchApprovals(
  status?: ApprovalRead["status"],
): Promise<ApprovalRead[]> {
  const response = await apiFetch(`${API_BASE_URL}/approvals`, {
    headers: headers(),
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }

  const data: unknown = await response.json();
  if (!Array.isArray(data)) {
    throw new Error("The approvals API returned an unexpected response.");
  }
  const approvals = data as ApprovalRead[];
  return status ? approvals.filter((approval) => approval.status === status) : approvals;
}

export async function submitApprovalDecision(
  approvalId: string,
  decision: ApprovalDecisionRequest,
): Promise<ApprovalRead> {
  const response = await apiFetch(
    `${API_BASE_URL}/approvals/${encodeURIComponent(approvalId)}/decision`,
    {
      method: "POST",
      headers: headers(),
      body: JSON.stringify(decision),
    },
  );
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return (await response.json()) as ApprovalRead;
}

export async function fetchMonitorOverview(): Promise<MonitorOverview> {
  const response = await apiFetch(`${API_BASE_URL}/monitor/overview`, {
    cache: "no-store",
  });
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as MonitorOverview;
}

export async function setMonitorEnabled(enabled: boolean): Promise<boolean> {
  const response = await apiFetch(`${API_BASE_URL}/monitor/enabled`, {
    method: "PUT",
    headers: headers(),
    body: JSON.stringify({ enabled }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("enabled" in result) ||
    typeof result.enabled !== "boolean"
  ) {
    throw new Error("The monitoring API returned an unexpected response.");
  }
  return result.enabled;
}

export async function fetchMonitorNotifications(): Promise<MonitorNotification[]> {
  const response = await apiFetch(`${API_BASE_URL}/monitor/notifications`, {
    cache: "no-store",
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("notifications" in result) ||
    !Array.isArray(result.notifications)
  ) {
    throw new Error("The notifications API returned an unexpected response.");
  }
  return result.notifications as MonitorNotification[];
}

export async function markMonitorNotificationRead(notificationId: string): Promise<void> {
  const response = await apiFetch(
    `${API_BASE_URL}/monitor/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: "PUT", headers: headers() },
  );
  if (!response.ok) throw new Error(await readError(response));
}

export interface ErpConnectionStatus {
  status: "connected" | "disconnected";
  connected: boolean;
  expires_in: number;
}

export async function fetchErpConnectionStatus(): Promise<ErpConnectionStatus> {
  const response = await apiFetch(`${API_BASE_URL}/erp/status`, { cache: "no-store" });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("connected" in result) ||
    typeof result.connected !== "boolean" ||
    !("expires_in" in result) ||
    typeof result.expires_in !== "number"
  ) {
    throw new Error("The ERP status API returned an unexpected response.");
  }
  return {
    status: result.connected ? "connected" : "disconnected",
    connected: result.connected,
    expires_in: result.expires_in,
  };
}

export async function connectErpToken(token: string): Promise<void> {
  const response = await apiFetch(`${API_BASE_URL}/erp/token`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ token }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("status" in result) ||
    result.status !== "connected"
  ) {
    throw new Error("The ERP connection API returned an unexpected response.");
  }
}

export async function connectErpCredentials(
  clientId: string,
  clientSecret: string,
): Promise<ErpConnectionStatus> {
  const response = await apiFetch(`${API_BASE_URL}/erp/credentials`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ client_id: clientId, client_secret: clientSecret }),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("connected" in result) ||
    typeof result.connected !== "boolean" ||
    !("expires_in" in result) ||
    typeof result.expires_in !== "number"
  ) {
    throw new Error("The ERP credential API returned an unexpected response.");
  }
  return {
    status: result.connected ? "connected" : "disconnected",
    connected: result.connected,
    expires_in: result.expires_in,
  };
}

export async function refreshErpToken(): Promise<ErpConnectionStatus> {
  const response = await apiFetch(`${API_BASE_URL}/erp/refresh`, {
    method: "POST",
    headers: headers(),
  });
  if (!response.ok) throw new Error(await readError(response));
  const result: unknown = await response.json();
  if (
    typeof result !== "object" ||
    result === null ||
    !("connected" in result) ||
    typeof result.connected !== "boolean" ||
    !("expires_in" in result) ||
    typeof result.expires_in !== "number"
  ) {
    throw new Error("The ERP refresh API returned an unexpected response.");
  }
  return {
    status: result.connected ? "connected" : "disconnected",
    connected: result.connected,
    expires_in: result.expires_in,
  };
}

export async function searchMemories(
  query: string,
  businessId: string,
): Promise<MemoryResult[]> {
  const response = await apiFetch(`${API_BASE_URL}/memory/search`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ query, business_id: businessId, limit: 10 }),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  const body: unknown = await response.json();
  if (
    typeof body !== "object" ||
    body === null ||
    !("results" in body) ||
    !Array.isArray(body.results)
  ) {
    throw new Error("The memory search API returned an unexpected response.");
  }
  return body.results as MemoryResult[];
}

export async function uploadMemory(
  text: string,
  businessId: string,
): Promise<MemoryUploadResponse> {
  const response = await apiFetch(`${API_BASE_URL}/memory/upload`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      text,
      business_id: businessId,
      metadata: { source: "command_center" },
    }),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return (await response.json()) as MemoryUploadResponse;
}

export async function uploadDocument(
  file: File,
  businessId: string,
  conversationId: string | null,
): Promise<{ job_id: string; conversation_id: string }> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("business_id", businessId);
  if (conversationId) formData.append("conversation_id", conversationId);
  const response = await apiFetch("/api/v1/upload/document", {
    method: "POST",
    body: formData,
  });
  if (!response.ok) throw new Error(await readError(response));
  const body: unknown = await response.json();
  if (
    typeof body !== "object" ||
    body === null ||
    !("job_id" in body) ||
    typeof body.job_id !== "string" ||
    !("conversation_id" in body) ||
    typeof body.conversation_id !== "string"
  ) {
    throw new Error("The document upload API returned an unexpected response.");
  }
  return { job_id: body.job_id, conversation_id: body.conversation_id };
}

export async function getDocumentUploadStatus(
  jobId: string,
): Promise<{ status: string; filename?: string; notice?: string; error?: string }> {
  const response = await apiFetch(
    `/api/v1/upload/document/${encodeURIComponent(jobId)}`,
    { cache: "no-store" },
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as {
    status: string;
    filename?: string;
    notice?: string;
    error?: string;
  };
}

export async function fetchChatHistory(includeTenant = true): Promise<ChatHistoryItem[]> {
  const response = await apiFetch(
    "/api/v1/chat/history",
    { cache: "no-store" },
    true,
    includeTenant,
  );
  if (!response.ok) throw new Error(await readError(response));
  const body: unknown = await response.json();
  if (!Array.isArray(body)) throw new Error("The chat history API returned an unexpected response.");
  return body as ChatHistoryItem[];
}

export async function fetchChatHistoryThread(
  threadId: string,
  includeTenant = true,
): Promise<ChatHistoryResponse> {
  const response = await apiFetch(
    `/api/v1/chat/history/${encodeURIComponent(threadId)}`,
    { cache: "no-store" },
    true,
    includeTenant,
  );
  if (!response.ok) throw new Error(await readError(response));
  return (await response.json()) as ChatHistoryResponse;
}

export async function deleteChatHistoryThread(threadId: string): Promise<void> {
  const response = await apiFetch(
    `/api/v1/chat/history/${encodeURIComponent(threadId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) throw new Error(await readError(response));
}

export function chatApiUrl(): string {
  return `${API_BASE_URL}/chat`;
}

export type User = {
  id?: string;
  email: string;
  role: "admin" | "agent" | "demo" | string;
  is_demo?: boolean;
};

export type ConversationListItem = {
  id: string;
  awb: string;
  ndr_id: string;
  brand: string;
  state: string;
  language: string;
  reason_code: string;
  cod_amount: number;
  human_takeover: boolean;
  outcome_action: string | null;
  unresolved_reason: string | null;
  chat_token: string;
  updated_at: string;
  created_at: string;
};

export type ChatMessage = {
  id: string;
  role: "customer" | "agent" | "human" | "system" | string;
  text: string;
  language?: string;
  estimated_cost_inr?: number;
  created_at: string;
};

export type TimelineEventItem = {
  id: string;
  event_type: string;
  actor: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type TmsWriteItem = {
  id: string;
  endpoint: string;
  idempotency_key: string;
  status: string;
  attempts: number;
  last_status_code: number | null;
  last_error: string | null;
};

export type ConversationDetail = {
  conversation: {
    id: string;
    awb: string;
    ndr_id: string;
    brand: string;
    state: string;
    language: string;
    human_takeover: boolean;
    outcome_action: string | null;
    unresolved_reason: string | null;
    chat_token: string;
    created_at: string;
    resolved_at: string | null;
  };
  shipment: {
    reason_code: string;
    courier_remark: string;
    attempt_no: number;
    cod_amount: number;
    status: string;
    payment_mode: string;
    payment_link: string | null;
    city: string;
    pincode: string;
    opted_out: boolean;
  };
  messages: ChatMessage[];
  timeline: TimelineEventItem[];
  tms_writes: TmsWriteItem[];
};

export type Metrics = {
  contacted: number;
  resolved: number;
  rescued: number;
  rto: number;
  opted_out: number;
  human: number;
  rescued_pct_of_resolved: number;
  rescued_pct_of_contacted: number;
  median_time_to_resolve_minutes: number;
  total_estimated_cost_inr: number;
  estimated_cost_per_rescue_inr: number;
  cost_target_inr: number;
};

export type BrandConfig = {
  id: string;
  name: string;
  tone: string;
  allowed_actions: string[];
  languages: string[];
};

export type PublicChat = {
  awb: string;
  state: string;
  language: string;
  allowed_languages?: string[];
  cod_amount: number;
  reason_code: string;
  is_demo?: boolean;
  messages: ChatMessage[];
};

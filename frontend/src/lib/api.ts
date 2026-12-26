import type {
  BrandConfig,
  ConversationDetail,
  ConversationListItem,
  Metrics,
  PublicChat,
  User,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "include",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data?.detail)) {
        const msgs = data.detail
          .map((item: { msg?: unknown }) => (typeof item?.msg === "string" ? item.msg : ""))
          .filter(Boolean);
        if (msgs.length > 0) detail = msgs.join("; ");
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  authConfig: () => request<{ demo_enabled: boolean }>("/v1/auth/config"),
  me: () => request<User>("/v1/auth/me"),
  login: (email: string, password: string) =>
    request<User>("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  startDemo: () => request<User>("/v1/auth/demo", { method: "POST" }),
  resetDemo: () => request<{ status: string }>("/v1/demo/reset", { method: "POST" }),
  logout: () => request<{ status: string }>("/v1/auth/logout", { method: "POST" }),
  listConversations: (params: Record<string, string>) => {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v) qs.set(k, v);
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<{ items: ConversationListItem[]; count: number }>(
      `/v1/conversations${suffix}`
    );
  },
  getConversation: (id: string) => request<ConversationDetail>(`/v1/conversations/${id}`),
  takeover: (id: string) =>
    request<{ state: string; human_takeover: boolean }>(`/v1/conversations/${id}/takeover`, {
      method: "POST",
    }),
  release: (id: string) =>
    request<{ state: string; human_takeover: boolean }>(`/v1/conversations/${id}/release`, {
      method: "POST",
    }),
  reply: (id: string, text: string) =>
    request<{ message_id: string; status: string }>(`/v1/conversations/${id}/reply`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  getMetrics: () => request<Metrics>("/v1/metrics"),
  listBrands: () => request<BrandConfig[]>("/v1/brands"),
  updateBrand: (id: string, body: Partial<Omit<BrandConfig, "id" | "name">>) =>
    request<BrandConfig>(`/v1/brands/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  getPublicChat: (token: string) => request<PublicChat>(`/v1/chat/${token}`),
  sendPublicChat: (token: string, text: string) =>
    request<{ state: string; replies: string[] }>(`/v1/chat/${token}`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  switchPublicChatLanguage: (token: string, language: string) =>
    request<{ language: string; state: string; replies: string[] }>(
      `/v1/chat/${token}/language`,
      {
        method: "POST",
        body: JSON.stringify({ language }),
      }
    ),
};

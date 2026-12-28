import type {
  BrandConfig,
  ConversationDetail,
  ConversationListItem,
  Metrics,
  PublicChat,
  User,
} from "./types";

const DEFAULT_TIMEOUT_MS = 15_000;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function isWakeableError(err: unknown): boolean {
  if (err instanceof ApiError) {
    return err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504;
  }
  return err instanceof TypeError;
}

type RequestOptions = RequestInit & { timeoutMs?: number };

async function request<T>(path: string, init?: RequestOptions): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, headers, ...rest } = init ?? {};
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let res: Response;
  try {
    res = await fetch(path, {
      credentials: "include",
      ...rest,
      signal: rest.signal ?? controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(headers || {}),
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(504, "Server took too long to respond. It may be waking up.");
    }
    throw new ApiError(0, "Unable to reach server. It may be waking up.");
  } finally {
    clearTimeout(timer);
  }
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
  authConfig: () => request<{ demo_enabled: boolean }>("/v1/auth/config", { timeoutMs: 20_000 }),
  me: (timeoutMs = 15_000) => request<User>("/v1/auth/me", { timeoutMs }),
  login: (email: string, password: string) =>
    request<User>("/v1/auth/login", {
      method: "POST",
      timeoutMs: 25_000,
      body: JSON.stringify({ email, password }),
    }),
  startDemo: () =>
    request<User>("/v1/auth/demo", { method: "POST", timeoutMs: 30_000 }),
  resetDemo: () =>
    request<{ status: string }>("/v1/demo/reset", { method: "POST", timeoutMs: 25_000 }),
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
  getPublicChat: (token: string) =>
    request<PublicChat>(`/v1/chat/${token}`, { timeoutMs: 20_000 }),
  sendPublicChat: (token: string, text: string) =>
    request<{ state: string; replies: string[] }>(`/v1/chat/${token}`, {
      method: "POST",
      timeoutMs: 30_000,
      body: JSON.stringify({ text }),
    }),
  switchPublicChatLanguage: (token: string, language: string) =>
    request<{ language: string; state: string; replies: string[] }>(
      `/v1/chat/${token}/language`,
      {
        method: "POST",
        timeoutMs: 25_000,
        body: JSON.stringify({ language }),
      }
    ),
};

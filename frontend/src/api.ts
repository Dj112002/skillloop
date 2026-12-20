import type { Health, Material, Snapshot } from "./types";

const TOKEN_KEY = "skillloop.session";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

async function request<T>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("X-Session-Token", token);
  if (init.body && typeof init.body === "string") headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError("Can't reach the SkillLoop server. Check that it's running and try again.", 0);
  }
  if (!res.ok) {
    let detail = `Something went wrong (${res.status}).`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = "Some of the details sent were invalid. Please check and retry.";
    } catch {
      /* keep default */
    }
    throw new ApiError(detail, res.status);
  }
  return (raw ? res : await res.json()) as T;
}

export const api = {
  health: () => request<Health>("/api/health"),
  createSession: async () => {
    const body = await request<Snapshot & { token: string }>("/api/sessions", { method: "POST" });
    tokenStore.set(body.token);
    return body;
  },
  getSession: () => request<Snapshot>("/api/sessions/current"),
  configure: (config: Record<string, unknown>) =>
    request<Snapshot>("/api/sessions/current", { method: "PATCH", body: JSON.stringify(config) }),
  upload: (file: File, role: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("role", role);
    return request<{ materials: Material[]; index_mode: string }>("/api/sessions/current/materials", {
      method: "POST",
      body: form,
    });
  },
  removeMaterial: (id: string) =>
    request<{ materials: Material[] }>(`/api/sessions/current/materials/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  start: () => request<Snapshot>("/api/sessions/current/start", { method: "POST" }),
  turn: (body: { kind: string; text?: string; code?: string; run?: unknown }) =>
    request<Snapshot>("/api/sessions/current/turn", { method: "POST", body: JSON.stringify(body) }),
  clear: async () => {
    await request("/api/sessions/current", { method: "DELETE" });
    tokenStore.clear();
  },
  stt: async (wav: Blob) => {
    const res = await request<{ text: string }>("/api/speech/stt", {
      method: "POST",
      body: wav,
      headers: { "Content-Type": "audio/wav" },
    });
    return res.text;
  },
  tts: async (text: string) => {
    const res = await request<Response>("/api/speech/tts", { method: "POST", body: JSON.stringify({ text }) }, true);
    return res.blob();
  },
};

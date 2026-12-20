export type ErrorDetail = { code?: string; message?: string; [key: string]: unknown };

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: ErrorDetail) {
    super(message);
  }
  get code() {
    return this.detail?.code;
  }
}

export async function apiFetch<T>(path: `/${string}`, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  const response = await fetch(path, { ...options, headers, credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const structured = detail && typeof detail === "object" && !Array.isArray(detail) ? detail as ErrorDetail : undefined;
    const message = typeof detail === "string" ? detail : structured?.message ?? detail?.[0]?.msg;
    if (response.status === 401 && path !== "/auth/login" && path !== "/auth/me") {
      window.dispatchEvent(new Event("workspace-session-ended"));
    }
    throw new ApiError(response.status, message || `Request failed (HTTP ${response.status})`, structured);
  }
  return response.json() as Promise<T>;
}

export function jsonRequest(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

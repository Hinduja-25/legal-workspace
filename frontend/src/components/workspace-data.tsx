import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export type User = { id: number; firm_id: number; name: string; email: string };
export type Role = "partner" | "editor" | "invited_reviewer";
export type Matter = { id: number; code: string; name: string; role: Role };
export type Member = { id: number; name: string; role: Role };
export type Folder = { id: number; name: string; parent_id: number | null };
export type CaseFile = { id: number; title: string; folder_id: number | null };
export type Source = { version: number; original_filename: string; media_type: string; byte_size: number };

export const roles: Record<Role, string> = {
  partner: "Partner", editor: "Editor", invited_reviewer: "Invited reviewer",
};

export function message(error: unknown) {
  return error instanceof Error ? error.message : "The request failed. Please try again.";
}

export function useResource<T>(path: `/${string}`, version = 0): {data?: T; error?: string} {
  const key = JSON.stringify([path, version]);
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    apiFetch<T>(path, { signal: controller.signal }).then(
      data => { if (!controller.signal.aborted) setResult({ key, data }); },
      error => { if (!controller.signal.aborted) setResult({ key, error: message(error) }); },
    );
    return () => controller.abort();
  }, [key, path]);
  return result?.key === key ? result : {};
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try { await action(); } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }
  return { busy, error, run };
}

export function Notice({ error }: { error?: string }) {
  return error ? <p role="alert" className="notice">{error}</p> : null;
}

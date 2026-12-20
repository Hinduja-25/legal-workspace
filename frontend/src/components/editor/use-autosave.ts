"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { JSONContent } from "@tiptap/react";
import { ApiError, apiFetch, jsonRequest } from "@/lib/api";
import type { RevisionMeta } from "./types";

export type SaveStatus = "saved" | "unsaved" | "saving" | "offline" | "failed" | "conflict" | "access_lost";

export const STATUS_TEXT: Record<SaveStatus, string> = {
  saved: "Saved",
  unsaved: "Unsaved changes",
  saving: "Saving…",
  offline: "Offline — will retry",
  failed: "Save failed",
  conflict: "Not saved — newer version exists",
  access_lost: "Not saved — access removed",
};

type Attempt = { operationId: string; baseRevisionId: string; content: JSONContent };
type SaveResult = { revision: RevisionMeta; created: boolean };

/**
 * Debounced autosave to immutable revisions.
 *
 * - "Saved" is shown only after the server confirms the revision.
 * - Each snapshot gets one operation ID the first time it is sent. A retry after a lost
 *   reply or a network error resends the same ID and content, so the server applies it once.
 * - 409 (someone else saved first) and 403/404 (access removed) stop saving and keep the
 *   unsaved text in the editor; nothing is silently overwritten or dropped.
 */
export function useAutosave(branchId: string, initialHead: RevisionMeta, onSaved: (revision: RevisionMeta) => void) {
  const head = useRef(initialHead.id);
  const queued = useRef<JSONContent | null>(null);
  const attempt = useRef<Attempt | null>(null);
  const sending = useRef(false);
  const stopped = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const onSavedRef = useRef(onSaved);
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [error, setError] = useState("");
  const [conflictHead, setConflictHead] = useState<number | null>(null);

  // The retry timer calls the latest flush through this ref (flush cannot refer to itself).
  const flushRef = useRef<() => Promise<void>>(async () => {});

  useEffect(() => { onSavedRef.current = onSaved; }, [onSaved]);

  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    if (sending.current || stopped.current) return;
    sending.current = true;
    try {
      while (attempt.current || queued.current) {
        if (!attempt.current) {
          attempt.current = { operationId: crypto.randomUUID(), baseRevisionId: head.current, content: queued.current! };
          queued.current = null;
        }
        setStatus("saving");
        const current = attempt.current;
        const result = await apiFetch<SaveResult>(`/branches/${branchId}/revisions`, jsonRequest("PUT", {
          operation_id: current.operationId, base_revision_id: current.baseRevisionId, content: current.content,
        }));
        head.current = result.revision.id;
        attempt.current = null;
        onSavedRef.current(result.revision);
      }
      setError("");
      setStatus("saved");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        stopped.current = true;
        setConflictHead(typeof cause.detail?.head_number === "number" ? cause.detail.head_number : null);
        setError(cause.message);
        setStatus("conflict");
      } else if (cause instanceof ApiError && (cause.status === 403 || cause.status === 404)) {
        stopped.current = true;
        setError("Your access to this case has changed. Your unsaved changes were NOT saved.");
        setStatus("access_lost");
      } else if (cause instanceof ApiError && cause.status === 422) {
        // The content was refused; keep it queued so the next edit can be saved instead.
        queued.current ??= attempt.current?.content ?? null;
        attempt.current = null;
        setError(cause.message);
        setStatus("failed");
      } else {
        // Network failure or server error: the save may or may not have been applied.
        // Keep the exact attempt (same operation ID) and retry it.
        setError(cause instanceof ApiError ? cause.message : "The server could not be reached.");
        setStatus(navigator.onLine ? "failed" : "offline");
        timer.current = setTimeout(() => void flushRef.current(), 3000);
      }
    } finally {
      sending.current = false;
    }
  }, [branchId]);

  useEffect(() => { flushRef.current = flush; }, [flush]);

  useEffect(() => {
    const online = () => void flush();
    function guard(event: BeforeUnloadEvent) {
      if (queued.current || attempt.current) { event.preventDefault(); event.returnValue = ""; }
    }
    window.addEventListener("online", online);
    window.addEventListener("beforeunload", guard);
    return () => {
      window.removeEventListener("online", online);
      window.removeEventListener("beforeunload", guard);
      clearTimeout(timer.current);
    };
  }, [flush]);

  const changed = useCallback((content: JSONContent) => {
    queued.current = content;
    if (stopped.current) return;
    if (!sending.current) setStatus("unsaved");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), 800);
  }, [flush]);

  /** Mark a revision made outside the editor (for example a source import) as the new base. */
  const adopt = useCallback((revision: RevisionMeta) => { head.current = revision.id; }, []);

  return { changed, status, error, conflictHead, adopt, retry: flush, headId: head };
}

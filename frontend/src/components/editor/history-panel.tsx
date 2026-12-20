"use client";

import { Download } from "lucide-react";
import { Notice, useResource } from "../workspace-data";
import type { RevisionMeta } from "./types";

const KIND: Record<RevisionMeta["kind"], string> = {
  import: "Imported", edit: "Edit", source_import: "Source imported", restore: "Restored", merge: "Merge", ai: "AI suggestion",
};

/** Saved revisions of this branch, newest first. Each can be exported exactly as saved. */
export function HistoryPanel({ branchId, headNumber }: { branchId: string; headNumber: number }) {
  const revisions = useResource<RevisionMeta[]>(`/branches/${branchId}/revisions`, headNumber);
  const numbers = new Map(revisions.data?.map(revision => [revision.id, revision.number]));
  return <div className="history">
    <Notice error={revisions.error}/>
    {!revisions.data && !revisions.error && <p role="status">Loading history…</p>}
    <ol>{revisions.data?.map(revision => <li key={revision.id} className={revision.number === headNumber ? "current" : ""}>
      <div><strong>r{revision.number}</strong> {KIND[revision.kind]}{revision.number === headNumber && <span className="badge ok">Current</span>}</div>
      <small>{revision.author} · {new Date(revision.created_at).toLocaleString()}
        {revision.parent_ids.length > 0 && ` · continues r${revision.parent_ids.map(id => numbers.get(id) ?? "?").join(" + r")}`}</small>
      {revision.change_note && <small>{revision.change_note}</small>}
      <a href={`/revisions/${revision.id}/export`} download><Download/>Export r{revision.number}</a>
    </li>)}</ol>
  </div>;
}

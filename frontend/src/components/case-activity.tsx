import { useState } from "react";
import { Notice, useResource, type Matter } from "./workspace-data";

type Activity = {
  id: number; action: string; actor: string; document_id: number | null;
  revision_id: string | null; details: Record<string, unknown>; created_at: string;
};

const ACTIONS: Record<string, string> = {
  "auth.login": "signed in",
  "invitation.created": "invited a team member",
  "invitation.accepted": "accepted an invitation",
  "member.role_changed": "changed a member's role",
  "member.removed": "removed a member",
  "document.uploaded": "uploaded a document",
  "source.uploaded": "uploaded a new source version",
  "branch.created": "created a draft",
  "revision.edit": "saved a draft revision",
  "revision.source_import": "imported a source into a draft",
  "revision.exported": "exported a revision",
  "comment.created": "added a comment",
  "comment.resolved": "resolved a comment",
  "comment.reopened": "reopened a comment",
  "finding.corrected": "recorded a lawyer correction",
};

function summary(item: Activity) {
  const d = item.details;
  const parts: string[] = [];
  if (typeof d.number === "number") parts.push(`r${d.number}`);
  if (typeof d.source_version === "number") parts.push(`v${d.source_version}`);
  if (typeof d.role === "string") parts.push(d.role.replace("_", " "));
  if (typeof d.from === "string" && typeof d.to === "string") parts.push(`${d.from.replace("_", " ")} → ${d.to.replace("_", " ")}`);
  if (typeof d.field === "string") parts.push(d.field.replace("_", " "));
  if (item.document_id) parts.push(`document #${item.document_id}`);
  return parts.join(" · ");
}

/** Who did what in this case (no document text is stored in the log). */
export function CaseActivity({ matter }: { matter: Matter }) {
  const [version, setVersion] = useState(0);
  const activity = useResource<Activity[]>(`/matters/${matter.id}/activity?limit=100`, version);
  return <section className="panel activity">
    <div className="section-line"><span>Recent activity</span><button className="text-button" onClick={() => setVersion(v => v + 1)}>Refresh</button></div>
    <Notice error={activity.error}/>
    {!activity.data && !activity.error && <p role="status">Loading activity…</p>}
    {activity.data?.length === 0 && <p>No activity yet.</p>}
    <ol className="rows">{activity.data?.map(item => <li key={item.id}>
      <span><strong>{item.actor}</strong> {ACTIONS[item.action] ?? item.action}</span>
      <small>{summary(item)}</small>
      <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time>
    </li>)}</ol>
  </section>;
}

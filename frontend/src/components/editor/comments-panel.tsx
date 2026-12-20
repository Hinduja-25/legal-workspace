"use client";

import { useState } from "react";
import { CheckCircle2, MessageSquarePlus, RotateCcw, X } from "lucide-react";
import { Notice, useAction } from "../workspace-data";
import type { CommentItem, CommentTarget } from "./types";

const BADGE: Record<CommentItem["anchor"]["status"], string> = {
  attached: "ok", moved: "info", text_changed: "warn", unresolved: "danger",
};

function when(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function NewComment({ target, onCreate, onCancel }: {
  target: CommentTarget; onCreate: (body: string) => Promise<void>; onCancel: () => void;
}) {
  const action = useAction();
  return <form className="comment new-comment" onSubmit={e => {
    e.preventDefault();
    const form = e.currentTarget;
    const body = String(new FormData(form).get("body") ?? "").trim();
    if (body) void action.run(async () => { await onCreate(body); form.reset(); });
  }}>
    <div className="comment-head"><strong>New comment</strong>
      <button type="button" className="icon-button" aria-label="Cancel comment" onClick={onCancel}><X/></button></div>
    <blockquote>{target.quote ?? "Whole paragraph"}</blockquote>
    <label>Comment<textarea name="body" rows={3} required maxLength={4000} autoFocus/></label>
    <Notice error={action.error}/>
    <button className="primary" disabled={action.busy}><MessageSquarePlus/>Add comment</button>
  </form>;
}

function CommentCard({ comment, active, canComment, onSelect, onStatus }: {
  comment: CommentItem; active: boolean; canComment: boolean;
  onSelect: () => void; onStatus: (status: "resolve" | "reopen") => Promise<void>;
}) {
  const action = useAction();
  return <article className={`comment ${active ? "active" : ""} ${comment.status}`}>
    <button className="comment-jump" onClick={onSelect} disabled={comment.anchor.status === "unresolved"}
      title={comment.anchor.status === "unresolved" ? "This paragraph no longer exists in the draft" : "Show in draft"}>
      <span className={`badge ${BADGE[comment.anchor.status]}`}>{comment.anchor.label}</span>
      {comment.quote ? <blockquote>{comment.quote}</blockquote> : <small>Whole paragraph</small>}
    </button>
    <p>{comment.body}</p>
    <small>{comment.author} · {when(comment.created_at)} · written on r{comment.revision_number}</small>
    {comment.anchor.hint && <small className="hint">{comment.anchor.hint.text} It has not been re-attached automatically.</small>}
    {comment.status === "resolved" && <small>Resolved by {comment.resolved_by} · {when(comment.resolved_at!)}</small>}
    {canComment && <div className="tools">
      {comment.status === "open"
        ? <button disabled={action.busy} onClick={() => void action.run(() => onStatus("resolve"))}><CheckCircle2/>Resolve</button>
        : <button disabled={action.busy} onClick={() => void action.run(() => onStatus("reopen"))}><RotateCcw/>Reopen</button>}
    </div>}
    <Notice error={action.error}/>
  </article>;
}

export function CommentsPanel({ comments, error, canComment, target, active, onCreate, onCancel, onSelect, onStatus }: {
  comments: CommentItem[]; error: string; canComment: boolean; target: CommentTarget | null; active: string | null;
  onCreate: (body: string) => Promise<void>; onCancel: () => void;
  onSelect: (comment: CommentItem) => void; onStatus: (comment: CommentItem, status: "resolve" | "reopen") => Promise<void>;
}) {
  const [showResolved, setShowResolved] = useState(false);
  const open = comments.filter(c => c.status === "open");
  const resolved = comments.filter(c => c.status === "resolved");
  const card = (comment: CommentItem) => <CommentCard key={comment.id} comment={comment} active={active === comment.id}
    canComment={canComment} onSelect={() => onSelect(comment)} onStatus={status => onStatus(comment, status)}/>;
  return <div className="comments">
    {target && <NewComment target={target} onCreate={onCreate} onCancel={onCancel}/>}
    {!target && canComment && <p className="muted">Select text (or place the cursor in a paragraph) and choose <strong>Comment</strong>.</p>}
    <Notice error={error}/>
    {open.length === 0 && <p className="muted">No open comments on this branch.</p>}
    {open.map(card)}
    {resolved.length > 0 && <button className="text-button" onClick={() => setShowResolved(v => !v)}>
      {showResolved ? "Hide" : "Show"} {resolved.length} resolved</button>}
    {showResolved && resolved.map(card)}
  </div>;
}

"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { EditorContent, Extension, useEditor, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import ListItem from "@tiptap/extension-list-item";
import UniqueID from "@tiptap/extension-unique-id";
import {
  ArrowDown, ArrowLeft, ArrowUp, Bold, Download, FileText, Heading1, Heading2, Italic, List, ListOrdered,
  MessageSquarePlus, Pilcrow, Redo2, Undo2,
} from "lucide-react";
import { ApiError, apiFetch, jsonRequest } from "@/lib/api";
import { message, Notice, roles } from "../workspace-data";
import { CommentsPanel } from "./comments-panel";
import { commentMarks, moveBlock, scrollToBlock, selectionTarget, showCommentMarks } from "./editor-tools";
import { HistoryPanel } from "./history-panel";
import { ReviewTable } from "./review-table";
import { SourcePanel } from "./source-panel";
import type { BranchInfo, CommentItem, CommentTarget, DraftState, RevisionMeta, SourceFocus } from "./types";
import { STATUS_TEXT, useAutosave } from "./use-autosave";

const formatting = StarterKit.configure({
  blockquote: false, code: false, codeBlock: false, horizontalRule: false,
  link: false, strike: false, underline: false, trailingNode: false, listItem: false,
});
const simpleItem = ListItem.extend({ content: "paragraph" });
const wordHeading = Extension.create({
  name: "wordHeading",
  addGlobalAttributes() {
    return [{ types: ["heading"], attributes: { wordTitle: { default: false, rendered: false } } }];
  },
});

function Toolbar({ editor, canEdit, canComment, onComment }: {
  editor: Editor; canEdit: boolean; canComment: boolean; onComment: () => void;
}) {
  // mousedown is prevented so clicking a button keeps the text selection in the draft.
  const button = (label: string, icon: React.ReactNode, run: () => void, enabled = true) =>
    <button key={label} title={label} aria-label={label} disabled={!enabled} onMouseDown={e => e.preventDefault()} onClick={run}>{icon}</button>;
  const chain = () => editor.chain().focus();
  return <div className="draft-toolbar" role="toolbar" aria-label="Draft tools">
    {canEdit && <>
      {button("Paragraph", <Pilcrow/>, () => chain().setParagraph().run())}
      {button("Heading 1", <Heading1/>, () => chain().toggleHeading({ level: 1 }).run())}
      {button("Heading 2", <Heading2/>, () => chain().toggleHeading({ level: 2 }).run())}
      {button("Bold", <Bold/>, () => chain().toggleBold().run())}
      {button("Italic", <Italic/>, () => chain().toggleItalic().run())}
      {button("Bulleted list", <List/>, () => chain().toggleBulletList().run())}
      {button("Numbered list", <ListOrdered/>, () => chain().toggleOrderedList().run())}
      {button("Undo", <Undo2/>, () => chain().undo().run(), editor.can().undo())}
      {button("Redo", <Redo2/>, () => chain().redo().run(), editor.can().redo())}
      {button("Move paragraph up", <ArrowUp/>, () => moveBlock(editor, -1))}
      {button("Move paragraph down", <ArrowDown/>, () => moveBlock(editor, 1))}
    </>}
    {canComment && <button className="comment-button" onMouseDown={e => e.preventDefault()} onClick={onComment}>
      <MessageSquarePlus/>Comment</button>}
  </div>;
}

function DraftView({ draft, reload }: { draft: DraftState; reload: () => void }) {
  const branchId = draft.branch.id;
  const [head, setHead] = useState<RevisionMeta>(draft.head);
  const [comments, setComments] = useState<CommentItem[]>([]);
  const [commentsError, setCommentsError] = useState("");
  const [active, setActive] = useState<string | null>(null);
  const [target, setTarget] = useState<CommentTarget | null>(null);
  const [tab, setTab] = useState<"comments" | "review" | "history">("comments");
  const [focus, setFocus] = useState<SourceFocus | null>(null);
  const [notice, setNotice] = useState("");
  const save = useAutosave(branchId, draft.head, setHead);

  const editor = useEditor({
    extensions: [formatting, simpleItem, wordHeading,
      UniqueID.configure({ attributeName: "blockId", types: ["paragraph", "heading"], updateDocument: draft.can_edit }),
      commentMarks],
    content: draft.content,
    editable: draft.can_edit,
    immediatelyRender: false,
    editorProps: { attributes: { "aria-label": "Document draft", class: "draft-body" } },
    onUpdate: ({ editor }) => { if (editor.isEditable) save.changed(editor.getJSON()); },
  });

  const [commentsVersion, setCommentsVersion] = useState(0);
  const loadComments = () => setCommentsVersion(n => n + 1);

  // Comment locations are worked out by the server against the latest saved revision.
  useEffect(() => {
    const controller = new AbortController();
    apiFetch<{ comments: CommentItem[] }>(`/branches/${branchId}/comments`, { signal: controller.signal }).then(
      result => { if (!controller.signal.aborted) { setComments(result.comments); setCommentsError(""); } },
      cause => { if (!controller.signal.aborted) setCommentsError(message(cause)); },
    );
    return () => controller.abort();
  }, [branchId, head.id, commentsVersion]);

  useEffect(() => { if (editor) showCommentMarks(editor, comments, active); }, [comments, active, editor]);

  const blocked = save.status === "access_lost" || save.status === "conflict";
  useEffect(() => { if (editor && blocked) editor.setEditable(false); }, [editor, blocked]);

  function startComment() {
    if (!editor) return;
    if (save.status !== "saved") {
      setNotice("Wait until the draft shows “Saved” — comments are attached to the saved revision.");
      return;
    }
    const result = selectionTarget(editor);
    if ("error" in result) { setNotice(result.error); return; }
    setNotice("");
    setTarget(result);
    setTab("comments");
  }

  async function createComment(body: string) {
    if (!target) return;
    await apiFetch(`/branches/${branchId}/comments`, jsonRequest("POST", {
      revision_id: save.headId.current, block_id: target.blockId, body,
      ...(target.quote ? { quote: target.quote, start_offset: target.start, end_offset: target.end } : {}),
    }));
    setTarget(null);
    loadComments();
  }

  async function changeStatus(comment: CommentItem, status: "resolve" | "reopen") {
    await apiFetch(`/comments/${comment.id}/${status}`, { method: "POST" });
    loadComments();
  }

  async function importSource(version: number) {
    if (save.status !== "saved") { setNotice("Wait until the draft is saved before importing a source."); return; }
    if (!window.confirm(`Replace the draft text with source v${version}? This creates a new revision; earlier revisions and the original files are kept.`)) return;
    try {
      await apiFetch(`/branches/${branchId}/import-source`, jsonRequest("POST", {
        operation_id: crypto.randomUUID(), base_revision_id: save.headId.current, source_version: version,
      }));
      reload();
    } catch (cause) {
      setNotice(message(cause));
    }
  }

  async function copyMine() {
    if (editor) await navigator.clipboard.writeText(editor.getText({ blockSeparator: "\n\n" }));
    setNotice("Your version of the text was copied to the clipboard.");
  }

  return <main className="editor-shell">
    <header className="editor-top">
      <Link href="/" className="back-link"><ArrowLeft/>Workspace</Link>
      <div className="editor-title">
        <p className="eyebrow">Draft · {roles[draft.role]}</p>
        <h1>{draft.document.title}</h1>
      </div>
      <span className="branch-chip" title="Branch">{draft.branch.name}</span>
      <span className="revision-chip" title="Latest saved revision">r{head.number}</span>
      <span role="status" className={`save-status ${save.status}`}>{draft.can_edit ? STATUS_TEXT[save.status] : "Read only"}</span>
      <a className={`export-link ${save.status === "saved" ? "" : "disabled"}`} aria-disabled={save.status !== "saved"}
        href={save.status === "saved" ? `/revisions/${head.id}/export` : undefined} download><Download/>Export r{head.number}</a>
    </header>

    {save.status === "access_lost" && <div className="banner danger" role="alert">
      <strong>Your access to this case has changed. Your unsaved changes were NOT saved.</strong>
      <span>The text you typed is still shown below so you can see what was not saved. It cannot be sent to the server.</span>
    </div>}
    {save.status === "conflict" && <div className="banner warn" role="alert">
      <strong>Someone saved a newer version{save.conflictHead ? ` (r${save.conflictHead})` : ""}. Your latest changes have NOT been saved.</strong>
      <span>Your text is kept in the editor. Copy it, then load the latest version and re-apply your change.</span>
      <div className="tools"><button onClick={() => void copyMine()}>Copy my text</button>
        <button onClick={reload}>Load latest version (discard my unsaved text)</button></div>
    </div>}
    {(save.status === "failed" || save.status === "offline") && <div className="banner warn" role="status">
      {save.error} Your changes are kept and will be retried. <button className="text-button" onClick={() => void save.retry()}>Retry now</button>
    </div>}
    {notice && <p className="notice" role="alert">{notice}</p>}

    <div className="editor-grid">
      <SourcePanel matterId={draft.document.matter_id} draftDocumentId={draft.document.id} focus={focus}
        canImport={draft.can_edit && !blocked} onImport={version => void importSource(version)}/>
      <section className="draft-pane" aria-label="Draft">
        {editor && <Toolbar editor={editor} canEdit={draft.can_edit && !blocked} canComment={draft.can_comment && !blocked} onComment={startComment}/>}
        <EditorContent editor={editor}/>
        <p className="draft-note">Word export keeps text, headings, bulleted and numbered lists, bold, italic and Hindi. Fonts, margins and page breaks may differ.</p>
      </section>
      <aside className="side-pane">
        <div className="tabs">
          <button aria-pressed={tab === "comments"} onClick={() => setTab("comments")}>
            Comments ({comments.filter(c => c.status === "open").length})</button>
          <button aria-pressed={tab === "review"} onClick={() => setTab("review")}>Review table</button>
          <button aria-pressed={tab === "history"} onClick={() => setTab("history")}>History</button>
        </div>
        {tab === "comments" && <CommentsPanel comments={comments} error={commentsError} canComment={draft.can_comment && !blocked}
          target={target} active={active} onCreate={createComment} onCancel={() => setTarget(null)}
          onSelect={comment => { setActive(comment.id); if (editor) scrollToBlock(editor, comment.block_id); }}
          onStatus={changeStatus}/>}
        {tab === "review" && <ReviewTable matterId={draft.document.matter_id} canCorrect={draft.can_correct}
          onShowSource={setFocus}/>}
        {tab === "history" && <HistoryPanel branchId={branchId} headNumber={head.number}/>}
      </aside>
    </div>
  </main>;
}

/** Opens a document's `main` draft (creating it from the Word original the first time). */
export function EditorWorkspace({ documentId }: { documentId: string }) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{ key: string; draft?: DraftState; error?: string }>();
  const key = `${documentId}:${attempt}`;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const branches = await apiFetch<BranchInfo[]>(`/documents/${documentId}/branches`);
      const main = branches.find(branch => branch.name === "main")
        ?? await apiFetch<BranchInfo>(`/documents/${documentId}/draft`, { method: "POST" });
      const draft = await apiFetch<DraftState>(`/branches/${main.id}`);
      if (!cancelled) setState({ key, draft });
    })().catch(cause => {
      if (cancelled) return;
      const text = cause instanceof ApiError && cause.status === 403
        ? "This document has no draft yet, and your role cannot create one." : message(cause);
      setState({ key, error: text });
    });
    return () => { cancelled = true; };
  }, [documentId, key]);

  const current = state?.key === key ? state : undefined;
  if (current?.draft) return <DraftView key={current.draft.head.id} draft={current.draft} reload={() => setAttempt(n => n + 1)}/>;
  return <main className="loading"><FileText/>
    {current?.error ? <><Notice error={current.error}/><button onClick={() => setAttempt(n => n + 1)}>Retry</button>
      <Link href="/">Open workspace</Link></> : <p role="status">Opening document…</p>}
  </main>;
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { EditorContent, Extension, useEditor, type JSONContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import ListItem from "@tiptap/extension-list-item";
import UniqueID from "@tiptap/extension-unique-id";
import Link from "next/link";
import { Download, FileText } from "lucide-react";
import { ApiError, apiFetch, jsonRequest } from "@/lib/api";
import { message, Notice, useAction, useResource } from "./workspace-data";

type Draft = { content: JSONContent; editable: boolean; revision: number; filename: string };
type SourcePath = `/documents/${string}/sources/${string}`;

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

function useDraftSave(path: SourcePath, initialRevision: number) {
  const revision = useRef(initialRevision);
  const queued = useRef<JSONContent | null>(null);
  const attempt = useRef<JSONContent | null>(null);
  const sending = useRef(false);
  const paused = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [status, setStatus] = useState("Saved");
  const [error, setError] = useState("");
  const flush = useCallback(async () => {
    if (sending.current || paused.current) return;
    sending.current = true;
    try {
      while (attempt.current || queued.current) {
        if (!attempt.current) {
          attempt.current = queued.current;
          queued.current = null;
        }
        setStatus("Saving…");
        const result = await apiFetch<{ revision: number }>(`${path}/editor-content`, jsonRequest("PUT", {
          expected_revision: revision.current, content: attempt.current,
        }));
        revision.current = result.revision;
        attempt.current = null;
      }
      setStatus("Saved");
    } catch (cause) {
      // A rejected snapshot can be corrected by editing. Keep the exact snapshot
      // for a network retry, since the server may already have committed it.
      if (cause instanceof ApiError && cause.status === 422) {
        queued.current ??= attempt.current;
        attempt.current = null;
      } else {
        paused.current = true;
      }
      setError(message(cause));
      setStatus("Save failed");
    } finally {
      sending.current = false;
    }
  }, [path]);

  useEffect(() => {
    function guard(event: BeforeUnloadEvent) {
      if (queued.current || attempt.current) { event.preventDefault(); event.returnValue = ""; }
    }
    window.addEventListener("beforeunload", guard);
    return () => { window.removeEventListener("beforeunload", guard); clearTimeout(timer.current); };
  }, []);

  function changed(content: JSONContent) {
    queued.current = content;
    if (paused.current) return;
    setError("");
    setStatus("Unsaved changes");
    clearTimeout(timer.current);
    timer.current = setTimeout(flush, 600);
  }
  function retry() {
    paused.current = false;
    setError("");
    void flush();
  }
  return { changed, status, error, retry, revision };
}

function DocumentEditor({ draft, path, version }: { draft: Draft; path: SourcePath; version: string }) {
  const save = useDraftSave(path, draft.revision);
  const download = useAction();
  const editor = useEditor({
    extensions: [formatting, simpleItem, wordHeading, UniqueID.configure({
      attributeName: "blockId", types: ["paragraph", "heading"], updateDocument: draft.editable,
    })],
    content: draft.content,
    editable: draft.editable,
    immediatelyRender: false,
    editorProps: { attributes: { "aria-label": "Document draft", class: "draft-body" } },
    onUpdate: ({ editor }) => { if (editor.isEditable) save.changed(editor.getJSON()); },
  });

  async function exportDraft() {
    const current = save.revision.current;
    const response = await fetch(`${path}/export?expected_revision=${current}`, { cache: "no-store" });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || "Export failed.");
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = draft.filename.replace(/\.docx$/i, "") + `-draft-r${current}.docx`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  return <main className="draft-workspace">
    <header className="draft-heading"><div><p className="eyebrow">Case document · source v{version}</p><h1>{draft.filename}</h1></div>
      <button className="primary" disabled={!editor || download.busy || save.status !== "Saved"} onClick={() => void download.run(exportDraft)}>
        <Download/>Export draft
      </button>
    </header>
    <Notice error={download.error}/>
    <div className="draft-columns">
      <section><div className="draft-label"><h2>Original source</h2><a href={`${path}/download`} download>Download original</a></div>
        <iframe title="Original Word source" sandbox="" src={`${path}/preview`}/></section>
      <section><div className="draft-label"><h2>{draft.editable ? "Editable draft" : "Case draft"}</h2>
        <span role="status">{draft.editable ? save.status : "Read only"}</span></div>
        <Notice error={save.error}/>{save.error && <button onClick={save.retry}>Retry save</button>}
        {draft.editable && editor && <div className="draft-toolbar" role="group" aria-label="Text formatting">
          <button onClick={() => editor.chain().focus().setParagraph().run()}>Paragraph</button>
          <button onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}>Heading 1</button>
          <button onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}>Heading 2</button>
          <button onClick={() => editor.chain().focus().toggleBold().run()}><b>Bold</b></button>
          <button onClick={() => editor.chain().focus().toggleItalic().run()}><i>Italic</i></button>
          <button onClick={() => editor.chain().focus().toggleBulletList().run()}>Bullets</button>
          <button onClick={() => editor.chain().focus().toggleOrderedList().run()}>Numbering</button>
        </div>}
        <EditorContent editor={editor}/>
      </section>
    </div>
    <p className="draft-note">Word export preserves body text, headings, simple lists, bold and italic. Fonts, page layout, and embedded objects can differ from the original.</p>
  </main>;
}

export function DraftWorkspace({ documentId, version }: { documentId: string; version: string }) {
  const path: SourcePath = `/documents/${documentId}/sources/${version}`;
  const [attempt, setAttempt] = useState(0);
  const {data, error} = useResource<Draft>(`${path}/editor-content`, attempt);
  if (data) return <DocumentEditor draft={data} path={path} version={version}/>;
  return <main className="loading"><FileText/>{error ? <><Notice error={error}/><button onClick={() => setAttempt(n => n+1)}>Retry</button>
    <Link href="/">Open workspace</Link></> : <p role="status">Opening document…</p>}</main>;
}

"use client";

import { useEffect, useRef, useState } from "react";
import { Download, FileInput } from "lucide-react";
import { Notice, useResource, type CaseFile, type Source } from "../workspace-data";
import { PdfViewer } from "./pdf-viewer";
import { DOCX, type PassageSet, type SourceFocus } from "./types";

function PassageView({ documentId, version, focus }: { documentId: number; version: number; focus: SourceFocus | null }) {
  const set = useResource<PassageSet>(`/documents/${documentId}/sources/${version}/passages`);
  const cited = useRef<HTMLElement | null>(null);
  const target = focus && focus.documentId === documentId && focus.version === version ? focus : null;
  useEffect(() => { cited.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [target, set.data]);
  if (set.error) return <p className="source-missing">{set.error}</p>;
  if (!set.data) return <p role="status">Opening source…</p>;
  return <div className="passages">{set.data.passages.map(passage => {
    const isCited = target?.ordinal === passage.ordinal;
    const body = isCited ? <>{passage.text.slice(0, target.start)}<mark>{passage.text.slice(target.start, target.end)}</mark>{passage.text.slice(target.end)}</> : passage.text;
    const ref = isCited ? (element: HTMLElement | null) => { cited.current = element; } : undefined;
    if (passage.kind === "heading") return <h4 key={passage.ordinal} ref={ref}>{body}</h4>;
    return <p key={passage.ordinal} ref={ref}
      className={`${passage.kind === "list_item" ? "list-passage" : ""} ${isCited ? "cited" : ""}`}>{body}</p>;
  })}</div>;
}

/**
 * Shows any case document's original, at any version, beside the draft. The review table
 * opens exactly the version and sentence a value came from; an older version stays
 * readable and is labelled "Older version".
 */
export function SourcePanel({ matterId, draftDocumentId, focus, canImport, onImport }: {
  matterId: number; draftDocumentId: number; focus: SourceFocus | null;
  canImport: boolean; onImport: (version: number) => void;
}) {
  const documents = useResource<CaseFile[]>(`/matters/${matterId}/documents`);
  const [choice, setChoice] = useState<{ documentId: number; version: number | null }>({ documentId: draftDocumentId, version: null });
  const focusKey = focus ? `${focus.documentId}:${focus.version}:${focus.ordinal}:${focus.start}` : "";
  const [seenFocus, setSeenFocus] = useState(focusKey);
  if (focusKey !== seenFocus) {
    setSeenFocus(focusKey);
    if (focus) setChoice({ documentId: focus.documentId, version: focus.version });
  }
  const versions = useResource<Source[]>(`/documents/${choice.documentId}/sources`);
  const latest = versions.data?.at(-1);
  const version = choice.version ?? latest?.version;
  const source = versions.data?.find(item => item.version === version);
  const path = `/documents/${choice.documentId}/sources/${version}`;
  const focusHere = focus && focus.documentId === choice.documentId && focus.version === version ? focus : null;

  return <section className="source-pane" aria-label="Original sources">
    <div className="pane-head">
      <h2>Sources</h2>
      <label>Document<select value={choice.documentId} onChange={e => setChoice({ documentId: Number(e.target.value), version: null })}>
        {documents.data?.map(file => <option key={file.id} value={file.id}>{file.title}</option>)}
      </select></label>
      <label>Version<select value={version ?? ""} onChange={e => setChoice({ ...choice, version: Number(e.target.value) })}>
        {versions.data?.slice().reverse().map(item => <option key={item.version} value={item.version}>
          v{item.version}{item.version === latest?.version ? " (current)" : " (older)"}</option>)}
      </select></label>
    </div>
    <Notice error={documents.error || versions.error}/>
    {source && <div className="source-meta">
      <span>{source.original_filename}</span>
      {latest && source.version !== latest.version && <span className="badge warn">Older version</span>}
      <a href={`${path}/download`} download><Download/>Original</a>
      {canImport && source.media_type === DOCX && choice.documentId === draftDocumentId &&
        <button onClick={() => onImport(source.version)}><FileInput/>Import v{source.version} into draft</button>}
    </div>}
    {focusHere && <blockquote className="cited-callout">
      <small>Cited sentence · v{focusHere.version}{focusHere.page ? ` · page ${focusHere.page}` : ""}</small>
      {focusHere.sentence}
    </blockquote>}
    <div className="source-body">
      {!source ? (!versions.error && <p role="status">Loading versions…</p>)
        : source.media_type === DOCX ? <PassageView documentId={choice.documentId} version={source.version} focus={focusHere}/>
        : <PdfViewer url={`${path}/preview`} page={focusHere?.page ?? null} highlight={focusHere?.sentence ?? null}/>}
    </div>
  </section>;
}

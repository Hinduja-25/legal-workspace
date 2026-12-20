"use client";

import { useState } from "react";
import { FileSearch, PencilLine } from "lucide-react";
import { apiFetch, jsonRequest } from "@/lib/api";
import { Notice, useAction, useResource } from "../workspace-data";
import type { SourceFocus } from "./types";

type Citation = { ordinal: number; page: number | null; heading: string | null; sentence: string; start: number; end: number };
type Entry = {
  document_id: number; document_title: string; source_version: number; filename: string; is_current: boolean;
  version_label: string | null; available: boolean; availability_label: string | null;
  outcome: "value" | "stated_unknown" | "not_found" | "ambiguous" | "unavailable"; outcome_label: string;
  value_text: string | null; qualifier: string | null; candidates: string[]; citations: Citation[];
};
type Correction = { id: number; value_text: string; note: string; author: string; created_at: string; label: string; approved: boolean };
type FieldRow = {
  field: "effective_date" | "liability_cap" | "notice_period"; label: string; status: string; status_label: string;
  entries: Entry[]; correction: Correction | null; corrections: Correction[];
};
type Table = { documents: { id: number; title: string }[]; selected_document_ids: number[]; fields: FieldRow[] };

const STATUS_CLASS: Record<string, string> = {
  different: "danger", needs_review: "warn", partial: "warn", unknown: "warn", consistent: "ok", no_sources: "info",
};
const PLACEHOLDER: Record<FieldRow["field"], string> = {
  effective_date: "15 June 2027", liability_cap: "INR 4,000,000", notice_period: "30 days",
};

function CorrectionForm({ matterId, field, done }: { matterId: number; field: FieldRow["field"]; done: () => void }) {
  const action = useAction();
  return <form className="inline-form correction-form" onSubmit={e => {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    void action.run(async () => {
      await apiFetch(`/matters/${matterId}/corrections`, jsonRequest("POST", { field, value: data.get("value"), note: data.get("note") }));
      form.reset();
      done();
    });
  }}>
    <label>Lawyer correction<input name="value" placeholder={PLACEHOLDER[field]} required maxLength={200}/></label>
    <label>Reason<input name="note" maxLength={1000}/></label>
    <button disabled={action.busy}><PencilLine/>Record</button>
    <Notice error={action.error}/>
  </form>;
}

/**
 * Effective date, liability cap and notice period across the chosen documents. Every
 * value links to the version and sentence it came from. Missing values are shown as
 * unknown (never 0 days), and lawyer corrections are shown separately from document
 * values and are not approvals.
 */
export function ReviewTable({ matterId, canCorrect, onShowSource }: {
  matterId: number; canCorrect: boolean; onShowSource: (focus: SourceFocus) => void;
}) {
  const storageKey = `review-documents:${matterId}`;
  const [selected, setSelected] = useState<number[]>(() => {
    try { return JSON.parse(localStorage.getItem(storageKey) ?? "[]"); } catch { return []; }
  });
  const [version, setVersion] = useState(0);
  const [correcting, setCorrecting] = useState<string | null>(null);
  const query = selected.map(id => `document_ids=${id}`).join("&");
  const table = useResource<Table>(`/matters/${matterId}/review-table?${query}`, version);

  function toggle(id: number) {
    const next = selected.includes(id) ? selected.filter(item => item !== id) : [...selected, id];
    setSelected(next);
    localStorage.setItem(storageKey, JSON.stringify(next));
  }

  return <div className="review-table">
    <fieldset className="review-docs"><legend>Compare these documents</legend>
      {table.data?.documents.map(doc => <label key={doc.id} className="check">
        <input type="checkbox" checked={selected.includes(doc.id)} onChange={() => toggle(doc.id)}/>{doc.title}</label>)}
    </fieldset>
    <Notice error={table.error}/>
    {!table.data && !table.error && <p role="status">Checking sources…</p>}
    {table.data && selected.length === 0 && <p className="muted">Choose documents to compare, for example the agreement and the commercial terms.</p>}
    {table.data && selected.length > 0 && table.data.fields.map(row => <article key={row.field} className="finding">
      <header><h3>{row.label}</h3><span className={`badge ${STATUS_CLASS[row.status] ?? "info"}`}>{row.status_label}</span></header>
      <ul>{[...row.entries].sort((a, b) => Number(b.is_current) - Number(a.is_current)).map(entry =>
        <li key={`${entry.document_id}-${entry.source_version}`} className={entry.is_current ? "" : "older"}>
          <div className="entry-source">
            <strong>{entry.document_title}</strong> <small>v{entry.source_version}</small>
            {entry.version_label && <span className="badge warn">{entry.version_label}</span>}
            {entry.availability_label && <span className="badge danger">{entry.availability_label}</span>}
          </div>
          <div className={`entry-value outcome-${entry.outcome}`}>{entry.outcome_label}
            {entry.candidates.length > 0 && <small> ({entry.candidates.join(" / ")})</small>}</div>
          {entry.citations.map((citation, index) => <button key={index} className="text-button cite"
            onClick={() => onShowSource({ documentId: entry.document_id, version: entry.source_version, ordinal: citation.ordinal,
              start: citation.start, end: citation.end, page: citation.page, sentence: citation.sentence })}>
            <FileSearch/>{citation.heading ? `${citation.heading}: ` : ""}“{citation.sentence}”{citation.page ? ` (p. ${citation.page})` : ""}
          </button>)}
        </li>)}</ul>
      {row.correction && <div className="correction">
        <span className="badge info">{row.correction.label}</span>
        <p><strong>{row.correction.value_text}</strong> — {row.correction.author}, {new Date(row.correction.created_at).toLocaleString()}
          {row.correction.note && <><br/><small>{row.correction.note}</small></>}</p>
        {row.corrections.length > 1 && <small>{row.corrections.length - 1} earlier correction(s): {row.corrections.slice(1).map(c => `${c.value_text} (${c.author})`).join(", ")}</small>}
      </div>}
      {canCorrect && (correcting === row.field
        ? <CorrectionForm matterId={matterId} field={row.field} done={() => { setCorrecting(null); setVersion(v => v + 1); }}/>
        : <button className="text-button" onClick={() => setCorrecting(row.field)}>Enter a correction</button>)}
    </article>)}
  </div>;
}

import type { JSONContent } from "@tiptap/react";
import type { Role } from "../workspace-data";

export type RevisionMeta = {
  id: string;
  number: number;
  kind: "import" | "edit" | "source_import" | "restore" | "merge" | "ai";
  branch_id: string;
  author: string;
  change_note: string;
  created_at: string;
  parent_ids: string[];
  content_hash: string;
  source_version: number | null;
};

export type BranchInfo = { id: string; name: string; document_id: number; head_revision_id: string; head_number: number };

export type DraftState = {
  branch: BranchInfo;
  document: { id: number; title: string; matter_id: number };
  role: Role;
  can_edit: boolean;
  can_comment: boolean;
  can_correct: boolean;
  head: RevisionMeta;
  content: JSONContent;
};

export type AnchorStatus = "attached" | "moved" | "text_changed" | "unresolved";

export type CommentItem = {
  id: string;
  revision_id: string;
  revision_number: number;
  block_id: string;
  quote: string | null;
  start_offset: number | null;
  end_offset: number | null;
  body: string;
  status: "open" | "resolved";
  author: string;
  created_at: string;
  resolved_by: string | null;
  resolved_at: string | null;
  anchor: { status: AnchorStatus; label: string; block_index: number | null; hint: { block_id: string; text: string } | null };
};

/** A place in an original source the user wants to see (from the review table). */
export type SourceFocus = {
  documentId: number;
  version: number;
  ordinal: number;
  start: number;
  end: number;
  page: number | null;
  sentence: string;
};

export type Passage = { ordinal: number; page: number | null; kind: "heading" | "paragraph" | "list_item"; heading: string | null; text: string };

export type PassageSet = {
  document_id: number;
  version: number;
  latest_version: number;
  is_latest: boolean;
  filename: string;
  media_type: string;
  passages: Passage[];
};

/** What the user selected in the draft, ready to be commented on. */
export type CommentTarget = { blockId: string; quote: string | null; start: number | null; end: number | null };

export const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

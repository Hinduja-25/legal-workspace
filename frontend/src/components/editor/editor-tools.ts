import { Extension, type Editor } from "@tiptap/react";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import type { CommentItem, CommentTarget } from "./types";

/** Find the paragraph/heading with this stable block ID. */
export function findBlock(doc: PMNode, blockId: string): { node: PMNode; pos: number } | null {
  let found: { node: PMNode; pos: number } | null = null;
  doc.descendants((node, pos) => {
    if (found) return false;
    if (node.isTextblock && node.attrs.blockId === blockId) {
      found = { node, pos };
      return false;
    }
    return true;
  });
  return found;
}

/** Document position of a character offset inside a block's text (hard breaks count as nothing). */
function offsetToPos(block: PMNode, blockPos: number, offset: number): number {
  let remaining = offset;
  let result = blockPos + block.nodeSize - 1;
  let done = false;
  block.descendants((child, pos) => {
    if (done || !child.isText) return !done;
    const length = child.text!.length;
    if (remaining <= length) {
      result = blockPos + 1 + pos + remaining;
      done = true;
    } else {
      remaining -= length;
    }
    return false;
  });
  return result;
}

type MarkInput = { comments: CommentItem[]; active: string | null };
type MarkState = MarkInput & { decorations: DecorationSet };
const commentsKey = new PluginKey<MarkState>("comment-marks");

function buildMarks(doc: PMNode, { comments, active: activeId }: MarkInput) {
  const decorations: Decoration[] = [];
  for (const comment of comments) {
    if (comment.status !== "open") continue;
    const block = findBlock(doc, comment.block_id);
    if (!block) continue;
    const active = activeId === comment.id ? " active" : "";
    const text = block.node.textBetween(0, block.node.content.size, "", "");
    const at = comment.quote ? text.indexOf(comment.quote) : -1;
    if (comment.quote && at >= 0) {
      decorations.push(Decoration.inline(
        offsetToPos(block.node, block.pos, at), offsetToPos(block.node, block.pos, at + comment.quote.length),
        { class: `comment-mark${active}`, "data-comment-id": comment.id },
      ));
    } else {
      decorations.push(Decoration.node(block.pos, block.pos + block.node.nodeSize,
        { class: `comment-block${active}` }));
    }
  }
  return DecorationSet.create(doc, decorations);
}

/**
 * Highlights open comments in the draft: the quoted passage when it is still present,
 * otherwise the whole paragraph. Comments whose paragraph was deleted are shown only in
 * the comments panel, never attached to other text. The comment list is passed in with
 * {@link showCommentMarks}.
 */
export const commentMarks = Extension.create({
  name: "commentMarks",
  addProseMirrorPlugins() {
    return [new Plugin<MarkState>({
      key: commentsKey,
      state: {
        init: (_, state) => ({ comments: [], active: null, decorations: DecorationSet.create(state.doc, []) }),
        apply: (tr, old, _, state) => {
          const input: MarkInput | undefined = tr.getMeta(commentsKey);
          if (input) return { ...input, decorations: buildMarks(state.doc, input) };
          return tr.docChanged ? { ...old, decorations: buildMarks(state.doc, old) } : old;
        },
      },
      props: { decorations: state => commentsKey.getState(state)?.decorations },
    })];
  },
});

export function showCommentMarks(editor: Editor, comments: CommentItem[], active: string | null) {
  editor.view.dispatch(editor.state.tr.setMeta(commentsKey, { comments, active }));
}

/**
 * The current selection as a comment target. Uses the browser selection so read-only
 * reviewers (whose editor is not editable) can also select text to comment on.
 */
export function selectionTarget(editor: Editor): CommentTarget | { error: string } {
  const { view, state } = editor;
  let from = state.selection.from;
  let to = state.selection.to;
  const dom = window.getSelection();
  if (dom && dom.rangeCount && dom.anchorNode && dom.focusNode && view.dom.contains(dom.anchorNode) && view.dom.contains(dom.focusNode)) {
    const a = view.posAtDOM(dom.anchorNode, dom.anchorOffset);
    const b = view.posAtDOM(dom.focusNode, dom.focusOffset);
    from = Math.min(a, b);
    to = Math.max(a, b);
  }
  const $from = state.doc.resolve(from);
  const $to = state.doc.resolve(to);
  const block = $from.parent;
  if (!block.isTextblock || !block.attrs.blockId) return { error: "Place the cursor in a paragraph first." };
  if ($to.parent !== block) return { error: "Select text within one paragraph." };
  if (from === to) return { blockId: block.attrs.blockId, quote: null, start: null, end: null };
  const blockStart = $from.start();
  const start = state.doc.textBetween(blockStart, from, "", "").length;
  const quote = state.doc.textBetween(from, to, "", "");
  if (!quote.trim()) return { blockId: block.attrs.blockId, quote: null, start: null, end: null };
  return { blockId: block.attrs.blockId, quote, start, end: start + quote.length };
}

/** Scroll the draft to a block (works in read-only mode too). */
export function scrollToBlock(editor: Editor, blockId: string) {
  const block = findBlock(editor.state.doc, blockId);
  if (!block) return false;
  const element = editor.view.nodeDOM(block.pos);
  if (element instanceof HTMLElement) element.scrollIntoView({ block: "center", behavior: "smooth" });
  return true;
}

/**
 * Move the top-level block under the cursor up or down by one. The node is moved as-is,
 * so its block ID (and therefore its comments) moves with it.
 */
export function moveBlock(editor: Editor, direction: -1 | 1) {
  const { state } = editor;
  const $from = state.selection.$from;
  if ($from.depth < 1) return false;
  const index = $from.index(0);
  const target = index + direction;
  if (target < 0 || target >= state.doc.childCount) return false;
  const node = state.doc.child(index);
  const start = $from.before(1);
  const end = start + node.nodeSize;
  const offset = state.selection.from - start;
  const tr = state.tr;
  if (direction === -1) {
    const previousStart = start - state.doc.child(target).nodeSize;
    tr.delete(start, end).insert(previousStart, node);
    tr.setSelection(TextSelection.near(tr.doc.resolve(previousStart + offset)));
  } else {
    const afterNext = end + state.doc.child(target).nodeSize;
    tr.delete(start, end);
    const insertAt = tr.mapping.map(afterNext);
    tr.insert(insertAt, node);
    tr.setSelection(TextSelection.near(tr.doc.resolve(insertAt + offset)));
  }
  editor.view.dispatch(tr.scrollIntoView());
  return true;
}

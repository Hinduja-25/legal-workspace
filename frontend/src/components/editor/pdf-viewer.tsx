"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";

type PdfModule = typeof import("pdfjs-dist");
let pdfjs: Promise<PdfModule> | null = null;

function loadPdfjs() {
  pdfjs ??= import("pdfjs-dist").then(module => {
    // Served from public/ (copied by scripts/copy-pdf-worker.mjs).
    module.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
    return module;
  });
  return pdfjs;
}

const normalise = (text: string) => text.replace(/\s+/g, " ").trim().toLowerCase();

/** Mark text-layer spans that contain a run of at least four words from the cited sentence. */
function highlightSentence(container: HTMLElement, sentence: string) {
  const words = normalise(sentence).split(" ");
  const windows = words.length < 4 ? [words.join(" ")] :
    words.slice(0, words.length - 3).map((_, i) => words.slice(i, i + 4).join(" "));
  let first: HTMLElement | null = null;
  container.querySelectorAll<HTMLElement>("span").forEach(span => {
    const text = normalise(span.textContent ?? "");
    if (text.length < 3) return;
    if (windows.some(window => text.includes(window)) || normalise(sentence).includes(text)) {
      span.classList.add("pdf-hit");
      first ??= span;
    }
  });
  (first as HTMLElement | null)?.scrollIntoView({ block: "center", behavior: "smooth" });
}

export function PdfViewer({ url, page: requestedPage, highlight }: {
  url: string; page: number | null; highlight: string | null;
}) {
  const [pdf, setPdf] = useState<{ url: string; doc?: PDFDocumentProxy; error?: string }>({ url });
  const [scale, setScale] = useState(1.15);
  const focusKey = `${requestedPage}|${highlight}`;
  const [nav, setNav] = useState({ key: focusKey, page: requestedPage ?? 1 });
  if (nav.key !== focusKey) setNav({ key: focusKey, page: requestedPage ?? nav.page });
  const page = nav.page;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const textRef = useRef<HTMLDivElement>(null);
  const doc = pdf.url === url ? pdf.doc : undefined;
  const error = pdf.url === url ? pdf.error : undefined;

  useEffect(() => {
    let cancelled = false;
    let task: { destroy: () => Promise<void> } | undefined;
    (async () => {
      const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) throw new Error(response.status === 503 ? "Source unavailable" : "This source cannot be opened.");
      const lib = await loadPdfjs();
      if (cancelled) return;
      const loading = lib.getDocument({ data: new Uint8Array(await response.arrayBuffer()) });
      task = loading;
      const loaded = await loading.promise;
      if (!cancelled) setPdf({ url, doc: loaded });
    })().catch(cause => { if (!cancelled) setPdf({ url, error: cause instanceof Error ? cause.message : "Source unavailable" }); });
    return () => { cancelled = true; void task?.destroy(); };
  }, [url]);

  useEffect(() => {
    if (!doc || !canvasRef.current || !textRef.current) return;
    let cancelled = false;
    const canvas = canvasRef.current;
    const layer = textRef.current;
    let renderTask: { cancel: () => void; promise: Promise<void> } | undefined;
    (async () => {
      const lib = await loadPdfjs();
      const pdfPage = await doc.getPage(Math.min(Math.max(page, 1), doc.numPages));
      if (cancelled) return;
      const viewport = pdfPage.getViewport({ scale });
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.floor(viewport.width * ratio);
      canvas.height = Math.floor(viewport.height * ratio);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      renderTask = pdfPage.render({ canvas, viewport, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] });
      await renderTask.promise;
      if (cancelled) return;
      layer.replaceChildren();
      layer.style.setProperty("--total-scale-factor", String(scale));
      await new lib.TextLayer({ textContentSource: await pdfPage.getTextContent(), container: layer, viewport }).render();
      if (!cancelled && highlight) highlightSentence(layer, highlight);
    })().catch(() => { /* a cancelled render rejects; nothing to show */ });
    return () => { cancelled = true; renderTask?.cancel(); };
  }, [doc, page, scale, highlight]);

  if (error) return <p className="source-missing">{error}</p>;
  if (!doc) return <p role="status">Opening PDF…</p>;
  const go = (next: number) => setNav({ key: focusKey, page: Math.min(Math.max(next, 1), doc.numPages) });
  return <div className="pdf-viewer">
    <div className="pdf-controls" role="group" aria-label="PDF navigation">
      <button className="icon-button" aria-label="Previous page" disabled={page <= 1} onClick={() => go(page - 1)}><ChevronLeft/></button>
      <span>Page {page} of {doc.numPages}</span>
      <button className="icon-button" aria-label="Next page" disabled={page >= doc.numPages} onClick={() => go(page + 1)}><ChevronRight/></button>
      <button className="icon-button" aria-label="Zoom out" disabled={scale <= 0.6} onClick={() => setScale(s => Math.round((s - 0.15) * 100) / 100)}><ZoomOut/></button>
      <span>{Math.round(scale * 100)}%</span>
      <button className="icon-button" aria-label="Zoom in" disabled={scale >= 2.5} onClick={() => setScale(s => Math.round((s + 0.15) * 100) / 100)}><ZoomIn/></button>
    </div>
    <div className="pdf-scroll"><div className="pdf-page">
      <canvas ref={canvasRef}/>
      <div ref={textRef} className="textLayer"/>
    </div></div>
  </div>;
}

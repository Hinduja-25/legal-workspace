import { notFound } from "next/navigation";
import { EditorWorkspace } from "@/components/editor/editor-workspace";

type Query = Promise<Record<string, string | string[] | undefined>>;

export default async function EditorPage({ searchParams }: { searchParams: Query }) {
  const { document } = await searchParams;
  if (typeof document !== "string" || !/^[1-9]\d*$/.test(document)) notFound();
  return <EditorWorkspace key={document} documentId={document}/>;
}

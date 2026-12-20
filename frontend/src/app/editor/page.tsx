import { notFound } from "next/navigation";
import { DraftWorkspace } from "@/components/document-editor";

type Query = Promise<Record<string, string | string[] | undefined>>;

export default async function EditorPage({ searchParams }: { searchParams: Query }) {
  const { document, version } = await searchParams;
  if (typeof document !== "string" || typeof version !== "string" ||
      !/^[1-9]\d*$/.test(document) || !/^[1-9]\d*$/.test(version)) notFound();
  return <DraftWorkspace key={document + "/" + version} documentId={document} version={version}/>;
}

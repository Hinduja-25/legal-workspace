
import { FolderOpen } from "lucide-react";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";

export default function Home() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FolderOpen aria-hidden="true" className="size-5" />
            Legal Workspace
          </CardTitle>
        </CardHeader>
      </Card>
    </main>
  );
}

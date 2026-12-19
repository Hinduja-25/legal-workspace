import { NextResponse, type NextRequest } from "next/server";

const MAX_UPLOAD_REQUEST_BYTES = 11 * 1024 * 1024;

export function proxy(request: NextRequest) {
  const contentLength = request.headers.get("content-length");
  if (request.method === "POST" && contentLength !== null) {
    const length = Number(contentLength);
    if (!Number.isSafeInteger(length) || length < 0) {
      return NextResponse.json({ detail: "Invalid content length" }, { status: 400 });
    }
    if (length > MAX_UPLOAD_REQUEST_BYTES) {
      return NextResponse.json(
        { detail: "The upload request exceeds 11 MiB" },
        { status: 413 },
      );
    }
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/matters/:matterId/documents", "/documents/:documentId/sources"],
};

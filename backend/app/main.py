from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.activity import router as activity_router
from app.auth import router as auth_router
from app.comments import router as comments_router
from app.editor_api import router as editor_router
from app.evidence import router as evidence_router
from app.files import router as files_router
from app.team import router as team_router
from app.workspace import router as workspace_router

app = FastAPI(title="Legal Workspace API")
app.include_router(auth_router)
app.include_router(workspace_router)
app.include_router(team_router)
app.include_router(files_router)
app.include_router(editor_router)
app.include_router(comments_router)
app.include_router(evidence_router)
app.include_router(activity_router)



@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    # Allow multipart overhead above the 10 MiB per-file limit.
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            request_size = int(content_length)
        except ValueError:
            return JSONResponse({"detail": "Invalid content length"}, status_code=400)
        if request_size < 0:
            return JSONResponse({"detail": "Invalid content length"}, status_code=400)
        if request_size > 11 * 1024 * 1024:
            return JSONResponse({"detail": "The upload request exceeds 11 MiB"}, status_code=413)
    return await call_next(request)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
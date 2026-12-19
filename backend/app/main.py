from fastapi import FastAPI

from app.auth import router as auth_router
from app.team import router as team_router
from app.workspace import router as workspace_router

app = FastAPI(title="Legal Workspace API")
app.include_router(auth_router)
app.include_router(workspace_router)
app.include_router(team_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
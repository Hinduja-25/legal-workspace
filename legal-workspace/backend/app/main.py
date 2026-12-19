from fastapi import FastAPI

app = FastAPI(title="Legal Workspace API")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
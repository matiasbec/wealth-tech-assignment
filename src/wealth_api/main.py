from fastapi import FastAPI

from wealth_api.api.routes import router

app = FastAPI(title="Wealth Search API", version="0.1.0")
app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    """Report API liveness independently of database availability."""
    return {"status": "ok"}

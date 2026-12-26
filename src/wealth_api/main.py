from fastapi import FastAPI

app = FastAPI(title="Wealth Search API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """Report API liveness independently of database availability."""
    return {"status": "ok"}

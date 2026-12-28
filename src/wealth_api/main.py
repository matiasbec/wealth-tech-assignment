from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from wealth_api.api.auth import BasicAuthMiddleware
from wealth_api.api.routes import router
from wealth_api.application.documents import CHUNK_TOKENS, OVERLAP_TOKENS
from wealth_api.config import configured_basic_auth, configured_model
from wealth_api.infrastructure.embeddings import BgeEncoder
from wealth_api.infrastructure.query_expansion import PydanticQueryExpander
from wealth_api.infrastructure.summaries import PydanticDocumentSummarizer


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    app.state.encoder = BgeEncoder(
        Path("model"), chunk_tokens=CHUNK_TOKENS, overlap=OVERLAP_TOKENS
    )
    model = configured_model()
    app.state.expander = PydanticQueryExpander(model) if model else None
    app.state.summarizer = PydanticDocumentSummarizer(model) if model else None
    yield


DEMO = Path(__file__).parent / "api" / "demo"


def create_app() -> FastAPI:
    app = FastAPI(
        title="Wealth Search API",
        version="0.1.0",
        description="[Open the interactive document summary viewer](/demo)",
        lifespan=lifespan,
    )
    credentials = configured_basic_auth()
    if credentials is not None:
        username, password = credentials
        app.add_middleware(BasicAuthMiddleware, username=username, password=password)

    app.include_router(router)
    app.mount("/demo/assets", StaticFiles(directory=DEMO), name="demo-assets")

    @app.get("/demo", include_in_schema=False)
    def demo() -> FileResponse:
        return FileResponse(DEMO / "index.html")

    @app.get("/health")
    def health() -> dict[str, str]:
        """Report API liveness independently of database availability."""
        return {"status": "ok"}

    return app


app = create_app()

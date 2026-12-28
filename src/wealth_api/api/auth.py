from base64 import b64encode
from secrets import compare_digest

from fastapi.responses import JSONResponse
from fastapi.security.utils import get_authorization_scheme_param
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send


class BasicAuthMiddleware:
    """Authenticate HTTP requests before routing, including docs and static files."""

    def __init__(self, app: ASGIApp, *, username: str, password: str) -> None:
        self.app = app
        self.expected = b64encode(f"{username}:{password}".encode())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scheme, token = get_authorization_scheme_param(
                Headers(scope=scope).get("authorization")
            )
            if scheme.lower() != "basic" or not compare_digest(
                token.encode(), self.expected
            ):
                response = JSONResponse(
                    {"detail": "Not authenticated"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Basic realm="Wealth Search", charset="UTF-8"'
                    },
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

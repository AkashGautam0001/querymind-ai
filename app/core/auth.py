import secrets

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings

_PUBLIC_PATHS = {"/health/live", "/health/ready", "/"}


class APIKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        settings = get_settings()
        if not settings.api_key or request.url.path in _PUBLIC_PATHS:
            return await call_next(request)

        # Raising HTTPException inside middleware bypasses FastAPI's
        # exception handlers and surfaces as a 500, so return the 401 directly.
        provided = request.headers.get("X-API-Key", "")
        if not secrets.compare_digest(provided, settings.api_key):
            return JSONResponse(
                status_code=401, content={"detail": "Invalid or missing API key"}
            )

        return await call_next(request)

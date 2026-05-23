"""FastAPI control plane for Razor Agent — modular routers."""

from __future__ import annotations

import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from razor.api.routes import control, guard, tenant, billing, gateway, metrics, heal, streaming, websocket
from razor.gateway.proxy import router as proxy_router

app = FastAPI(title="Razor Agent Control Plane", version="0.4.0")
app.mount("/ui", StaticFiles(directory="razor/api/static", html=True), name="static")

# CORS: read allowed origins from env, default to localhost only
_cors_origins_raw = os.environ.get("RAZOR_CORS_ORIGINS", "http://localhost:3000,http://localhost:8787")
_cors_origins = [o.strip() for o in _cors_origins_raw.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "X-Razor-Key", "X-Request-Id"],
)

app.include_router(control.router)
app.include_router(guard.router)
app.include_router(tenant.router)
app.include_router(billing.router)
app.include_router(gateway.router)
app.include_router(metrics.router)
app.include_router(heal.router)
app.include_router(streaming.router)
app.include_router(websocket.router)
app.include_router(proxy_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.4.0"}


def create_app() -> FastAPI:
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("razor.api.server:app", host="0.0.0.0", port=8787, reload=False)

"""FastAPI control plane for Razor Agent — modular routers."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from razor.api.routes import control, guard, tenant, billing, gateway

app = FastAPI(title="Razor Agent Control Plane", version="0.2.0")
app.mount("/ui", StaticFiles(directory="razor/api/static", html=True), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://*.devinapps.com", "http://*.devinapps.com", "http://localhost:*"],
    allow_origin_regex=r"https?://.*\.devinapps\.com$|http://localhost:\d+$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(control.router)
app.include_router(guard.router)
app.include_router(tenant.router)
app.include_router(billing.router)
app.include_router(gateway.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def create_app() -> FastAPI:
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("razor.api.server:app", host="0.0.0.0", port=8787, reload=False)

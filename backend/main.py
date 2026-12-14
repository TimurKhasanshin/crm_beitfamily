import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from config import settings
from database import Base, engine
from routers import auth, clients, leases, properties, settings as settings_router, showings, stats, tasks
from routers import admin as admin_router
from routers import leads as leads_router
from routers import feed as feed_router
from routers import whatsapp as whatsapp_router

# Create tables on startup (use Alembic in production)
Base.metadata.create_all(bind=engine)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.normpath(os.path.join(BASE_DIR, "..", "frontend"))

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "https://beitcrm-demo.digitalev.cloud",
        "https://crm.beitfamily.co.il",
        "http://crm.beitfamily.co.il",
        "null",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(properties.router)
app.include_router(clients.router)
app.include_router(showings.router)
app.include_router(stats.router)
app.include_router(tasks.router)
app.include_router(leases.router)
app.include_router(settings_router.router)
app.include_router(admin_router.router)
app.include_router(leads_router.router)
app.include_router(leads_router.interests_router)
app.include_router(feed_router.router)
app.include_router(whatsapp_router.router)

@app.get("/health", tags=["health"])
def health():
    return {"status": "ok", "app": settings.app_name}

@app.get("/.well-known/assetlinks.json", include_in_schema=False)
def assetlinks():
    """Digital Asset Links для TWA/APK (PWABuilder). Содержимое — в backend/assetlinks.json."""
    path = os.path.join(BASE_DIR, "assetlinks.json")
    if os.path.exists(path):
        return FileResponse(path, media_type="application/json")
    return JSONResponse([], status_code=404)

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/app/agent/")

# Serve frontend (agent UI + admin.html)
app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

# Serve uploaded property photos (/media/...)
import storage  # noqa: E402
os.makedirs(storage.MEDIA_DIR, exist_ok=True)
app.mount("/media", StaticFiles(directory=storage.MEDIA_DIR), name="media")
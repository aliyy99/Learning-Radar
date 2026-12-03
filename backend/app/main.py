"""Learning Radar — FastAPI application."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .database import init_db
from .routes import answers, assessments, classes, dashboard, diagnosis, document_import, students
from .services.ai_service import ai_status

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("learning_radar")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Learning Radar API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin, "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    logger.exception("Unexpected error: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred."})


for r in (
    classes.router, students.router, assessments.router, answers.router, diagnosis.router, dashboard.router,
    document_import.router,
):
    app.include_router(r)


@app.get("/api/health")
def health():
    # Only whether AI is available — the configured model names are not exposed.
    status = ai_status()
    return {"status": "ok", "llm": {k: status[k] for k in ("provider", "enabled", "issue")}}

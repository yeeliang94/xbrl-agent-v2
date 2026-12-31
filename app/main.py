"""The FastAPI app: `/api/*` routes, the job worker and the built browser app.

Start it with `venv/bin/python -m app.main` (port 8100, or PORT from `.env`). On Azure the
App Service's startup command runs `uvicorn server:app` (see `server.py`).
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from app import body_limit, db, request_errors, security_headers
from app.db import copies, location
from app.auth import admin_routes, middleware, routes as auth_routes, startup as auth_startup
from app.auth.deps import require_admin
from app.auth.sso import routes as firm_account_routes
from app.catalog import loader as catalogue
from app.documents import routes as documents_routes
from app.figures import routes as figures_routes
from app.filing import routes as filing_routes
from app.filing.investigate import routes as placement_routes
from app.guidance import routes as guidance_routes
from app.jobs import queue, worker
from app.models import factory
from app.notes import routes as notes_routes
from app.reading import routes as reading_routes
from app.extraction import second
from app.review import rounds as review_rounds, routes as review_routes
from app.records import routes as records_routes, server_log
from app.runs import routes as runs_routes
from app.scope import routes as scope_routes
from app.scoring import routes as scoring_routes
from app.settings import routes as settings_routes
from app.utils.address import bind_host, bind_port
from app.utils.paths import PROJECT_ROOT, safe_path
from app.utils.runtime import on_azure
from app.utils.version import VERSION, deployed_commit as _deployed_commit

load_dotenv(PROJECT_ROOT / ".env")  # a real environment variable wins over .env
factory.ensure_certificate_trust()

logger = logging.getLogger(__name__)

WEB_DIST = PROJECT_ROOT / "web" / "dist"


def create_app(*, start_worker: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        os.umask(0o077)   # the database, uploads and logs are for this account only (no effect on Windows)
        server_log.setup_logging()   # daily files under the output folder, and the console
        app.state.azure_copies = on_azure()
        if app.state.azure_copies:   # before anything opens the database
            restored_from = copies.checkpoint(location.copies_dir())
            outcome = copies.restore(location.live_path(), location.copies_dir())
            logger.info("Database copies: %s.", outcome)
        db.init_db()
        await asyncio.to_thread(catalogue.load_catalogue)  # quick when the templates have not changed
        status = auth_startup.bootstrap_admin_from_env()
        if status is not None:
            logger.info("Bootstrap admin: %s", status)
        auth_startup.check_config()
        auth_startup.ensure_dev_user()
        second.clean_up()
        failed_rounds = review_rounds.recover_after_restart()   # before the queue hands their jobs back
        if failed_rounds:
            logger.info("Marked %d correction round(s) left working as failed.", failed_rounds)
        recovered = queue.recover_after_restart()
        if recovered:
            logger.info("Marked %d interrupted job(s) for retry.", recovered)
        if app.state.azure_copies:   # last: a start that failed never takes saving away
            copies.start_saving(location.live_path(), location.copies_dir(), restored_from=restored_from)
        stop = asyncio.Event()
        task = asyncio.create_task(worker.run_forever(stop)) if start_worker else None
        try:
            yield
        finally:
            stop.set()
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            await asyncio.to_thread(copies.stop)   # one last copy, once the jobs have stopped

    # No built-in API pages: nothing uses them, they would map the API for anyone without a login, and their
    # scripts from a CDN are what the page policy (app/security_headers.py) refuses.
    app = FastAPI(title="XBRL Agent v2", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    request_errors.install(app)

    @app.middleware("http")
    async def confirm_azure_write(request, call_next):
        if (not app.state.azure_copies or request.method not in ("POST", "PATCH", "PUT", "DELETE")
                or not request.url.path.startswith("/api/")):
            return await call_next(request)
        if not await asyncio.to_thread(copies.can_write):
            return JSONResponse({"detail": "The server is changing. Reload before saving."}, status_code=503)
        response = await call_next(request)
        if 200 <= response.status_code < 400 and not await copies.write_confirmed():
            return JSONResponse({"detail": "Saving could not be confirmed. Reload and check before retrying."},
                                status_code=503)
        return response

    app.middleware("http")(middleware.auth_middleware)
    app.middleware("http")(server_log.run_context)
    # The last added is the outermost: headers on every answer, then the size of what was sent, then the rest.
    app.add_middleware(body_limit.BodyLimit)
    app.add_middleware(security_headers.SecurityHeaders)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/admin/status", dependencies=[Depends(require_admin)])
    def status():
        """What is live, for checking a deploy. Admins only: the commit names the exact public code."""
        body = {"version": VERSION, "commit": _deployed_commit()}
        if (saved := copies.status()) is not None:
            body["database_copy"] = saved
        return body

    app.include_router(auth_routes.router)
    app.include_router(firm_account_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(settings_routes.router)
    app.include_router(runs_routes.router)
    app.include_router(__import__("app.runs.control_routes", fromlist=["router"]).router)   # redo, cost
    app.include_router(documents_routes.router)
    app.include_router(reading_routes.router)
    app.include_router(figures_routes.router)
    app.include_router(notes_routes.router)
    app.include_router(review_routes.router)
    app.include_router(scope_routes.router)
    app.include_router(guidance_routes.router)
    app.include_router(scoring_routes.router)
    app.include_router(placement_routes.router)
    app.include_router(filing_routes.router)
    app.include_router(records_routes.router)
    app.include_router(__import__("app.reports.routes", fromlist=["router"]).router)   # step 10
    app.include_router(__import__("app.starting.routes", fromlist=["router"]).router)   # step 10d
    app.include_router(__import__("app.issues.routes", fromlist=["router"]).router)   # go-live A2
    app.include_router(__import__("app.housekeeping.routes", fromlist=["router"]).router)   # go-live A7: connection test

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_not_found(rest: str):
        return JSONResponse(status_code=404, content={"detail": "There is no such address."})

    @app.get("/{rest:path}", include_in_schema=False)
    def browser_app(rest: str):
        return _serve_browser_app(rest)

    return app


def _serve_browser_app(rest: str):
    """A file from `web/dist` when it exists, else `index.html` (single-page
    fallback). A plain message when the browser app has not been built."""
    index = WEB_DIST / "index.html"
    if not index.is_file():
        return PlainTextResponse(
            "The browser app has not been built yet. Run `npm run build` in web/.",
        )
    if rest:
        try:
            candidate = safe_path(WEB_DIST / rest)
            if candidate.is_relative_to(WEB_DIST.resolve()) and candidate.is_file() and candidate != index.resolve():
                return FileResponse(candidate)
        except (OSError, ValueError):   # outside the folder, too long, or no name a file can have
            pass
    # The page names the build's script files, so a browser must ask for it again after an update or it
    # keeps running the old app (live check, 1 December 2026). The named files change name with each build.
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=bind_host(), port=bind_port())

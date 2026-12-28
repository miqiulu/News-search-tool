"""FastAPI 主应用：组装路由、lifespan 启动调度器、服务静态页面。"""
from __future__ import annotations

import logging
import hmac
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from . import db
from .api import router
from .config import secrets, settings
from .scheduler import shutdown_scheduler, start_scheduler
from .stock_universe import import_seed

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent / "web"
ACCESS_COOKIE = "news_tool_access"
ADMIN_COOKIE = "news_tool_admin"


class PrivateAccessMiddleware(BaseHTTPMiddleware):
    """Optional random-URL gate for public deployments.

    Local development remains open when ACCESS_TOKEN is empty. When
    configured, /access/<token> establishes an HttpOnly cookie and redirects
    to the normal app; all other pages and APIs require that cookie.
    """

    async def dispatch(self, request: Request, call_next):
        token = secrets.access_token.strip()
        path = request.url.path
        if token:
            if path == "/api/health":
                return await call_next(request)
            if path.startswith("/access/"):
                supplied = path.removeprefix("/access/").strip("/")
                if supplied and hmac.compare_digest(supplied, token):
                    response = RedirectResponse(url="/", status_code=303)
                    response.set_cookie(
                        ACCESS_COOKIE,
                        token,
                        max_age=60 * 60 * 24 * 30,
                        httponly=True,
                        secure=request.url.scheme == "https",
                        samesite="lax",
                    )
                    return response
                return PlainTextResponse("Not Found", status_code=404)
            if not (
                request.cookies.get(ACCESS_COOKIE)
                and hmac.compare_digest(request.cookies[ACCESS_COOKIE], token)
            ):
                return PlainTextResponse("Not Found", status_code=404)

        # This deployment is intentionally open: read and state-changing API
        # operations are all available without an administrator password.
        # Keep the optional ACCESS_TOKEN gate above for deployments that choose
        # to restrict the entire site separately.
        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动只初始化服务；页面打开时通过 /api/collect 触发一次采集。
    db.init_db()
    import_seed()
    start_scheduler()
    logger.info("应用启动完成")
    yield
    shutdown_scheduler()
    logger.info("应用关闭")


app = FastAPI(title="News Search Tool", lifespan=lifespan)
app.add_middleware(PrivateAccessMiddleware)
app.include_router(router)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(str(WEB_DIR / "index.html"))

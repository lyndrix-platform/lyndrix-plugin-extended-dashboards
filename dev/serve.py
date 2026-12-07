"""Local preview: the real plugin API with the demo backend and the built UI.

No Lyndrix core, no Home Assistant, no network: the API runs on an in-memory
SQLite database, ``core.api`` is replaced by the stand-in the tests use, and
every state comes from ``app/logic/demo.py``. Good for working on the UI and
for screenshots — not a way to run the plugin for real.

    pip install -r requirements-dev.txt uvicorn
    npm install && npm run build && npm run preview:build
    python dev/serve.py            # http://127.0.0.1:8765/?lang=de

    /                              the old wall dashboard (as before)
    /?overview=1                   the new runtime: list of dashboards
    /?manage=1                     management: documents, sources (&tab=sources), access (&tab=access)
                                   &doc=local/demo-haus.yaml opens the editor, &new=1 a new document
                                   git sources talk to a simulated git component (see PreviewGit); a URL
                                   containing "unreachable" fails its sync, one containing "readonly" cannot push.
                                   Path sources need STORAGE_DIR=<tmp> and a folder under <tmp>/plugins/<id>/sources.
    /?dashboard=demo-haus          a grid dashboard over the demo connector (two views)
    /?dashboard=wall               the converted wall example as a stage dashboard
    add &as=viewer                 browse as a user who may only look (cookie, stays until &as=manager)
    add &theme=light  &lang=en     light tokens, English texts
    POST /dev/host-state/light.kitchen?state=off     change a demo entity of the new runtime

The backend lead is changing the document API (writable true/false/null, rejected_content, `level` on every
issue, `warnings` on a save, 503 source_busy). Until that lands, PreviewApiShape below adds those fields to the
real answers so the management UI can be looked at in every state. `/?api=old` switches the cookie to today's
answers (no simulation), `/?api=new` back. In the new shape:
    - the git source stays "never checked" (writable null) until "check write access" runs;
    - kaputt.yaml (git) is refused and delivers its text as rejected_content, kaputt-notext.yaml without it;
    - POST /dev/git-break/garage.yaml makes the "remote" garage.yaml invalid, POST /dev/git-fix/garage.yaml
      repairs it; after a sync garage.yaml has a valid revision and a refused text at once;
    - saving or validating a dashboard text with a `view: <permission>` line yields a permission_undeclared warning;
    - POST /dev/busy?count=N lets the next N requests to documents/sources answer 503 source_busy.
The management UI is a second file, /ui_manage.js, loaded when ?manage=1 opens (like the shell serves
.../static/ui_manage.js next to ui_bundle.js). POST /dev/chunk-fail?count=N makes the next N requests for it fail,
to look at the loading error and its retry.
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests.core_stub import FakeIdentity, install_core_stub  # noqa: E402

install_core_stub()

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.router import build_plugin_router  # noqa: E402
from app.logic.demo import DemoBackend  # noqa: E402
from app.logic.service import (  # noqa: E402
    CONFIG_CHANGED_TOPIC,
    NOTICES_CHANGED_TOPIC,
    TIMERS_CHANGED_TOPIC,
    DashboardsService,
)
import app.api.router as router_module  # noqa: E402
import app.api.sources as sources_module  # noqa: E402
from app.logic import repository  # noqa: E402
from app.logic.catalog import Catalog  # noqa: E402
from app.logic.host import DashboardHost  # noqa: E402
from app.logic.sources import SourcesService  # noqa: E402
from app.model import database  # noqa: E402
from app.model.card_schema import CardRegistry  # noqa: E402
from app.testing.bus import MemoryBus  # noqa: E402
from dev.fake_jarvis import PREVIEW_TOKENS, FakeJarvis  # noqa: E402
from tests.host_support import GROUPS, USERS, HostCtx, checker_for, groups_for, settle_host  # noqa: E402

PLUGIN_ID = "lyndrix.plugin.extended_dashboards"
BUNDLE = REPO_ROOT / "app" / "ui" / "static" / "ui_bundle.js"
# The management UI: a second file the main bundle fetches on demand, from the folder it was loaded from.
MANAGE_CHUNK = REPO_ROOT / "app" / "ui" / "static" / "ui_manage.js"
HARNESS = REPO_ROOT / "dev" / ".out" / "harness.js"
LOCALES = REPO_ROOT / "locales"
EXAMPLE = REPO_ROOT / "examples" / "dashboard.example.yaml"
SHELL_CSS = REPO_ROOT / "dev" / "shell.css"
WALL = REPO_ROOT / "examples" / "dashboard.wall.yaml"

def _richer_queries() -> None:
    """Calendar and to-do answers with enough content to look at the side cards.

    The built-in demo connector answers one event and two items; the preview
    wants several days and two lists of different length. Preview only: the
    connector in ``app/`` stays as it is.
    """
    import time
    from datetime import datetime, timedelta

    from app.logic.connectors.demo import DemoConnector

    original = DemoConnector._on_query

    def events() -> list[dict]:
        now = time.time()
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        at = lambda days, hour, minute=0: int((today + timedelta(days=days, hours=hour, minutes=minute)).timestamp())  # noqa: E731
        day = lambda days: (today + timedelta(days=days)).strftime("%Y-%m-%d")  # noqa: E731
        return [
            {"summary": "Beispieltermin", "start": int(now) + 3600, "end": int(now) + 7200, "all_day": False},
            {"summary": "Abendessen mit Familie Beispiel", "start": int(now) + 4 * 3600, "end": int(now) + 6 * 3600, "all_day": False},
            {"summary": "Mülltonne rausstellen", "start": day(1), "end": day(2), "all_day": True},
            {"summary": "Elternabend", "start": at(1, 19, 30), "end": at(1, 21), "all_day": False},
            {"summary": "Zahnarzt", "start": at(3, 8, 15), "end": at(3, 9), "all_day": False},
            {"summary": "Besuch bei den Großeltern", "start": at(5, 14), "end": at(5, 18), "all_day": False},
            {"summary": "Beispieltermin", "start": int(now) + 3600, "end": int(now) + 7200, "all_day": False},
        ]

    todo = {
        "todo.family": [("Beispielaufgabe eins", None), ("Geschenk besorgen", "2026-12-20"), ("Heizung entlüften", None)],
        "todo.shopping": [(name, None) for name in ("Milch", "Brot", "Äpfel", "Haferflocken", "Kaffee", "Spülmittel", "Butter", "Eier")],
    }

    def patched(self, payload):  # noqa: ANN001
        kind = payload.get("kind") if isinstance(payload, dict) else None
        params = payload.get("params") if isinstance(payload, dict) else None
        reply = self._reply
        if kind in ("calendar", "todo") and isinstance(params, dict):

            def richer(topic, request_id, result=None, error=None):  # noqa: ANN001
                if error is None and kind == "calendar":
                    result = events()
                elif error is None and kind == "todo":
                    items = todo.get(str(params.get("entity_id")), [])
                    result = [
                        {"summary": s, "uid": f"demo-{i}", "status": "needs_action", **({"due": d} if d else {})}
                        for i, (s, d) in enumerate(items)
                    ]
                reply(topic, request_id, result, error)

            self._reply = richer  # type: ignore[method-assign]
            try:
                return original(self, payload)
            finally:
                del self._reply
        return original(self, payload)

    DemoConnector._on_query = patched  # type: ignore[method-assign]


_richer_queries()

PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Extended Dashboards — preview</title>
<link rel="stylesheet" href="/shell.css">
</head><body>
<div class="dev-shell">
  <div class="dev-head">Lyndrix (preview shell)</div>
  <nav class="dev-nav" aria-label="Preview navigation">
    <a href="?overview=1">Dashboards</a>
    <a href="?dashboard=demo-haus">Musterhaus</a>
    <a href="?dashboard=demo-haus&amp;view=technik">Musterhaus: Technik</a>
    <a href="?dashboard=wall">Wand (stage)</a>
    <a href="?dashboard=demo-zugang">Zugänge (Demo)</a>
    <a href="?legacy=1">Wand (bisherige Ansicht)</a>
  </nav>
  <main class="dev-main"><div id="root"></div></main>
</div>
<script src="/harness.js"></script></body></html>
"""

# Who the preview treats you as, for the new routes: a cookie set by `/?as=<user>`.
# `manager` switches and edits, `controller` switches, `viewer` only looks.
PREVIEW_USER: contextvars.ContextVar[str] = contextvars.ContextVar("preview_user", default="manager")
ROLE_USER = {"admin": "manager", "tablet": "controller", "viewer": "viewer"}


class UserFromCookie:
    """ASGI middleware: the cookie names the user of this request."""

    def __init__(self, app, default: str) -> None:
        self.app = app
        self.default = default

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in ("http", "websocket"):
            user = self.default
            for name, value in scope.get("headers", []):
                if name == b"cookie":
                    for part in value.decode("latin-1").split(";"):
                        key, _, text = part.strip().partition("=")
                        if key == "preview_user" and text in USERS:
                            user = text
            PREVIEW_USER.set(user)
        await self.app(scope, receive, send)


class PreviewState:
    """``app.state`` of the preview: the identity follows the request's user."""

    @property
    def identity(self) -> FakeIdentity:
        user = PREVIEW_USER.get()
        return FakeIdentity(user, USERS[user])


class PreviewCtx:
    """The part of ``ModuleContext`` the service uses."""

    log = logging.getLogger("extended_dashboards.preview")

    def __init__(self, service: DashboardsService, settings: dict | None = None) -> None:
        self._service = service
        self._settings = {"demo_mode": True, **(settings or {})}
        self._tasks: set[asyncio.Task[None]] = set()

    def emit(self, topic: str, payload: dict, cluster: bool = False) -> None:
        # The core's bus hands a plugin its own events back; the preview does
        # what entrypoint.py does with them.
        if topic in (TIMERS_CHANGED_TOPIC, NOTICES_CHANGED_TOPIC):
            job = (
                self._service.broadcast_timers() if topic == TIMERS_CHANGED_TOPIC else self._service.broadcast_notices()
            )
            task = asyncio.get_running_loop().create_task(job)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif topic == CONFIG_CHANGED_TOPIC:
            self._service.announce_config()

    def get_all_settings(self) -> dict:
        return dict(self._settings)


class PreviewGit:
    """A stand-in for the core's git component, so the source screens have something to talk to.

    Simulated, nothing like a real repository: a "remote" is a temp folder with two
    synthetic documents; ``git:sync`` copies it to the checkout. The URL steers the
    outcome (so every state can be looked at): a URL containing ``unreachable`` fails
    the sync, one containing ``readonly`` is not pushable, anything else works.
    """

    def __init__(self, ctx: HostCtx, base: Path) -> None:
        self.ctx, self.base = ctx, base
        self.remote = base / "_remote"
        self.urls: dict[str, str] = {}  # repo_id -> url of the last sync, so a later check knows what it is about
        self.remote.mkdir(parents=True, exist_ok=True)
        (self.remote / "garage.yaml").write_text(
            "id: garage\ntitle: Garage\ndefaults: {connector: demo}\nviews:\n  - id: main\n    title: Garage\n"
            "    cards:\n      - {type: light, id: tor, name: Tor, entity: light.garage}\n",
            encoding="utf-8",
        )
        (self.remote / "kaputt.yaml").write_text(
            "id: kaputt\ntitle: Kaputt\nviews:\n  - id: main\n    title: X\n    cards:\n      - {type: no_such_card}\n",
            encoding="utf-8",
        )
        (self.remote / "kaputt-notext.yaml").write_text((self.remote / "kaputt.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        for topic in ("git:sync", "git:commit_push", "git:check_write"):
            ctx.subscribe(topic)(lambda payload, topic=topic: self.handle(topic, payload))

    def handle(self, topic: str, payload: dict) -> None:
        repo = payload["repo_id"]
        url = str(payload.get("url") or self.urls.get(repo, ""))
        self.urls[repo] = url
        reply = {"repo_id": repo, "request_id": payload["request_id"]}
        checkout = self.base / repo
        if topic == "git:sync":
            if "unreachable" in url:
                reply |= {"status": "error", "error": "fatal: unable to access the repository: Could not resolve host"}
            else:
                shutil.rmtree(checkout, ignore_errors=True)
                shutil.copytree(self.remote, checkout)
                reply |= {"status": "synced"}
        elif topic == "git:check_write":
            reply |= {"status": "write_checked", "can_push": "readonly" not in url}
            if "readonly" in url:
                reply["error"] = "Permission denied: the key has read access only"
        else:
            reply |= {"status": "pushed"}
        self.ctx.emit("git:status_update", reply)


class PreviewHostCtx(HostCtx):
    """``HostCtx`` plus the vault the source screens need for credentials (in memory)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.secrets: dict[str, str] = {}

    async def aget_all_settings(self) -> dict:
        return dict(self.settings)

    async def aget_secret(self, key: str) -> str | None:
        return self.secrets.get(key)

    async def aset_secret(self, key: str, value: str) -> bool:
        self.secrets[key] = value
        return True


GOOD_GARAGE = (
    "id: garage\ntitle: Garage\ndefaults: {connector: demo}\nviews:\n  - id: main\n    title: Garage\n"
    "    cards:\n      - {type: light, id: tor, name: Tor, entity: light.garage}\n"
)


class PreviewApiShape:
    """Adds the next backend step's fields to the real answers (see the header), plus `source_busy` on demand.

    Pure ASGI so streams elsewhere (SSE) are untouched; only the documents, sources and access routes are rewritten.
    """

    def __init__(self, app, git: "PreviewGit", busy: dict[str, int]) -> None:
        self.app, self.git, self.busy = app, git, busy

    @staticmethod
    def _cookie(scope, name: str, default: str) -> str:
        for key, value in scope.get("headers", []):
            if key == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == name:
                        return v
        return default

    def _warnings(self, text: str) -> list[dict]:
        out = []
        for number, line in enumerate(text.splitlines(), 1):
            match = re.match(r"^(\s*)view:\s*([A-Za-z0-9_.-]+)\s*$", line)
            if match:
                out.append({
                    "path": "access.view", "line": number, "column": len(match.group(1)) + 7, "level": "warning",
                    "code": "permission_undeclared", "message": f"permission '{match.group(2)}' is not declared by any access.yaml",
                })
        return out

    def _levels(self, node):
        """`level` on everything that looks like an issue."""
        if isinstance(node, dict):
            if {"code", "message", "path"} <= node.keys() and "level" not in node:
                node["level"] = "warning" if node["code"] == "permission_undeclared" else "error"
            for value in node.values():
                self._levels(value)
        elif isinstance(node, list):
            for value in node:
                self._levels(value)

    def _rewrite(self, method: str, path: str, request_text: str | None, status: int, body: dict) -> dict:
        self._levels(body)
        tail = path.split("/documents/", 1)[1] if "/documents/" in path else ""
        if method == "GET" and status == 200 and tail and not tail.endswith("/revisions") and "/revisions/" not in tail and tail != "validate":
            if body.get("error"):
                file = self.git.remote / str(body.get("path", ""))
                text = file.read_text(encoding="utf-8") if file.is_file() and "notext" not in file.name else None
                body["rejected_content"] = text
                body["rejected_hash"] = hashlib.sha256(text.encode()).hexdigest() if text is not None else None
            else:
                body["rejected_content"] = None
                body["rejected_hash"] = None
            for row in repository.list_sources():
                if row["name"] == body.get("source") and row["type"] != "db" and row.get("writable") is None:
                    body["writable"] = None
        elif method == "PUT" and status == 200 and request_text is not None and body.get("ok"):
            warnings = self._warnings(request_text)
            if warnings:
                body["warnings"] = warnings
        elif method == "POST" and path.endswith("/documents/validate") and status == 200 and request_text is not None:
            body.setdefault("issues", []).extend(self._warnings(request_text))
        return body

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        base = f"/api/plugins/{PLUGIN_ID}"
        routed = scope["type"] == "http" and any(path.startswith(f"{base}/{r}") for r in ("documents", "sources", "access"))
        if not routed:
            await self.app(scope, receive, send)
            return
        method = scope["method"]
        if self.busy["count"] > 0 and not path.endswith("/documents/validate") and not path.startswith(f"{base}/access"):
            self.busy["count"] -= 1
            payload = json.dumps({"error": {"code": "source_busy", "message": "another instance is working on the source"}}).encode()
            await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]})
            await send({"type": "http.response.body", "body": payload})
            return
        if self._cookie(scope, "preview_api", "new") == "old":
            await self.app(scope, receive, send)
            return

        sent = bytearray()

        async def recv():
            message = await receive()
            if message["type"] == "http.request":
                sent.extend(message.get("body", b""))
            return message

        start: dict = {}
        chunks = bytearray()

        async def capture(message) -> None:
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                chunks.extend(message.get("body", b""))
                if message.get("more_body"):
                    return
                data = bytes(chunks)
                headers = dict(start.get("headers", []))
                if b"application/json" in headers.get(b"content-type", b""):
                    try:
                        request_text = json.loads(sent or b"null").get("text") if sent else None
                        data = json.dumps(self._rewrite(method, path, request_text, start["status"], json.loads(data))).encode()
                    except (ValueError, AttributeError):
                        pass
                out = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                out.append((b"content-length", str(len(data)).encode()))
                await send({"type": "http.response.start", "status": start["status"], "headers": out})
                await send({"type": "http.response.body", "body": data})

        await self.app(scope, recv, capture)


PREVIEW_NOTIFY_TOKEN = "preview-notify-token-not-real"  # noqa: S105 — local preview only, not a secret


def build_app(*, configured: bool, role: str, jarvis: FakeJarvis | None = None, port: int = 8765) -> FastAPI:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda conn, _rec: conn.execute("PRAGMA foreign_keys=ON"))
    database.db_instance = SimpleNamespace(engine=engine, SessionLocal=sessionmaker(bind=engine), is_connected=True)

    service = DashboardsService()
    # The webhook works in the preview too: curl -H "Authorization: Bearer <this>" …/notify
    settings: dict[str, str] = {"notify_token": PREVIEW_NOTIFY_TOKEN}
    if jarvis is not None:
        # Plain ws:// is accepted for a loopback host only (app/logic/jarvis.py).
        settings |= {
            "jarvis_url": f"ws://127.0.0.1:{port}/jarvis/{{client}}",
            "jarvis_tokens": ", ".join(f"{c}={t}" for c, t in PREVIEW_TOKENS.items()),
        }
    service.set_context(PreviewCtx(service, settings))

    # The new runtime: sources, the dashboard host and the built-in demo connector.
    git_base = Path(os.environ.setdefault("GIT_STORAGE_DIR", tempfile.mkdtemp(prefix="edash-preview-git-")))
    ctx = PreviewHostCtx(MemoryBus(), {"demo_connector": "true"})
    git = PreviewGit(ctx, git_base)
    busy = {"count": 0}
    sources = SourcesService(Catalog(CardRegistry.builtin()))
    sources.set_context(ctx)
    router_module.sources_service = sources
    sources_module.sources_service = sources
    manifest = SimpleNamespace(
        custom_permissions=[{"id": "config:manage"}], roles=[{"id": "admin"}, {"id": "tablet"}, {"id": "viewer"}]
    )
    host = DashboardHost(sources.catalog, manifest=manifest, recheck_seconds=3600)
    host.set_context(ctx)
    host.user_checker = checker_for({user: set(perms) for user, perms in USERS.items()})
    host.group_loader = groups_for(GROUPS)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await service.init_db("preview")
        await service.apply_settings()
        if configured:
            await service.save_config(EXAMPLE.read_text(encoding="utf-8"), "preview")
        # Every dev/demo-*.yaml is seeded under its file name (demo-haus.yaml -> dashboard "demo-haus").
        seeds = {path.stem: path.read_text(encoding="utf-8") for path in sorted((REPO_ROOT / "dev").glob("demo-*.yaml"))}
        seeds |= {
            # The wall example in the new format; its connector is switched to the demo one (text replace, the file stays).
            "wall": WALL.read_text(encoding="utf-8").replace("connector: ha", "connector: demo")
            .replace("title: Musterhaus", "title: Musterhaus (Wand)"),
        }
        for name, text in seeds.items():
            repository.upsert_document(
                "local", f"{name}.yaml", kind="dashboard", content=text, updated_by="preview", dashboard_id=name
            )
        await sources.start("preview")
        await host.start()
        await settle_host(host)
        if host.demo is not None:
            # Values the side cards show (waste collection, a warm node); the demo connector has no such entities of its own.
            host.demo.change("default", "sensor.waste_next_collection", "Gelber Sack morgen")
            host.demo.change("default", "sensor.node1_cpu_temperature", "71", unit_of_measurement="°C")
        yield
        await host.stop()
        await sources.shutdown()
        await service.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.state = PreviewState()  # type: ignore[assignment]
    app.add_middleware(UserFromCookie, default=ROLE_USER[role])
    app.add_middleware(PreviewApiShape, git=git, busy=busy)
    app.include_router(build_plugin_router(service, host), prefix=f"/api/plugins/{PLUGIN_ID}")
    if jarvis is not None:
        app.include_router(jarvis.router())

    @app.post("/dev/state/{entity_id}")
    async def set_state(entity_id: str, state: str) -> dict:
        """Change a demo entity by hand (a smoke detector going off, a window opening)."""
        backend = service.backend
        if not isinstance(backend, DemoBackend):
            raise HTTPException(status_code=409, detail="no demo backend running — open the dashboard first")
        backend._change(entity_id, state)
        return {"entity_id": entity_id, "state": state}

    @app.post("/dev/host-state/{entity_id}")
    async def set_host_state(entity_id: str, state: str, brightness: int | None = None) -> dict:
        """Change an entity of the demo connector of the new runtime (the stream carries it to the open page)."""
        demo = host.demo
        if demo is None:
            raise HTTPException(status_code=409, detail="the demo connector is not running")
        attrs = {"brightness": brightness} if brightness is not None else {}
        demo.change("default", entity_id, state, **attrs)
        return {"entity_id": entity_id, "state": state}

    @app.post("/dev/busy")
    async def set_busy(count: int = 1) -> dict:
        """The next `count` requests to the documents and sources routes answer 503 source_busy."""
        busy["count"] = max(0, count)
        return busy

    @app.post("/dev/git-break/{name}")
    async def git_break(name: str) -> dict:
        """Make a file of the simulated remote invalid (the next sync refuses it)."""
        file = git.remote / name
        if not file.is_file():
            raise HTTPException(status_code=404)
        file.write_text(file.read_text(encoding="utf-8").replace("type: light", "type: no_such_card") + "unknown_top: [\n", encoding="utf-8")
        return {"broken": name}

    @app.post("/dev/git-fix/{name}")
    async def git_fix(name: str) -> dict:
        if name != "garage.yaml":
            raise HTTPException(status_code=404)
        (git.remote / name).write_text(GOOD_GARAGE, encoding="utf-8")
        return {"fixed": name}

    @app.get("/", response_class=HTMLResponse)
    async def page(request: Request) -> HTMLResponse:
        # `/?as=viewer` signs the preview in as that user; the cookie stays until `?as=manager`.
        response = HTMLResponse(PAGE)
        who = request.query_params.get("as")
        if who in USERS:
            response.set_cookie("preview_user", who, samesite="strict")
        if request.query_params.get("api") in ("old", "new"):
            response.set_cookie("preview_api", request.query_params["api"], samesite="strict")
        return response

    @app.get("/shell.css")
    async def shell_css() -> FileResponse:
        return FileResponse(SHELL_CSS, media_type="text/css", headers={"Cache-Control": "no-store"})

    @app.get("/harness.js")
    async def harness() -> FileResponse:
        if not HARNESS.exists():
            raise HTTPException(status_code=404, detail="Run `npm run preview:build` first.")
        return FileResponse(HARNESS, media_type="text/javascript")

    @app.get("/ui_bundle.js")
    async def bundle() -> FileResponse:
        if not BUNDLE.exists():
            raise HTTPException(status_code=404, detail="Run `npm run build` first.")
        return FileResponse(BUNDLE, media_type="text/javascript", headers={"Cache-Control": "no-store"})

    chunk_fail = {"count": 0}

    @app.post("/dev/chunk-fail")
    async def set_chunk_fail(count: int = 1) -> dict:
        """The next `count` requests for ui_manage.js answer 503."""
        chunk_fail["count"] = max(0, count)
        return chunk_fail

    @app.get("/ui_manage.js")
    async def manage_chunk() -> FileResponse:
        if chunk_fail["count"] > 0:
            chunk_fail["count"] -= 1
            raise HTTPException(status_code=503, detail="simulated failure")
        if not MANAGE_CHUNK.exists():
            raise HTTPException(status_code=404, detail="Run `npm run build` first.")
        return FileResponse(MANAGE_CHUNK, media_type="text/javascript", headers={"Cache-Control": "no-store"})

    @app.get("/locales/{locale}.json")
    async def locale(locale: str) -> FileResponse:
        if locale not in ("de", "en"):
            raise HTTPException(status_code=404)
        return FileResponse(LOCALES / f"extended_dashboards.{locale}.json", media_type="application/json")

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--empty", action="store_true", help="start without a stored configuration (setup screen)")
    parser.add_argument("--role", choices=("admin", "tablet", "viewer"), default="admin")
    parser.add_argument("--jarvis", action="store_true", help="simulate a Jarvis satellite (dev/fake_jarvis.py)")
    parser.add_argument("--jarvis-ping", type=float, default=15.0, help="seconds between the simulator's pings")
    args = parser.parse_args()
    jarvis = FakeJarvis(args.jarvis_ping) if args.jarvis else None
    # Loopback only: the preview has no login.
    app = build_app(configured=not args.empty, role=args.role, jarvis=jarvis, port=args.port)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

"""The data behind the cards the host fetches itself (``checks``, ``pipeline``).

One computation for both APIs: the old wall routes pass the old configuration,
the new card route passes the card's configuration (including its
``x-server-only`` fields, which never leave this module's callers). The result
holds names and outcomes only — no URL, no project id, no label.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from . import http

MAX_PIPELINE_TASKS = 30


@dataclass(frozen=True)
class CheckTarget:
    name: str
    url: str


@dataclass(frozen=True)
class PipelineProject:
    name: str
    project: int
    view: int
    open: int
    work: int
    review: int


def empty_checks() -> dict[str, Any]:
    return {"now": int(time.time()), "nodes": [], "apps": []}


async def run_checks(nodes: Sequence[CheckTarget], apps: Sequence[CheckTarget], *, demo: bool) -> dict[str, Any]:
    """Online checks of the servers and applications: ``{now, nodes, apps}``,
    each entry ``{name, ok, ms, detail}``."""
    checks = [*nodes, *apps]
    if not checks:
        return empty_checks()
    if demo:
        results = [{"ok": index % 5 != 3, "ms": 4 + index, "detail": None} for index, _ in enumerate(checks)]
    else:
        results = await asyncio.gather(*(http.probe(check.url) for check in checks))
    named = [{"name": c.name, **r} for c, r in zip(checks, results, strict=True)]
    return {"now": int(time.time()), "nodes": named[: len(nodes)], "apps": named[len(nodes) :]}


def demo_pipeline() -> list[dict[str, Any]]:
    return [
        {"title": "Sample task waiting for an answer", "status": "waiting", "project": "Demo", "updated": ""},
        {"title": "Sample task in progress", "status": "work", "project": "Demo", "updated": ""},
        {"title": "Sample task to review", "status": "review", "project": "Demo", "updated": ""},
    ]


async def run_pipeline(
    projects: Sequence[PipelineProject],
    waiting_label: str,
    *,
    demo: bool,
    vikunja_url: str,
    vikunja_token: str,
) -> dict[str, Any]:
    """Tasks in the Jarvis buckets of Vikunja: title and where they stand."""
    if demo:
        return {"configured": True, "tasks": demo_pipeline()}
    if not (vikunja_url and vikunja_token):
        return {"configured": False, "tasks": [], "error": "vikunja_not_set"}
    tasks: list[dict[str, Any]] = []
    errors: list[str] = []
    for project in projects:
        url = f"{vikunja_url}/api/v1/projects/{project.project}/views/{project.view}/tasks"
        try:
            buckets = await http.get_json(url, token=vikunja_token)
        except http.HttpError as exc:
            errors.append(f"{project.name}: {exc}")
            continue
        status_of = {project.open: "open", project.work: "work", project.review: "review"}
        for bucket in buckets if isinstance(buckets, list) else []:
            if not isinstance(bucket, dict):
                continue
            status = status_of.get(int(bucket.get("id") or 0))
            if status is None:
                continue
            for task in bucket.get("tasks") or []:
                if not isinstance(task, dict) or task.get("done"):
                    continue
                labels = {str(label.get("title")) for label in task.get("labels") or [] if isinstance(label, dict)}
                tasks.append(
                    {
                        "title": str(task.get("title") or "")[:120],
                        "status": "waiting" if waiting_label in labels else status,
                        "project": project.name,
                        "updated": str(task.get("updated") or ""),
                    }
                )
    order = {"waiting": 0, "work": 1, "open": 2, "review": 3}
    tasks.sort(key=lambda t: (order[t["status"]], t["updated"]), reverse=False)
    return {"configured": True, "tasks": tasks[:MAX_PIPELINE_TASKS], "errors": errors}

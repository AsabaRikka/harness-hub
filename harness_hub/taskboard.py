"""Unified cloud Kanban taskboard backed by SQLite (shared across all nodes and harnesses)."""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from .config import DATA_DIR

VALID_STATUSES = ("backlog", "todo", "doing", "review", "done", "closed")
VALID_PRIORITIES = ("P0", "P1", "P2", "P3")
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}

_LOCK = threading.RLock()


class TaskNotFoundError(LookupError):
    """Raised when a requested task ID does not exist."""


class VersionConflictError(RuntimeError):
    """Raised when optimistic lock version check fails."""


class TaskValidationError(ValueError):
    """Raised when task fields or state transitions violate taskboard invariants."""


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _default_db_path() -> Path:
    return DATA_DIR / "taskboard.sqlite"


@contextmanager
def _connect(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    target = Path(db_path) if db_path else _default_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, isolation_level="DEFERRED")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _ensure_schema(conn)
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_key TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'todo',
            priority TEXT NOT NULL DEFAULT 'P2',
            human_only INTEGER NOT NULL DEFAULT 0,
            tags_json TEXT NOT NULL DEFAULT '[]',
            waits_on_json TEXT NOT NULL DEFAULT '[]',
            assignee TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            handoff_json TEXT NOT NULL DEFAULT '{}',
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_tasks_project_status ON tasks(project_key, status);

        CREATE TABLE IF NOT EXISTS task_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            author TEXT NOT NULL DEFAULT 'human',
            body TEXT NOT NULL,
            conv_uid TEXT NOT NULL DEFAULT '',
            node_id TEXT NOT NULL DEFAULT '',
            conv_title TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_task_comments_task ON task_comments(task_id, id);
        """
    )

    task_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    for col_name, col_def in (
        ("linked_convs_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("source_key", "TEXT NOT NULL DEFAULT ''"),
        ("target_node_id", "TEXT NOT NULL DEFAULT ''"),
        ("run_state", "TEXT NOT NULL DEFAULT ''"),
        ("last_run_error", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col_name not in task_cols:
            conn.execute(f"ALTER TABLE tasks ADD COLUMN {col_name} {col_def}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_source_key ON tasks(source_key)")

    comment_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(task_comments)").fetchall()}
    for col_name, col_def in (
        ("conv_uid", "TEXT NOT NULL DEFAULT ''"),
        ("node_id", "TEXT NOT NULL DEFAULT ''"),
        ("conv_title", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col_name not in comment_cols:
            conn.execute(f"ALTER TABLE task_comments ADD COLUMN {col_name} {col_def}")


def _normalize_status(status: Any) -> str:
    val = str(status or "").strip().lower()
    if val not in VALID_STATUSES:
        raise TaskValidationError(f"无效的任务状态: {status}（可选：{', '.join(VALID_STATUSES)}）")
    return val


def _normalize_priority(priority: Any) -> str:
    val = str(priority or "P2").strip().upper()
    if val not in VALID_PRIORITIES:
        raise TaskValidationError(f"无效的优先级: {priority}（可选：{', '.join(VALID_PRIORITIES)}）")
    return val


def _normalize_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",")]
    elif isinstance(raw, list):
        parts = [str(p or "").strip() for p in raw]
    else:
        raise TaskValidationError("tags 必须为字符串数组或逗号分隔字符串")
    seen: set[str] = set()
    cleaned: list[str] = []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            cleaned.append(p[:48])
    return cleaned[:20]


def _normalize_waits_on(raw: Any, self_id: int | None = None) -> list[int]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [s.strip().lstrip("#") for s in raw.split(",") if s.strip()]
    elif isinstance(raw, list):
        items = raw
    else:
        raise TaskValidationError("waits_on 必须为整数任务 ID 列表")
    seen: set[int] = set()
    cleaned: list[int] = []
    for item in items:
        try:
            tid = int(str(item).strip().lstrip("#"))
        except (TypeError, ValueError) as exc:
            raise TaskValidationError(f"无效的依赖任务 ID: {item}") from exc
        if tid <= 0:
            raise TaskValidationError(f"依赖任务 ID 必须为正整数: {item}")
        if self_id is not None and tid == self_id:
            raise TaskValidationError(f"任务 #{self_id} 不能依赖自身")
        if tid not in seen:
            seen.add(tid)
            cleaned.append(tid)
    return cleaned[:20]


def _parse_json_list(raw: str) -> list[Any]:
    try:
        val = json.loads(raw or "[]")
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _parse_json_dict(raw: str) -> dict[str, Any]:
    try:
        val = json.loads(raw or "{}")
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


def _build_status_map(conn: sqlite3.Connection) -> dict[int, str]:
    rows = conn.execute("SELECT id, status FROM tasks").fetchall()
    return {int(r["id"]): str(r["status"]) for r in rows}


def _comment_counts(conn: sqlite3.Connection) -> dict[int, int]:
    rows = conn.execute("SELECT task_id, COUNT(*) AS cnt FROM task_comments GROUP BY task_id").fetchall()
    return {int(r["task_id"]): int(r["cnt"]) for r in rows}


def _normalize_linked_convs(raw: Any) -> list[dict[str, str]]:
    items = _parse_json_list(raw) if isinstance(raw, str) else (raw if isinstance(raw, list) else [])
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        uid = str(it.get("uid") or "").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        out.append(
            {
                "uid": uid,
                "node_id": str(it.get("node_id") or "local").strip() or "local",
                "title": str(it.get("title") or "").strip()[:160],
                "harness": str(it.get("harness") or "").strip()[:32],
                "linked_at": str(it.get("linked_at") or "").strip()[:32],
            }
        )
    return out


def _merge_linked_conv(
    raw_json: str,
    conv_uid: str,
    *,
    node_id: str = "local",
    title: str = "",
    harness: str = "",
) -> str:
    uid = (conv_uid or "").strip()
    existing = _normalize_linked_convs(raw_json)
    if not uid:
        return json.dumps(existing, ensure_ascii=False)
    inferred_h = harness or (uid.split(":", 1)[0] if ":" in uid else "")
    nid = (node_id or "local").strip() or "local"
    now = _now_iso()
    updated = False
    for item in existing:
        if item["uid"] == uid:
            if nid and nid != "local":
                item["node_id"] = nid
            if title:
                item["title"] = title[:160]
            if inferred_h:
                item["harness"] = inferred_h[:32]
            updated = True
            break
    if not updated:
        existing.append(
            {
                "uid": uid,
                "node_id": nid,
                "title": (title or uid)[:160],
                "harness": inferred_h[:32],
                "linked_at": now,
            }
        )
    return json.dumps(existing, ensure_ascii=False)


def _serialize_task(
    row: sqlite3.Row,
    status_map: dict[int, str],
    comment_counts: dict[int, int] | None = None,
) -> dict[str, Any]:
    tid = int(row["id"])
    waits_raw = _parse_json_list(row["waits_on_json"])
    waits_on: list[int] = []
    for item in waits_raw:
        try:
            dep_id = int(item)
            if dep_id != tid and dep_id not in waits_on:
                waits_on.append(dep_id)
        except (TypeError, ValueError):
            continue
    blocking_ids = [
        dep_id
        for dep_id in waits_on
        if dep_id in status_map and status_map[dep_id] not in ("done", "closed")
    ]
    handoff = _parse_json_dict(row["handoff_json"])
    keys = row.keys()
    linked_convs = _normalize_linked_convs(row["linked_convs_json"] if "linked_convs_json" in keys else "[]")
    return {
        "id": tid,
        "project_key": str(row["project_key"]),
        "project_id": str(row["project_id"] or ""),
        "title": str(row["title"]),
        "description": str(row["description"] or ""),
        "status": str(row["status"]),
        "priority": str(row["priority"]),
        "human_only": bool(row["human_only"]),
        "tags": [str(t) for t in _parse_json_list(row["tags_json"])],
        "waits_on": waits_on,
        "blocking_ids": blocking_ids,
        "is_blocked": bool(blocking_ids),
        "assignee": str(row["assignee"] or ""),
        "url": str(row["url"] or ""),
        "handoff": {
            "done": str(handoff.get("done") or ""),
            "remaining": str(handoff.get("remaining") or ""),
            "verified": str(handoff.get("verified") or ""),
            "next_step": str(handoff.get("next_step") or ""),
        }
        if handoff
        else None,
        "linked_convs": linked_convs,
        "source_key": str(row["source_key"] or "") if "source_key" in keys else "",
        "target_node_id": str(row["target_node_id"] or "") if "target_node_id" in keys else "",
        "run_state": str(row["run_state"] or "") if "run_state" in keys else "",
        "last_run_error": str(row["last_run_error"] or "") if "last_run_error" in keys else "",
        "version": int(row["version"]),
        "comment_count": (comment_counts or {}).get(tid, 0),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "completed_at": str(row["completed_at"] or ""),
    }


def _compute_counts(rows: list[sqlite3.Row]) -> dict[str, int]:
    counts = {st: 0 for st in VALID_STATUSES}
    for r in rows:
        st = str(r["status"])
        if st in counts:
            counts[st] += 1
    counts["active"] = counts["backlog"] + counts["todo"] + counts["doing"] + counts["review"]
    return counts


def get_task_summary_counts(*, db_path: Path | str | None = None) -> dict[str, int]:
    with _LOCK:
        with _connect(db_path) as conn:
            rows = conn.execute("SELECT status FROM tasks").fetchall()
            return _compute_counts(rows)


def list_tasks(
    project: str = "",
    status: str = "",
    include_closed: bool = False,
    human_only: bool | None = None,
    query: str = "",
    limit: int = 200,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    proj_filter = (project or "").strip()
    proj_low = proj_filter.lower()
    st_filter = (status or "").strip().lower()
    q_low = (query or "").strip().lower()
    cap = max(1, min(int(limit or 200), 1000))

    with _LOCK:
        with _connect(db_path) as conn:
            all_rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
            status_map = {int(r["id"]): str(r["status"]) for r in all_rows}
            counts_by_comment = _comment_counts(conn)

            all_tasks = [_serialize_task(r, status_map, counts_by_comment) for r in all_rows]

            # Project summary aggregation before status filtering
            project_set = sorted({t["project_key"] for t in all_tasks if t["project_key"]})

            filtered_for_counts: list[dict[str, Any]] = []
            for t in all_tasks:
                if proj_low and t["project_key"].lower() != proj_low and t["project_id"].lower() != proj_low:
                    continue
                filtered_for_counts.append(t)

            counts = {st: 0 for st in VALID_STATUSES}
            for t in filtered_for_counts:
                if t["status"] in counts:
                    counts[t["status"]] += 1
            counts["active"] = counts["backlog"] + counts["todo"] + counts["doing"] + counts["review"]

            result: list[dict[str, Any]] = []
            for t in filtered_for_counts:
                if not include_closed and st_filter != "closed" and t["status"] == "closed":
                    continue
                if st_filter:
                    if st_filter == "active":
                        if t["status"] not in ("backlog", "todo", "doing", "review"):
                            continue
                    elif t["status"] != st_filter:
                        continue
                if human_only is not None and bool(t["human_only"]) != bool(human_only):
                    continue
                if q_low:
                    haystack = " ".join(
                        [
                            f"#{t['id']}",
                            t["project_key"],
                            t["title"],
                            t["description"],
                            " ".join(t["tags"]),
                            t["assignee"],
                        ]
                    ).lower()
                    if q_low not in haystack:
                        continue
                result.append(t)

            result.sort(
                key=lambda item: (
                    PRIORITY_RANK.get(item["priority"], 9),
                    -item["id"],
                )
            )
            return {
                "tasks": result[:cap],
                "counts": counts,
                "projects": project_set,
            }


def get_task(task_id: int, *, db_path: Path | str | None = None) -> dict[str, Any]:
    tid = int(task_id)
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            status_map = _build_status_map(conn)
            crows = conn.execute(
                "SELECT id, task_id, author, body, conv_uid, node_id, conv_title, created_at FROM task_comments WHERE task_id = ? ORDER BY id ASC",
                (tid,),
            ).fetchall()
            comments = [
                {
                    "id": int(cr["id"]),
                    "task_id": int(cr["task_id"]),
                    "author": str(cr["author"]),
                    "body": str(cr["body"]),
                    "conv_uid": str(cr["conv_uid"] or ""),
                    "node_id": str(cr["node_id"] or ""),
                    "conv_title": str(cr["conv_title"] or ""),
                    "created_at": str(cr["created_at"]),
                }
                for cr in crows
            ]
            task = _serialize_task(row, status_map, {tid: len(comments)})
            task["comments"] = comments
            return task


def create_task(
    project_key: str,
    title: str,
    *,
    project_id: str = "",
    description: str = "",
    status: str = "todo",
    priority: str = "P2",
    human_only: bool = False,
    tags: list[str] | str | None = None,
    waits_on: list[int] | str | None = None,
    assignee: str = "",
    url: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    proj = (project_key or "").strip() or "通用"
    clean_title = (title or "").strip()
    if not clean_title:
        raise TaskValidationError("任务标题不能为空")
    st = _normalize_status(status)
    prio = _normalize_priority(priority)
    norm_tags = _normalize_tags(tags)
    norm_waits = _normalize_waits_on(waits_on)
    now = _now_iso()
    completed_at = now if st in ("done", "closed") else ""

    with _LOCK:
        with _connect(db_path) as conn:
            for dep_id in norm_waits:
                exists = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (dep_id,)).fetchone()
                if not exists:
                    raise TaskValidationError(f"依赖的前置任务 #{dep_id} 不存在")
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    project_key, project_id, title, description, status, priority,
                    human_only, tags_json, waits_on_json, assignee, url,
                    handoff_json, version, created_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', 1, ?, ?, ?)
                """,
                (
                    proj[:120],
                    (project_id or "").strip()[:120],
                    clean_title[:240],
                    (description or "").strip(),
                    st,
                    prio,
                    1 if human_only else 0,
                    json.dumps(norm_tags, ensure_ascii=False),
                    json.dumps(norm_waits),
                    (assignee or "").strip()[:80],
                    (url or "").strip()[:500],
                    now,
                    now,
                    completed_at,
                ),
            )
            new_id = int(cur.lastrowid)
            conn.commit()
    return get_task(new_id, db_path=db_path)


def update_task(
    task_id: int,
    fields: dict[str, Any],
    *,
    expected_version: int | None = None,
    allow_done: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    if not isinstance(fields, dict):
        raise TaskValidationError("更新参数必须为对象")

    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")

            current_ver = int(row["version"])
            if expected_version is not None and int(expected_version) != current_ver:
                raise VersionConflictError(
                    f"任务 #{tid} 版本冲突（期望 v{expected_version}，当前已更新为 v{current_ver}），请刷新后重试"
                )

            updates: dict[str, Any] = {}
            if "project_key" in fields:
                pk = str(fields["project_key"] or "").strip()
                if not pk:
                    raise TaskValidationError("所属项目不能为空")
                updates["project_key"] = pk[:120]
            if "project_id" in fields:
                updates["project_id"] = str(fields["project_id"] or "").strip()[:120]
            if "title" in fields:
                t = str(fields["title"] or "").strip()
                if not t:
                    raise TaskValidationError("任务标题不能为空")
                updates["title"] = t[:240]
            if "description" in fields:
                updates["description"] = str(fields["description"] or "").strip()
            if "status" in fields:
                new_st = _normalize_status(fields["status"])
                if not allow_done and new_st == "done":
                    raise TaskValidationError(
                        "AI 无权直接将任务标记为已完成（done），请调用 submit_for_review 移入待验收（review）由人工验收。"
                    )
                updates["status"] = new_st
                old_st = str(row["status"])
                if new_st in ("done", "closed") and old_st not in ("done", "closed"):
                    updates["completed_at"] = _now_iso()
                elif new_st not in ("done", "closed"):
                    updates["completed_at"] = ""
            if "priority" in fields:
                updates["priority"] = _normalize_priority(fields["priority"])
            if "human_only" in fields:
                updates["human_only"] = 1 if fields["human_only"] else 0
            if "tags" in fields:
                updates["tags_json"] = json.dumps(_normalize_tags(fields["tags"]), ensure_ascii=False)
            if "waits_on" in fields:
                norm_waits = _normalize_waits_on(fields["waits_on"], self_id=tid)
                for dep_id in norm_waits:
                    dep_row = conn.execute("SELECT 1 FROM tasks WHERE id = ?", (dep_id,)).fetchone()
                    if not dep_row:
                        raise TaskValidationError(f"依赖的前置任务 #{dep_id} 不存在")
                updates["waits_on_json"] = json.dumps(norm_waits)
            if "assignee" in fields:
                updates["assignee"] = str(fields["assignee"] or "").strip()[:80]
            if "url" in fields:
                updates["url"] = str(fields["url"] or "").strip()[:500]
            if "handoff" in fields:
                hf = fields["handoff"]
                updates["handoff_json"] = json.dumps(hf if isinstance(hf, dict) else {}, ensure_ascii=False)
            if "target_node_id" in fields:
                updates["target_node_id"] = str(fields["target_node_id"] or "").strip()[:120]
            if "run_state" in fields:
                updates["run_state"] = str(fields["run_state"] or "").strip()[:40]
            if "last_run_error" in fields:
                updates["last_run_error"] = str(fields["last_run_error"] or "").strip()[:600]

            if not updates:
                return get_task(tid, db_path=db_path)

            updates["updated_at"] = _now_iso()
            updates["version"] = current_ver + 1

            set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
            params = list(updates.values()) + [tid, current_ver]
            cur = conn.execute(
                f"UPDATE tasks SET {set_clause} WHERE id = ? AND version = ?",
                params,
            )
            if cur.rowcount == 0:
                raise VersionConflictError(f"任务 #{tid} 并发修改冲突，请重试")
            conn.commit()
    return get_task(tid, db_path=db_path)


def claim_next_task(
    *,
    project: str = "",
    task_id: int | None = None,
    assignee: str = "ai",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    proj_low = (project or "").strip().lower()
    agent_name = (assignee or "ai").strip()[:80] or "ai"
    now = _now_iso()

    with _LOCK:
        with _connect(db_path) as conn:
            all_rows = conn.execute("SELECT * FROM tasks").fetchall()
            status_map = {int(r["id"]): str(r["status"]) for r in all_rows}

            if task_id is not None:
                tid = int(task_id)
                target = next((r for r in all_rows if int(r["id"]) == tid), None)
                if not target:
                    raise TaskNotFoundError(f"任务 #{tid} 不存在")
                st = str(target["status"])
                if st != "todo":
                    raise TaskValidationError(f"任务 #{tid} 当前状态为「{st}」，仅「todo」状态可被认领")
                if bool(target["human_only"]):
                    raise TaskValidationError(f"任务 #{tid} 已标记为「人工保留（human_only）」，AI 不可自动认领")
                ser = _serialize_task(target, status_map)
                if ser["is_blocked"]:
                    blockers = ", ".join(f"#{b}" for b in ser["blocking_ids"])
                    raise TaskValidationError(f"任务 #{tid} 正在等待前置任务 {blockers} 完成，暂不可认领")
                chosen_row = target
            else:
                candidates: list[tuple[int, int, sqlite3.Row]] = []
                for r in all_rows:
                    if str(r["status"]) != "todo":
                        continue
                    if bool(r["human_only"]):
                        continue
                    if proj_low:
                        pk_low = str(r["project_key"] or "").lower()
                        pid_low = str(r["project_id"] or "").lower()
                        if pk_low != proj_low and pid_low != proj_low:
                            continue
                    ser = _serialize_task(r, status_map)
                    if ser["is_blocked"]:
                        continue
                    prio = PRIORITY_RANK.get(str(r["priority"]), 9)
                    candidates.append((prio, int(r["id"]), r))
                if not candidates:
                    scope = f"项目「{project}」下" if project else ""
                    raise TaskValidationError(f"{scope}当前没有可认领的待办任务（已跳过人工任务与等待前置依赖的任务）")
                candidates.sort(key=lambda x: (x[0], x[1]))
                chosen_row = candidates[0][2]

            tid = int(chosen_row["id"])
            ver = int(chosen_row["version"])
            cur = conn.execute(
                "UPDATE tasks SET status = 'doing', assignee = ?, updated_at = ?, version = ? WHERE id = ? AND version = ?",
                (agent_name, now, ver + 1, tid, ver),
            )
            if cur.rowcount == 0:
                raise VersionConflictError(f"任务 #{tid} 已被其他客户端认领，请重试")
            conn.execute(
                "INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?, ?, ?, ?)",
                (tid, agent_name, f"已认领任务并移入「进行中 (doing)」", now),
            )
            conn.commit()
    return get_task(tid, db_path=db_path)


def submit_for_review(
    task_id: int,
    *,
    done: str = "",
    remaining: str = "",
    verified: str = "",
    next_step: str = "",
    assignee: str = "",
    expected_version: int | None = None,
    conv_uid: str = "",
    node_id: str = "",
    conv_title: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    handoff_obj = {
        "done": (done or "").strip(),
        "remaining": (remaining or "").strip(),
        "verified": (verified or "").strip(),
        "next_step": (next_step or "").strip(),
    }
    if not any(handoff_obj.values()):
        raise TaskValidationError("提交待验收时至少需填写一项交接说明（done / remaining / verified / next_step）")

    now = _now_iso()
    clean_uid = (conv_uid or "").strip()
    clean_nid = (node_id or "").strip() or ("local" if clean_uid else "")
    clean_ctitle = (conv_title or "").strip()[:160]

    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            current_ver = int(row["version"])
            if expected_version is not None and int(expected_version) != current_ver:
                raise VersionConflictError(
                    f"任务 #{tid} 版本冲突（期望 v{expected_version}，当前 v{current_ver}），请刷新后重试"
                )
            author = (assignee or str(row["assignee"] or "") or "ai").strip()[:80]
            merged_convs = (
                _merge_linked_conv(
                    row["linked_convs_json"],
                    clean_uid,
                    node_id=clean_nid or "local",
                    title=clean_ctitle or str(row["title"]),
                )
                if clean_uid
                else str(row["linked_convs_json"] or "[]")
            )
            cur = conn.execute(
                """
                UPDATE tasks
                SET status = 'review', handoff_json = ?, assignee = ?, linked_convs_json = ?,
                    run_state = '', last_run_error = '', updated_at = ?, completed_at = '', version = ?
                WHERE id = ? AND version = ?
                """,
                (
                    json.dumps(handoff_obj, ensure_ascii=False),
                    author,
                    merged_convs,
                    now,
                    current_ver + 1,
                    tid,
                    current_ver,
                ),
            )
            if cur.rowcount == 0:
                raise VersionConflictError(f"任务 #{tid} 并发冲突，请重试")

            comment_lines = [
                f"Done: {handoff_obj['done'] or '无'}",
                f"Remaining: {handoff_obj['remaining'] or '无'}",
                f"Verified: {handoff_obj['verified'] or '未补充'}",
                f"Next step: {handoff_obj['next_step'] or '等待人工验收通过'}",
            ]
            conn.execute(
                "INSERT INTO task_comments (task_id, author, body, conv_uid, node_id, conv_title, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tid, author, "\n".join(comment_lines), clean_uid, clean_nid, clean_ctitle, now),
            )
            conn.commit()
    return get_task(tid, db_path=db_path)


def add_comment(
    task_id: int,
    body: str,
    author: str = "human",
    *,
    conv_uid: str = "",
    node_id: str = "",
    conv_title: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    text = (body or "").strip()
    if not text:
        raise TaskValidationError("评论内容不能为空")
    now = _now_iso()
    who = (author or "human").strip()[:80] or "human"
    clean_uid = (conv_uid or "").strip()
    clean_nid = (node_id or "").strip() or ("local" if clean_uid else "")
    clean_ctitle = (conv_title or "").strip()[:160]
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT id, title, linked_convs_json FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            conn.execute(
                "INSERT INTO task_comments (task_id, author, body, conv_uid, node_id, conv_title, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tid, who, text, clean_uid, clean_nid, clean_ctitle, now),
            )
            if clean_uid:
                merged_convs = _merge_linked_conv(
                    row["linked_convs_json"],
                    clean_uid,
                    node_id=clean_nid or "local",
                    title=clean_ctitle or str(row["title"]),
                )
                conn.execute(
                    "UPDATE tasks SET linked_convs_json = ?, updated_at = ? WHERE id = ?",
                    (merged_convs, now, tid),
                )
            else:
                conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (now, tid))
            conn.commit()
    return get_task(tid, db_path=db_path)


def link_conversation_to_task(
    task_id: int,
    conv_uid: str,
    *,
    node_id: str = "local",
    title: str = "",
    harness: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    uid = (conv_uid or "").strip()
    if not uid:
        raise TaskValidationError("conv_uid 不能为空")
    now = _now_iso()
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT id, linked_convs_json FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            merged = _merge_linked_conv(
                row["linked_convs_json"],
                uid,
                node_id=node_id or "local",
                title=title,
                harness=harness,
            )
            conn.execute(
                "UPDATE tasks SET linked_convs_json = ?, updated_at = ? WHERE id = ?",
                (merged, now, tid),
            )
            conn.commit()
    return get_task(tid, db_path=db_path)


def unlink_conversation_from_task(
    task_id: int,
    conv_uid: str,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    uid = (conv_uid or "").strip()
    now = _now_iso()
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT id, linked_convs_json FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            existing = _normalize_linked_convs(row["linked_convs_json"])
            filtered = [item for item in existing if item["uid"] != uid]
            conn.execute(
                "UPDATE tasks SET linked_convs_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(filtered, ensure_ascii=False), now, tid),
            )
            conn.commit()
    return get_task(tid, db_path=db_path)


def set_task_run_state(
    task_id: int,
    run_state: str,
    last_run_error: str = "",
    *,
    reset_status: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    tid = int(task_id)
    now = _now_iso()
    st_val = _normalize_status(reset_status) if reset_status else None
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT id, version FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            new_ver = int(row["version"]) + 1
            if st_val:
                conn.execute(
                    "UPDATE tasks SET status = ?, run_state = ?, last_run_error = ?, updated_at = ?, version = ? WHERE id = ?",
                    (st_val, (run_state or "")[:40], (last_run_error or "")[:600], now, new_ver, tid),
                )
            else:
                conn.execute(
                    "UPDATE tasks SET run_state = ?, last_run_error = ?, updated_at = ?, version = ? WHERE id = ?",
                    ((run_state or "")[:40], (last_run_error or "")[:600], now, new_ver, tid),
                )
            conn.commit()
    return get_task(tid, db_path=db_path)


def upsert_issue_task(
    project_key: str,
    source_key: str,
    title: str,
    *,
    project_id: str = "",
    description: str = "",
    url: str = "",
    tags: list[str] | str | None = None,
    status: str = "backlog",
    priority: str = "P2",
    db_path: Path | str | None = None,
) -> tuple[dict[str, Any], bool]:
    skey = (source_key or "").strip()[:200]
    if not skey:
        raise TaskValidationError("source_key 不能为空")
    with _LOCK:
        with _connect(db_path) as conn:
            existing = conn.execute("SELECT id FROM tasks WHERE source_key = ?", (skey,)).fetchone()
            if existing:
                return get_task(int(existing["id"]), db_path=db_path), False

    created = create_task(
        project_key=project_key,
        title=title,
        project_id=project_id,
        description=description,
        status=status,
        priority=priority,
        tags=tags,
        url=url,
        db_path=db_path,
    )
    with _LOCK:
        with _connect(db_path) as conn:
            conn.execute("UPDATE tasks SET source_key = ? WHERE id = ?", (skey, int(created["id"])))
            conn.commit()
    return get_task(int(created["id"]), db_path=db_path), True


def delete_task(task_id: int, *, db_path: Path | str | None = None) -> dict[str, Any]:
    tid = int(task_id)
    with _LOCK:
        with _connect(db_path) as conn:
            row = conn.execute("SELECT id, title, project_key FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not row:
                raise TaskNotFoundError(f"任务 #{tid} 不存在")
            other_rows = conn.execute("SELECT id, waits_on_json FROM tasks WHERE id != ?", (tid,)).fetchall()
            for orow in other_rows:
                waits = _parse_json_list(orow["waits_on_json"])
                cleaned = [int(x) for x in waits if str(x).isdigit() and int(x) != tid]
                if len(cleaned) != len(waits):
                    conn.execute(
                        "UPDATE tasks SET waits_on_json = ? WHERE id = ?",
                        (json.dumps(cleaned), int(orow["id"])),
                    )
            conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
            conn.commit()
            return {
                "deleted_id": tid,
                "title": str(row["title"]),
                "project_key": str(row["project_key"]),
            }

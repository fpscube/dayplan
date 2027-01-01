from __future__ import annotations

import csv
import hashlib
import hmac
import json
import os
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, url_for
from markupsafe import Markup, escape


ROOT = Path(__file__).resolve().parent
INSTANCE = ROOT / "instance"
INSTANCE.mkdir(exist_ok=True)
DATABASE = Path(os.environ.get("DAYPLAN_DATABASE", INSTANCE / "dayplan.sqlite3"))
DATABASE.parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
PRIORITIES = ("urgent", "important", "normal", "project", "leisure")
PRIORITY_ORDER = {name: index for index, name in enumerate(PRIORITIES)}
URL_PATTERN = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.IGNORECASE)
BACKUP_EXPORT_DIR = INSTANCE / "backup-transfer"
BACKUP_NAME_PATTERN = re.compile(r"dayplan-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.sqlite3\Z")


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize_db() -> None:
    with connect_db() as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                planned_date TEXT NOT NULL,
                title TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                priority TEXT NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('urgent', 'important', 'normal', 'project', 'leisure')),
                move INTEGER NOT NULL DEFAULT 0 CHECK (move IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        schema_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tasks'"
        ).fetchone()[0]
        if "'project'" not in schema_sql:
            db.execute("ALTER TABLE tasks RENAME TO tasks_before_project_priority")
            db.execute(
                """CREATE TABLE tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    planned_date TEXT NOT NULL,
                    title TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'normal'
                        CHECK (priority IN ('urgent', 'important', 'normal', 'project', 'leisure')),
                    move INTEGER NOT NULL DEFAULT 0 CHECK (move IN (0, 1)),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            db.execute(
                """INSERT INTO tasks (id, planned_date, title, details, priority, move, created_at, updated_at)
                   SELECT id, planned_date, title, details, priority, COALESCE(move, 0), created_at, updated_at
                   FROM tasks_before_project_priority"""
            )
            db.execute("DROP TABLE tasks_before_project_priority")
        db.execute("UPDATE tasks SET move = 0 WHERE move IS NULL")
        count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        seed_file = ROOT / "seed_tasks.csv"
        if count == 0 and seed_file.is_file():
            with seed_file.open(encoding="utf-8-sig", newline="") as source:
                rows = csv.DictReader(source)
                db.executemany(
                    "INSERT INTO tasks (planned_date, title, details) VALUES (?, ?, ?)",
                    [
                        (row["date"], row["title"].strip(), (row["details"] or "").strip())
                        for row in rows
                        if row["title"].strip()
                    ],
                )


def task_values(form) -> tuple[str, str, str, str, int | None]:
    planned_date = form.get("planned_date", "").strip()
    title = form.get("title", "").strip()
    details = form.get("details", "").strip()
    priority = form.get("priority", "normal")
    move_text = form.get("move")

    try:
        date.fromisoformat(planned_date)
    except ValueError as exc:
        raise ValueError("La date est invalide.") from exc
    if not title:
        raise ValueError("La tâche doit avoir un titre.")
    if priority not in PRIORITIES:
        raise ValueError("La priorité est invalide.")
    if move_text not in {None, "yes"}:
        raise ValueError("La valeur Move est invalide.")
    move = 1 if move_text == "yes" else 0
    return planned_date, title, details, priority, move


def get_task(task_id: int) -> sqlite3.Row:
    with connect_db() as db:
        task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        abort(404)
    return task


@app.template_filter("date_fr")
def date_fr(value: str) -> str:
    return date.fromisoformat(value).strftime("%d/%m/%Y")


@app.template_filter("linkify")
def linkify(value: str) -> Markup:
    text = str(value or "")
    rendered: list[Markup] = []
    position = 0
    for match in URL_PATTERN.finditer(text):
        raw_url = match.group(0)
        url = raw_url.rstrip(".,;:!?)\\\"]}")
        if not url:
            continue
        rendered.append(escape(text[position:match.start()]))
        href = url if url.lower().startswith(("http://", "https://")) else f"https://{url}"
        rendered.append(
            Markup('<a class="detail-link" href="{}" target="_blank" rel="noopener noreferrer">{}</a>').format(
                escape(href), escape(url)
            )
        )
        rendered.append(escape(raw_url[len(url):]))
        position = match.end()
    rendered.append(escape(text[position:]))
    return Markup("").join(rendered)


def get_backup_status() -> dict[str, object]:
    status_path = INSTANCE / "backup-status.json"
    stale_after = timedelta(hours=int(os.environ.get("DAYPLAN_BACKUP_MAX_AGE_HOURS", "24")))
    try:
        saved = json.loads(status_path.read_text(encoding="utf-8"))
        timestamp = datetime.fromisoformat(saved["last_success_utc"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return {"stale": True, "message": "Aucune sauvegarde PC confirmée"}

    age = datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)
    local_time = timestamp.astimezone().strftime("%d/%m à %H:%M")
    if age > stale_after:
        return {"stale": True, "message": f"Alerte · sauvegarde trop ancienne ({local_time})"}
    return {"stale": False, "message": f"Sauvegarde PC à jour · {local_time}"}


def create_backup_snapshot() -> tuple[Path, str, str]:
    BACKUP_EXPORT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    BACKUP_EXPORT_DIR.chmod(0o700)
    cutoff = datetime.now(timezone.utc).timestamp() - timedelta(hours=48).total_seconds()
    for old_snapshot in BACKUP_EXPORT_DIR.glob("dayplan-*.sqlite3"):
        if old_snapshot.stat().st_mtime < cutoff:
            old_snapshot.unlink()
        else:
            old_snapshot.chmod(0o600)

    snapshot_name = (
        f"dayplan-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-"
        f"{uuid.uuid4().hex[:8]}.sqlite3"
    )
    final_path = BACKUP_EXPORT_DIR / snapshot_name
    partial_path = BACKUP_EXPORT_DIR / f".{snapshot_name}.part"
    source = sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True)
    previous_umask = os.umask(0o077)
    target = None
    try:
        target = sqlite3.connect(partial_path)
        source.backup(target)
        check = target.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Snapshot failed SQLite quick_check: {check}")
    finally:
        if target is not None:
            target.close()
        source.close()
        os.umask(previous_umask)
    partial_path.replace(final_path)
    final_path.chmod(0o600)
    digest = hashlib.sha256(final_path.read_bytes()).hexdigest()
    return final_path, snapshot_name, digest


def record_backup_success(snapshot_name: str) -> None:
    status_path = INSTANCE / "backup-status.json"
    status = {
        "last_success_utc": datetime.now(timezone.utc).isoformat(),
        "snapshot": snapshot_name,
    }
    temporary = status_path.with_suffix(".json.part")
    temporary.write_text(json.dumps(status, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(status_path)


@app.get("/")
def index():
    selected_day = date.today()
    view = request.args.get("view", "today")
    if view not in {"today", "future"}:
        view = "today"
    priority_filter = request.args.get("priority", "")
    move_filter = request.args.get("move", "")
    search_query = request.args.get("q", "").strip()[:100]

    clauses = ["planned_date <= ?" if view == "today" else "planned_date > ?"]
    params: list[object] = [selected_day.isoformat()]
    if priority_filter in PRIORITIES:
        clauses.append("priority = ?")
        params.append(priority_filter)
    else:
        priority_filter = ""
    if move_filter in {"yes", "no"}:
        clauses.append("move = ?")
        params.append(1 if move_filter == "yes" else 0)
    else:
        move_filter = ""
    if search_query:
        clauses.append("(lower(title) LIKE ? OR lower(details) LIKE ?)")
        search_pattern = f"%{search_query.lower()}%"
        params.extend((search_pattern, search_pattern))

    date_sort = "" if view == "today" else "planned_date ASC, "
    query = f"SELECT * FROM tasks WHERE {' AND '.join(clauses)} " \
            f"ORDER BY {date_sort}" \
            "CASE priority WHEN 'urgent' THEN 0 WHEN 'important' THEN 1 " \
            "WHEN 'normal' THEN 2 WHEN 'project' THEN 3 ELSE 4 END, " \
            "CASE move WHEN 1 THEN 0 WHEN 0 THEN 1 ELSE 2 END, title COLLATE NOCASE"
    with connect_db() as db:
        tasks = db.execute(query, params).fetchall()

    return render_template(
        "index.html",
        tasks=tasks,
        day=selected_day.isoformat(),
        view=view,
        priority_filter=priority_filter,
        move_filter=move_filter,
        search_query=search_query,
        priorities=PRIORITIES,
        backup_status=get_backup_status(),
    )


@app.post("/api/backups/snapshot")
def backup_snapshot():
    snapshot_path, snapshot_name, digest = create_backup_snapshot()
    response = send_file(
        snapshot_path,
        mimetype="application/vnd.sqlite3",
        as_attachment=True,
        download_name=snapshot_name,
        conditional=False,
    )
    response.headers["X-Dayplan-Backup-Id"] = snapshot_name
    response.headers["X-Dayplan-Backup-SHA256"] = digest
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/backups/confirm")
def backup_confirm():
    payload = request.get_json(silent=True) or {}
    snapshot_name = payload.get("snapshot_id", "")
    supplied_digest = payload.get("sha256", "")
    if not BACKUP_NAME_PATTERN.fullmatch(snapshot_name) or not re.fullmatch(r"[0-9a-f]{64}", supplied_digest):
        return jsonify(error="Identifiant ou empreinte de sauvegarde invalide."), 400
    snapshot_path = BACKUP_EXPORT_DIR / snapshot_name
    if not snapshot_path.is_file():
        return jsonify(error="Instantané introuvable."), 404
    actual_digest = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()
    if not hmac.compare_digest(actual_digest, supplied_digest):
        return jsonify(error="L’empreinte ne correspond pas à l’instantané."), 409
    record_backup_success(snapshot_name)
    return jsonify(status="confirmed", snapshot_id=snapshot_name)


@app.get("/tasks/new")
def new_task_page():
    selected_day = date.today()
    view = request.args.get("view", "today")
    if view not in {"today", "future"}:
        view = "today"
    return render_template("task_form.html", task=None, day=selected_day.isoformat(), view=view)


@app.get("/tasks/<int:task_id>/edit")
def edit_task_page(task_id: int):
    task = get_task(task_id)
    selected_day = date.today()
    view = request.args.get("view", "today")
    if view not in {"today", "future"}:
        view = "today"
    return render_template("task_form.html", task=task, day=selected_day.isoformat(), view=view)


@app.post("/tasks")
def create_task():
    try:
        planned_date, title, details, priority, move = task_values(request.form)
    except ValueError as exc:
        return str(exc), 400
    with connect_db() as db:
        db.execute(
            "INSERT INTO tasks (planned_date, title, details, priority, move) VALUES (?, ?, ?, ?, ?)",
            (planned_date, title, details, priority, move),
        )
    return_day = request.form.get("return_day") or planned_date
    view = request.form.get("return_view", "today")
    if planned_date > return_day:
        view = "future"
    return redirect(url_for("index", day=return_day, view=view))


@app.post("/tasks/<int:task_id>/edit")
def edit_task(task_id: int):
    get_task(task_id)
    try:
        planned_date, title, details, priority, move = task_values(request.form)
    except ValueError as exc:
        return str(exc), 400
    with connect_db() as db:
        db.execute(
            """UPDATE tasks SET planned_date = ?, title = ?, details = ?, priority = ?, move = ?,
               updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
            (planned_date, title, details, priority, move, task_id),
        )
    return redirect(
        url_for(
            "index",
            day=request.form.get("return_day") or planned_date,
            view=request.form.get("return_view", "today"),
        )
    )


@app.post("/tasks/<int:task_id>/delete")
def delete_task(task_id: int):
    get_task(task_id)
    with connect_db() as db:
        db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    view = request.form.get("return_view", "today")
    if view not in {"today", "future"}:
        view = "today"
    return redirect(url_for("index", view=view))


initialize_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False)

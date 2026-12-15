"""
TaskFlow — a multi-page task manager built with Streamlit only.

Pages
  • Dashboard : metrics, progress, charts and a "needs attention" list
  • Tasks     : add / edit form next to a filterable, sortable task list
  • Settings  : export, import, sample data and maintenance tools

Data is kept in st.session_state and auto-saved to tasks.json next to this file.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="TaskFlow",
    page_icon="✅",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────
DATA_FILE = Path(__file__).resolve().parent / "tasks.json"

STATUSES = ["To Do", "In Progress", "Done"]
PRIORITIES = ["High", "Medium", "Low"]
CATEGORIES = ["Work", "Personal", "Study", "Health", "Shopping", "Other"]

PRIORITY_ICON = {"High": "🔴", "Medium": "🟠", "Low": "🟢"}
STATUS_ICON = {"To Do": "⚪", "In Progress": "🔵", "Done": "✅"}
PRIORITY_RANK = {p: i for i, p in enumerate(PRIORITIES)}

MIN_TITLE, MAX_TITLE, MAX_DESC = 3, 80, 500
MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2 MB

SORT_OPTIONS = {
    "Due date (soonest first)": (lambda t: (t["due_date"] is None, t["due_date"] or ""), False),
    "Priority (high → low)": (
        lambda t: (PRIORITY_RANK[t["priority"]], t["due_date"] is None, t["due_date"] or ""),
        False,
    ),
    "Newest first": (lambda t: t["created_at"], True),
    "Oldest first": (lambda t: t["created_at"], False),
    "Title (A → Z)": (lambda t: t["title"].lower(), False),
}


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────
def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def md(text: str) -> str:
    """Escape user-typed text so Streamlit's markdown shows it literally."""
    return re.sub(r"([\\`*_\[\]$~#|])", r"\\\1", text)


def flash(message: str, icon: str = "✅") -> None:
    """Queue a toast. It is displayed at the start of the next script run,
    which makes it work identically from callbacks and from normal code."""
    st.session_state.flash.append((message, icon))


def show_flashes() -> None:
    for message, icon in st.session_state.flash:
        st.toast(message, icon=icon)
    st.session_state.flash = []


def find_task(task_id: str | None) -> dict | None:
    if not task_id:
        return None
    return next((t for t in st.session_state.tasks if t["id"] == task_id), None)


def due_of(task: dict) -> date | None:
    raw = task.get("due_date")
    try:
        return date.fromisoformat(raw) if raw else None
    except (TypeError, ValueError):
        return None


def is_overdue(task: dict) -> bool:
    due = due_of(task)
    return bool(due and task["status"] != "Done" and due < date.today())


def describe_due(task: dict) -> str:
    due = due_of(task)
    if due is None:
        return "No due date"
    delta = (due - date.today()).days
    if delta == 0:
        return "Due today"
    if delta == 1:
        return "Due tomorrow"
    if delta == -1:
        return "Overdue · was due yesterday"
    if delta < 0:
        return f"Overdue · was due {due:%b %d}"
    return f"Due {due:%b %d, %Y}"


def make_task(title, description, priority, category, due, status) -> dict:
    stamp = now_iso()
    return {
        "id": uuid.uuid4().hex[:8],
        "title": title,
        "description": description,
        "priority": priority,
        "category": category,
        "due_date": due.isoformat() if isinstance(due, date) else due,
        "status": status,
        "created_at": stamp,
        "completed_at": stamp if status == "Done" else None,
    }


def normalize_task(raw) -> dict | None:
    """Validate and clean one task from disk or an imported file.
    Returns None when the record is unusable."""
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()[:MAX_TITLE]
    if not title:
        return None

    due = raw.get("due_date")
    try:
        due = date.fromisoformat(str(due)).isoformat() if due else None
    except ValueError:
        due = None

    status = raw.get("status") if raw.get("status") in STATUSES else "To Do"
    created = str(raw.get("created_at") or now_iso())
    return {
        "id": str(raw.get("id") or uuid.uuid4().hex[:8]),
        "title": title,
        "description": str(raw.get("description") or "").strip()[:MAX_DESC],
        "priority": raw.get("priority") if raw.get("priority") in PRIORITIES else "Medium",
        "category": raw.get("category") if raw.get("category") in CATEGORIES else "Other",
        "due_date": due,
        "status": status,
        "created_at": created,
        "completed_at": (raw.get("completed_at") or now_iso()) if status == "Done" else None,
    }


def parse_task_list(payload) -> tuple[list[dict], int]:
    """Accepts a list of tasks or {"tasks": [...]}. Returns (valid_tasks, skipped_count)."""
    if isinstance(payload, dict):
        payload = payload.get("tasks")
    if not isinstance(payload, list):
        raise ValueError("Expected a JSON list of tasks (or an object with a 'tasks' list).")
    good = [t for t in (normalize_task(r) for r in payload) if t]
    return good, len(payload) - len(good)


def make_sample_tasks() -> list[dict]:
    d = date.today()
    plus = lambda n: d + timedelta(days=n)  # noqa: E731
    rows = [
        ("Prepare sprint demo", "Slides plus a live walkthrough of the new onboarding flow.", "High", "Work", plus(2), "In Progress"),
        ("Reply to client emails", "Three threads waiting since Monday.", "High", "Work", plus(-2), "To Do"),
        ("Book dentist appointment", "Ask about evening slots.", "Medium", "Health", plus(5), "To Do"),
        ("Read chapters 4–5", "Take notes on the networking chapter.", "Medium", "Study", plus(3), "To Do"),
        ("Buy groceries", "Rice, eggs, vegetables, fruit.", "Low", "Shopping", plus(1), "To Do"),
        ("Go for a 30-minute walk", "", "Low", "Health", plus(0), "Done"),
        ("Plan weekend trip", "Pick a destination and check train times.", "Low", "Personal", None, "To Do"),
    ]
    return [make_task(*row) for row in rows]


def compute_stats(tasks: list[dict]) -> dict:
    total = len(tasks)
    done = sum(t["status"] == "Done" for t in tasks)
    return {
        "total": total,
        "done": done,
        "todo": sum(t["status"] == "To Do" for t in tasks),
        "in_progress": sum(t["status"] == "In Progress" for t in tasks),
        "overdue": sum(is_overdue(t) for t in tasks),
        "rate": (done / total) if total else 0.0,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Persistence (with error handling)
# ─────────────────────────────────────────────────────────────────────────────
def load_tasks() -> list[dict]:
    if not DATA_FILE.exists():
        return []
    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        tasks, skipped = parse_task_list(payload)
        if skipped:
            flash(f"Ignored {skipped} invalid record(s) in {DATA_FILE.name}.", "⚠️")
        return tasks
    except (OSError, ValueError) as exc:  # JSONDecodeError is a ValueError
        backup = DATA_FILE.with_suffix(".corrupt.json")
        try:
            DATA_FILE.replace(backup)
            where = f"A backup was saved as {backup.name}."
        except OSError:
            where = "The original file was left untouched."
        flash(f"Couldn't read saved tasks ({exc}). Starting fresh. {where}", "⚠️")
        return []


def save_tasks() -> bool:
    tmp = DATA_FILE.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(st.session_state.tasks, indent=2), encoding="utf-8")
        tmp.replace(DATA_FILE)  # atomic swap avoids half-written files
        return True
    except OSError as exc:
        flash(f"Couldn't save to disk: {exc}. Changes are kept for this session only.", "❌")
        return False


def init_state() -> None:
    ss = st.session_state
    ss.setdefault("flash", [])
    ss.setdefault("editing_id", None)
    ss.setdefault("confirm_delete", None)
    ss.setdefault("form_nonce", 0)
    if "tasks" not in ss:
        ss.tasks = load_tasks()


# ─────────────────────────────────────────────────────────────────────────────
# Callbacks (run before the page re-renders → instant UI updates)
# ─────────────────────────────────────────────────────────────────────────────
def cb_set_status(task_id: str, status: str) -> None:
    task = find_task(task_id)
    if task is None:
        flash("That task no longer exists.", "⚠️")
        return
    task["status"] = status
    task["completed_at"] = now_iso() if status == "Done" else None
    messages = {
        "Done": ("Nice work — task completed!", "🎉"),
        "In Progress": ("Task started. Let's go!", "▶️"),
        "To Do": ("Task moved back to To Do.", "↩️"),
    }
    if save_tasks():
        flash(*messages[status])


def cb_edit(task_id: str) -> None:
    st.session_state.editing_id = task_id
    st.session_state.confirm_delete = None


def cb_cancel_edit() -> None:
    st.session_state.editing_id = None
    flash("Edit cancelled.", "↩️")


def cb_ask_delete(task_id: str) -> None:
    st.session_state.confirm_delete = task_id


def cb_cancel_delete() -> None:
    st.session_state.confirm_delete = None


def cb_delete(task_id: str) -> None:
    before = len(st.session_state.tasks)
    st.session_state.tasks = [t for t in st.session_state.tasks if t["id"] != task_id]
    st.session_state.confirm_delete = None
    if st.session_state.editing_id == task_id:
        st.session_state.editing_id = None
    if len(st.session_state.tasks) == before:
        flash("That task was already deleted.", "⚠️")
    elif save_tasks():
        flash("Task deleted.", "🗑️")


def cb_load_samples() -> None:
    st.session_state.tasks.extend(make_sample_tasks())
    if save_tasks():
        flash("Sample tasks added.", "✨")


def cb_clear_completed() -> None:
    before = len(st.session_state.tasks)
    st.session_state.tasks = [t for t in st.session_state.tasks if t["status"] != "Done"]
    removed = before - len(st.session_state.tasks)
    if save_tasks():
        flash(f"Removed {removed} completed task(s).", "🧹")


def cb_delete_all() -> None:
    st.session_state.tasks = []
    st.session_state.editing_id = None
    st.session_state.confirm_delete = None
    st.session_state["confirm_wipe"] = False  # re-lock the danger button
    if save_tasks():
        flash("All tasks deleted.", "🗑️")


# ─────────────────────────────────────────────────────────────────────────────
# Page: Dashboard
# ─────────────────────────────────────────────────────────────────────────────
def count_frame(tasks: list[dict], key: str, order: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {"Category": order, "Tasks": [sum(t[key] == o for t in tasks) for o in order]}
    )


def dashboard_page() -> None:
    tasks = st.session_state.tasks
    stats = compute_stats(tasks)

    st.title("📊 Dashboard")
    st.caption(f"{date.today():%A, %B %d, %Y} — here's where things stand.")

    if not tasks:
        st.info("You don't have any tasks yet. Create your first one or load some samples.", icon="👋")
        c1, c2, _ = st.columns([1, 1, 3])
        c1.page_link(PAGE_TASKS, label="Create a task", icon="➕")
        c2.button("✨ Load sample tasks", on_click=cb_load_samples, type="primary")
        return

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total tasks", stats["total"])
    m2.metric("In progress", stats["in_progress"])
    m3.metric("Completed", stats["done"], delta=f"{stats['rate']:.0%} of all", delta_color="off")
    m4.metric(
        "Overdue",
        stats["overdue"],
        delta="Needs attention" if stats["overdue"] else "All on track",
        delta_color="inverse" if stats["overdue"] else "off",
    )
    st.progress(stats["rate"], text=f"Overall progress: {stats['rate']:.0%}")

    st.write("")
    left, right = st.columns([3, 2], gap="large")

    with left:
        st.subheader("Breakdown")
        tab_status, tab_priority, tab_category = st.tabs(["By status", "By priority", "By category"])
        with tab_status:
            st.bar_chart(count_frame(tasks, "status", STATUSES), x="Category", y="Tasks", sort=False)
        with tab_priority:
            st.bar_chart(count_frame(tasks, "priority", PRIORITIES), x="Category", y="Tasks", sort=False)
        with tab_category:
            st.bar_chart(count_frame(tasks, "category", CATEGORIES), x="Category", y="Tasks", sort=False)

    with right:
        st.subheader("⏰ Needs attention")
        horizon = date.today() + timedelta(days=7)
        urgent = [
            t for t in tasks
            if t["status"] != "Done" and due_of(t) is not None and due_of(t) <= horizon
        ]
        urgent.sort(key=lambda t: t["due_date"])

        if not urgent:
            st.success("Nothing overdue or due in the next 7 days. 🎉")
        for task in urgent[:6]:
            with st.container(border=True):
                text_col, btn_col = st.columns([4, 1])
                text_col.markdown(f"**{md(task['title'])}**")
                label = describe_due(task)
                text_col.caption(f":red[⚠️ {label}]" if is_overdue(task) else f"📅 {label}")
                btn_col.button(
                    "✔",
                    key=f"dash_done_{task['id']}",
                    help="Mark as done",
                    on_click=cb_set_status,
                    args=(task["id"], "Done"),
                )
        if len(urgent) > 6:
            st.caption(f"…and {len(urgent) - 6} more.")
        st.page_link(PAGE_TASKS, label="Open all tasks", icon="📝")


# ─────────────────────────────────────────────────────────────────────────────
# Page: Tasks
# ─────────────────────────────────────────────────────────────────────────────
def validate_task_input(title: str, due: date | None, status: str, editing: dict | None) -> list[str]:
    errors = []
    if not title:
        errors.append("Title is required.")
    elif len(title) < MIN_TITLE:
        errors.append(f"Title must be at least {MIN_TITLE} characters.")

    if title and status != "Done":
        clash = any(
            t["title"].lower() == title.lower()
            and t["status"] != "Done"
            and (editing is None or t["id"] != editing["id"])
            for t in st.session_state.tasks
        )
        if clash:
            errors.append("An open task with this title already exists.")

    if due and due < date.today() and status != "Done":
        unchanged = editing is not None and editing.get("due_date") == due.isoformat()
        if not unchanged:
            errors.append("Due date can't be in the past (unless the task is already done).")
    return errors


def render_task_form(editing: dict | None) -> None:
    is_edit = editing is not None
    base = editing or {}
    suffix = editing["id"] if is_edit else f"new{st.session_state.form_nonce}"

    st.subheader("✏️ Edit task" if is_edit else "➕ New task")
    with st.form(f"task_form_{suffix}"):
        title = st.text_input(
            "Title *",
            value=base.get("title", ""),
            max_chars=MAX_TITLE,
            placeholder="e.g. Finish quarterly report",
        )
        description = st.text_area(
            "Description",
            value=base.get("description", ""),
            max_chars=MAX_DESC,
            height=100,
            placeholder="Optional details…",
        )
        c1, c2 = st.columns(2)
        priority = c1.selectbox("Priority", PRIORITIES, index=PRIORITIES.index(base.get("priority", "Medium")))
        category = c2.selectbox("Category", CATEGORIES, index=CATEGORIES.index(base.get("category", "Work")))
        c3, c4 = st.columns(2)
        due = c3.date_input("Due date", value=due_of(base), format="YYYY-MM-DD", help="Optional")
        status = c4.selectbox("Status", STATUSES, index=STATUSES.index(base.get("status", "To Do")))
        submitted = st.form_submit_button("💾 Save changes" if is_edit else "Add task", type="primary")

    if is_edit:
        st.button("Cancel editing", on_click=cb_cancel_edit)

    if not submitted:
        return

    title = title.strip()
    errors = validate_task_input(title, due, status, editing)
    if errors:
        for message in errors:
            st.error(message, icon="🚫")
        return

    if is_edit:
        editing.update(
            title=title,
            description=description.strip(),
            priority=priority,
            category=category,
            due_date=due.isoformat() if due else None,
        )
        if status != editing["status"]:
            editing["status"] = status
            editing["completed_at"] = now_iso() if status == "Done" else None
        st.session_state.editing_id = None
        if save_tasks():
            flash("Task updated.", "💾")
    else:
        st.session_state.tasks.append(make_task(title, description.strip(), priority, category, due, status))
        st.session_state.form_nonce += 1  # new widget keys → fresh, empty form
        if save_tasks():
            flash(f"Added “{title}”.", "➕")
    st.rerun()


def render_task_card(task: dict) -> None:
    done = task["status"] == "Done"
    overdue = is_overdue(task)
    title = md(task["title"])

    with st.container(border=True):
        st.markdown(f"~~{title}~~" if done else f"**{title}**")
        if task["description"]:
            st.caption(md(task["description"]))

        due_text = describe_due(task)
        meta = (
            f"{PRIORITY_ICON[task['priority']]} {task['priority']}  ·  "
            f"🏷️ {task['category']}  ·  "
            f"{STATUS_ICON[task['status']]} {task['status']}  ·  "
        )
        meta += f":red[⚠️ {due_text}]" if overdue else f"📅 {due_text}"
        st.caption(meta)

        tid = task["id"]
        if st.session_state.confirm_delete == tid:
            st.warning("Delete this task permanently?", icon="🗑️")
            b1, b2, _ = st.columns([1, 1, 3])
            b1.button("Yes, delete", key=f"yes_{tid}", type="primary", on_click=cb_delete, args=(tid,))
            b2.button("Cancel", key=f"no_{tid}", on_click=cb_cancel_delete)
            return

        actions = []  # (label, key, callback, args)
        if task["status"] == "To Do":
            actions.append(("▶ Start", "start", cb_set_status, (tid, "In Progress")))
        if not done:
            actions.append(("✔ Complete", "done", cb_set_status, (tid, "Done")))
        else:
            actions.append(("↩ Reopen", "reopen", cb_set_status, (tid, "To Do")))
        actions.append(("✏️ Edit", "edit", cb_edit, (tid,)))
        actions.append(("🗑️ Delete", "del", cb_ask_delete, (tid,)))

        cols = st.columns([1] * len(actions) + [max(1, 5 - len(actions))])
        for col, (label, kind, callback, args) in zip(cols, actions):
            col.button(label, key=f"{kind}_{tid}", on_click=callback, args=args)


def render_task_list() -> None:
    tasks = st.session_state.tasks

    st.subheader("📋 Your tasks")
    search = st.text_input("Search", placeholder="🔍 Search title or description…", label_visibility="collapsed")
    f1, f2, f3, f4 = st.columns(4)
    statuses = f1.multiselect("Status", STATUSES, default=STATUSES)
    priorities = f2.multiselect("Priority", PRIORITIES, default=PRIORITIES)
    category = f3.selectbox("Category", ["All"] + CATEGORIES)
    sort_name = f4.selectbox("Sort by", list(SORT_OPTIONS))

    needle = search.strip().lower()
    visible = [
        t for t in tasks
        if t["status"] in statuses
        and t["priority"] in priorities
        and (category == "All" or t["category"] == category)
        and (not needle or needle in t["title"].lower() or needle in t["description"].lower())
    ]
    key_fn, reverse = SORT_OPTIONS[sort_name]
    visible.sort(key=key_fn, reverse=reverse)

    st.caption(f"Showing {len(visible)} of {len(tasks)} task(s)")

    if not tasks:
        st.info("No tasks yet — add your first one using the form.", icon="📝")
    elif not visible:
        st.warning("No tasks match your filters. Try widening them.", icon="🔎")
    for task in visible:
        render_task_card(task)


def tasks_page() -> None:
    st.title("📝 Tasks")
    st.caption("Create, filter and manage everything on your plate.")

    editing = find_task(st.session_state.editing_id)
    if st.session_state.editing_id and editing is None:
        st.session_state.editing_id = None  # the task vanished (e.g. deleted elsewhere)

    form_col, list_col = st.columns([1, 2], gap="large")
    with form_col:
        render_task_form(editing)
    with list_col:
        render_task_list()


# ─────────────────────────────────────────────────────────────────────────────
# Page: Settings
# ─────────────────────────────────────────────────────────────────────────────
def handle_import(uploaded, mode: str) -> None:
    if uploaded.size > MAX_IMPORT_BYTES:
        st.error("File is too large (limit 2 MB).", icon="🚫")
        return
    try:
        payload = json.loads(uploaded.getvalue().decode("utf-8"))
        incoming, skipped = parse_task_list(payload)
    except UnicodeDecodeError:
        st.error("That file isn't valid UTF-8 text.", icon="🚫")
        return
    except json.JSONDecodeError as exc:
        st.error(f"Invalid JSON: {exc}", icon="🚫")
        return
    except ValueError as exc:
        st.error(str(exc), icon="🚫")
        return

    if not incoming:
        st.error("No valid tasks found in that file.", icon="🚫")
        return

    if mode == "Replace all tasks":
        st.session_state.tasks = incoming
        added = len(incoming)
    else:
        known = {t["id"] for t in st.session_state.tasks}
        fresh = [t for t in incoming if t["id"] not in known]
        st.session_state.tasks.extend(fresh)
        added = len(fresh)

    st.session_state.editing_id = None
    if save_tasks():
        extra = f" ({skipped} invalid skipped)" if skipped else ""
        flash(f"Imported {added} task(s){extra}.", "📥")
    st.rerun()


def settings_page() -> None:
    tasks = st.session_state.tasks
    st.title("⚙️ Settings")
    st.caption("Back up your data, restore it, or tidy up.")

    left, right = st.columns(2, gap="large")

    with left:
        st.subheader("📤 Export")
        st.write(f"You have **{len(tasks)}** task(s).")
        e1, e2 = st.columns(2)
        e1.download_button(
            "Download JSON",
            data=json.dumps(tasks, indent=2),
            file_name="tasks.json",
            mime="application/json",
            disabled=not tasks,
        )
        e2.download_button(
            "Download CSV",
            data=pd.DataFrame(tasks).to_csv(index=False) if tasks else "",
            file_name="tasks.csv",
            mime="text/csv",
            disabled=not tasks,
        )

        st.divider()
        st.subheader("📥 Import")
        uploaded = st.file_uploader("Choose a tasks.json file", type=["json"])
        mode = st.radio("How should it be imported?", ["Merge with existing", "Replace all tasks"], horizontal=True)
        if st.button("Import file", disabled=uploaded is None, type="primary"):
            handle_import(uploaded, mode)

    with right:
        st.subheader("✨ Sample data")
        st.write("Add a handful of example tasks to explore the app.")
        st.button("Load sample tasks", on_click=cb_load_samples)

        st.divider()
        st.subheader("🚨 Danger zone")
        completed = sum(t["status"] == "Done" for t in tasks)
        st.button(
            f"Clear {completed} completed task(s)",
            on_click=cb_clear_completed,
            disabled=completed == 0,
        )
        st.checkbox("I understand deleting everything can't be undone", key="confirm_wipe")
        st.button(
            "Delete ALL tasks",
            type="primary",
            on_click=cb_delete_all,
            disabled=not (st.session_state.get("confirm_wipe") and tasks),
        )

        st.divider()
        st.caption(f"💾 Storage file: `{DATA_FILE}`")


# ─────────────────────────────────────────────────────────────────────────────
# App shell: navigation + sidebar summary
# ─────────────────────────────────────────────────────────────────────────────
init_state()
show_flashes()

PAGE_DASHBOARD = st.Page(dashboard_page, title="Dashboard", icon="📊", default=True)
PAGE_TASKS = st.Page(tasks_page, title="Tasks", icon="📝", url_path="tasks")
PAGE_SETTINGS = st.Page(settings_page, title="Settings", icon="⚙️", url_path="settings")

navigation = st.navigation([PAGE_DASHBOARD, PAGE_TASKS, PAGE_SETTINGS])

with st.sidebar:
    summary = compute_stats(st.session_state.tasks)
    st.divider()
    st.caption("YOUR PROGRESS")
    st.progress(summary["rate"], text=f"{summary['done']} of {summary['total']} tasks done")
    if summary["overdue"]:
        st.error(f"{summary['overdue']} overdue task(s)", icon="⏰")
    st.caption(f"💾 Auto-saved to `{DATA_FILE.name}`")

try:
    navigation.run()
except Exception as exc:  # last-resort safety net so the app never shows a raw crash
    st.error(f"Something went wrong: {exc}", icon="💥")
    st.caption("Your saved tasks are safe. Try switching pages or refreshing the browser.")

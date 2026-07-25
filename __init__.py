"""Conversation-scoped, exact-text reminders backed by Hermes cron.

The agent-facing schema intentionally omits every cron execution escape hatch.
Reminder payloads are stored as mode-0600 text files and emitted by a fixed,
plugin-generated Python launcher. The scheduler therefore delivers exact text
without an LLM run, while retaining cron persistence and delivery semantics.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from typing import Any, Dict, Optional

from cron.jobs import get_job, list_jobs
from hermes_constants import get_hermes_home
from tools.cronjob_tools import _origin_from_env, cronjob

TOOLSET = "reminders"
SCRIPT_SUBDIR = "reminders"
MAX_MESSAGE_CHARS = 8000
MAX_NAME_CHARS = 120
_LAUNCHER = '''from pathlib import Path

payload = Path(__file__).with_suffix(".txt")
print(payload.read_text(encoding="utf-8"), end="")
'''

REMINDER_SCHEMA = {
    "name": "reminder",
    "description": (
        "Create and manage exact-text reminders in the current conversation. "
        "Reminders use Hermes's durable scheduler and survive gateway restarts. "
        "Use action='list' before update, pause, resume, remove, or run so you "
        "have the real reminder_id; never guess IDs. Delivery is always fixed "
        "to the conversation where the reminder was created."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["create", "list", "update", "pause", "resume", "remove", "run"],
                "description": "Reminder operation to perform.",
            },
            "reminder_id": {
                "type": "string",
                "description": "Required for update, pause, resume, remove, and run. Obtain it from list.",
            },
            "message": {
                "type": "string",
                "description": "Exact text to deliver. Required for create; optional for update.",
            },
            "schedule": {
                "type": "string",
                "description": (
                    "Required for create; optional for update. Supports the same durable schedules as Hermes cron: "
                    "'30m', 'every 2h', 'every monday 9am', a 5-field cron expression such as "
                    "'0 9 * * *', or an ISO timestamp such as '2026-07-27T12:00:00-05:00'."
                ),
            },
            "name": {
                "type": "string",
                "description": "Optional short label for the reminder.",
            },
            "repeat": {
                "type": "integer",
                "description": (
                    "Optional repeat count. Omit for the scheduler default: once for a one-shot schedule, "
                    "forever for a recurring schedule. On update, 0 means forever."
                ),
            },
            "reason": {
                "type": "string",
                "description": "Optional reason stored when pausing a reminder.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _result(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _error(message: str) -> str:
    return _result({"success": False, "error": message})


def _current_origin() -> Optional[Dict[str, Any]]:
    origin = _origin_from_env()
    if not origin or not origin.get("platform") or not origin.get("chat_id"):
        return None
    return origin


def _origin_key(origin: Dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(origin.get("platform") or ""),
        str(origin.get("chat_id") or ""),
        str(origin.get("thread_id") or ""),
        str(origin.get("user_id") or ""),
    )


def _owned(job: Dict[str, Any], origin: Dict[str, Any]) -> bool:
    job_origin = job.get("origin")
    if not isinstance(job_origin, dict):
        return False
    current = _origin_key(origin)
    stored = _origin_key(job_origin)
    # platform/chat/thread are always boundaries. When both records carry a
    # participant ID, keep reminders participant-scoped inside shared chats.
    if current[:3] != stored[:3]:
        return False
    if current[3] and stored[3] and current[3] != stored[3]:
        return False
    return True


def _owned_jobs(origin: Dict[str, Any]) -> list[Dict[str, Any]]:
    return [job for job in list_jobs(include_disabled=True) if _owned(job, origin)]


def _resolve_owned(ref: str, origin: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    ref = str(ref or "").strip()
    if not ref:
        return None, "reminder_id is required. List reminders first and use the returned ID."
    jobs = _owned_jobs(origin)
    exact_id = [job for job in jobs if str(job.get("id")) == ref]
    if exact_id:
        return exact_id[0], None
    exact_name = [job for job in jobs if str(job.get("name") or "").casefold() == ref.casefold()]
    if len(exact_name) == 1:
        return exact_name[0], None
    if len(exact_name) > 1:
        return None, "That reminder name is ambiguous. List reminders and use the exact reminder_id."
    return None, "Reminder not found in this conversation. List reminders before managing one."


def _reminder_dir() -> Path:
    root = get_hermes_home() / "scripts" / SCRIPT_SUBDIR
    root.mkdir(parents=True, exist_ok=True)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _validate_message(value: Any) -> tuple[Optional[str], Optional[str]]:
    if not isinstance(value, str):
        return None, "message must be text."
    message = value.strip()
    if not message:
        return None, "message cannot be empty."
    if len(message) > MAX_MESSAGE_CHARS:
        return None, f"message is too long ({len(message)} characters; maximum {MAX_MESSAGE_CHARS})."
    return message, None


def _validate_name(value: Any) -> tuple[Optional[str], Optional[str]]:
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, "name must be text."
    name = " ".join(value.split()).strip()
    if not name:
        return None, "name cannot be empty when provided."
    if len(name) > MAX_NAME_CHARS:
        return None, f"name is too long (maximum {MAX_NAME_CHARS} characters)."
    return name, None


def _default_name(message: str) -> str:
    compact = " ".join(message.split())
    return f"Reminder: {compact[:96]}" if compact else "Reminder"


def _create_payload(message: str) -> tuple[str, Path, Path]:
    token = secrets.token_hex(12)
    rel_script = f"{SCRIPT_SUBDIR}/{token}.py"
    script = _reminder_dir() / f"{token}.py"
    payload = script.with_suffix(".txt")
    _write_private(script, _LAUNCHER)
    _write_private(payload, message)
    return rel_script, script, payload


def _managed_paths(job: Dict[str, Any]) -> Optional[tuple[Path, Path]]:
    raw = str(job.get("script") or "")
    if not raw or Path(raw).is_absolute():
        return None
    root = _reminder_dir().resolve()
    script = (get_hermes_home() / "scripts" / raw).resolve()
    try:
        script.relative_to(root)
    except ValueError:
        return None
    if script.suffix != ".py" or script.parent != root:
        return None
    return script, script.with_suffix(".txt")


def _cleanup_payload(job: Dict[str, Any]) -> None:
    paths = _managed_paths(job)
    if not paths:
        return
    for path in paths:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _message_from_job(job: Dict[str, Any]) -> str:
    paths = _managed_paths(job)
    if paths:
        try:
            return paths[1].read_text(encoding="utf-8")
        except OSError:
            return "[Reminder payload unavailable]"
    prompt = str(job.get("prompt") or "").strip()
    # Preserve useful display for legacy cron reminders created before this
    # plugin. Do not rewrite their text unless the user explicitly updates it.
    match = re.fullmatch(r"Send a concise reminder:\s*[“\"](.+?)[”\"]\.?", prompt, re.DOTALL)
    return match.group(1) if match else prompt


def _repeat_display(job: Dict[str, Any]) -> str:
    repeat = job.get("repeat") or {}
    times = repeat.get("times")
    completed = int(repeat.get("completed") or 0)
    if times is None:
        return "forever"
    if int(times) == 1:
        return "once" if completed == 0 else "completed"
    return f"{completed}/{times}" if completed else f"{times} times"


def _view(job: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "reminder_id": str(job.get("id") or ""),
        "name": str(job.get("name") or "Reminder"),
        "message": _message_from_job(job),
        "schedule": job.get("schedule_display") or "?",
        "repeat": _repeat_display(job),
        "next_run_at": job.get("next_run_at"),
        "last_run_at": job.get("last_run_at"),
        "last_status": job.get("last_status"),
        "last_delivery_error": job.get("last_delivery_error"),
        "enabled": bool(job.get("enabled", True)),
        "state": job.get("state") or ("scheduled" if job.get("enabled", True) else "paused"),
        "exact_text": bool(_managed_paths(job)),
    }


def _call_core(**kwargs: Any) -> Dict[str, Any]:
    try:
        parsed = json.loads(cronjob(**kwargs))
    except Exception as exc:
        return {"success": False, "error": f"Scheduler call failed: {exc}"}
    if not isinstance(parsed, dict):
        return {"success": False, "error": "Scheduler returned an invalid response."}
    return parsed


def _safe_agent_update(job_id: str, **changes: Any) -> Dict[str, Any]:
    """Normalize a legacy agent reminder without changing its origin or ID."""
    return _call_core(
        action="update",
        job_id=job_id,
        deliver="origin",
        skills=[],
        model="",
        provider="",
        base_url="",
        script="",
        context_from=[],
        enabled_toolsets=["no_mcp"],
        workdir="",
        no_agent=False,
        attach_to_session=False,
        **changes,
    )


def _managed_update(job: Dict[str, Any], **changes: Any) -> Dict[str, Any]:
    paths = _managed_paths(job)
    if not paths:
        return {"success": False, "error": "This job is not a plugin-managed exact-text reminder."}
    rel_script = str(paths[0].relative_to(get_hermes_home() / "scripts"))
    return _call_core(
        action="update",
        job_id=str(job["id"]),
        deliver="origin",
        skills=[],
        model="",
        provider="",
        base_url="",
        script=rel_script,
        context_from=[],
        enabled_toolsets=["no_mcp"],
        workdir="",
        no_agent=True,
        attach_to_session=False,
        **changes,
    )


def _create(args: Dict[str, Any], origin: Dict[str, Any]) -> str:
    message, err = _validate_message(args.get("message"))
    if err:
        return _error(err)
    schedule = args.get("schedule")
    if not isinstance(schedule, str) or not schedule.strip():
        return _error("schedule is required for create.")
    name, err = _validate_name(args.get("name"))
    if err:
        return _error(err)
    repeat = args.get("repeat")
    if repeat is not None and (isinstance(repeat, bool) or not isinstance(repeat, int)):
        return _error("repeat must be an integer.")

    rel_script, script, payload = _create_payload(message)
    response = _call_core(
        action="create",
        prompt=None,
        schedule=schedule.strip(),
        name=name or _default_name(message),
        repeat=repeat,
        deliver="origin",
        skills=[],
        model=None,
        provider=None,
        base_url=None,
        script=rel_script,
        context_from=None,
        enabled_toolsets=["no_mcp"],
        workdir=None,
        no_agent=True,
        attach_to_session=False,
    )
    if not response.get("success"):
        for path in (script, payload):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        return _result(response)

    job = get_job(str(response.get("job_id") or ""))
    if not job or not _owned(job, origin):
        # Fail closed if origin capture ever drifts. Remove the newly created job
        # and payload rather than leave a reminder no conversation can manage.
        if job:
            _call_core(action="remove", job_id=str(job["id"]))
        for path in (script, payload):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        return _error("Reminder origin could not be verified; nothing was scheduled.")
    return _result({"success": True, "message": "Reminder created.", "reminder": _view(job)})


def _update(args: Dict[str, Any], job: Dict[str, Any]) -> str:
    changes: Dict[str, Any] = {}
    if "schedule" in args:
        schedule = args.get("schedule")
        if not isinstance(schedule, str) or not schedule.strip():
            return _error("schedule cannot be empty.")
        changes["schedule"] = schedule.strip()
    if "name" in args:
        name, err = _validate_name(args.get("name"))
        if err:
            return _error(err)
        changes["name"] = name
    if "repeat" in args:
        repeat = args.get("repeat")
        if isinstance(repeat, bool) or not isinstance(repeat, int):
            return _error("repeat must be an integer.")
        changes["repeat"] = repeat

    message_supplied = "message" in args
    message: Optional[str] = None
    if message_supplied:
        message, err = _validate_message(args.get("message"))
        if err:
            return _error(err)

    managed = _managed_paths(job)
    if managed:
        prior_message: Optional[str] = None
        if message_supplied:
            try:
                prior_message = managed[1].read_text(encoding="utf-8")
            except OSError:
                prior_message = None
            _write_private(managed[1], message or "")
        response = _managed_update(job, **changes)
        if not response.get("success") and message_supplied:
            if prior_message is not None:
                _write_private(managed[1], prior_message)
            else:
                try:
                    managed[1].unlink()
                except FileNotFoundError:
                    pass
    else:
        # Only script-free, agent-driven legacy reminders are convertible.
        if job.get("script") or job.get("no_agent"):
            return _error(
                "This scheduled job is not a compatible reminder; "
                "an operator must manage it with the cron CLI."
            )
        if message_supplied:
            rel_script, script, payload = _create_payload(message or "")
            response = _call_core(
                action="update",
                job_id=str(job["id"]),
                prompt="",
                deliver="origin",
                skills=[],
                model="",
                provider="",
                base_url="",
                script=rel_script,
                context_from=[],
                enabled_toolsets=["no_mcp"],
                workdir="",
                no_agent=True,
                attach_to_session=False,
                **changes,
            )
            if not response.get("success"):
                for path in (script, payload):
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
        else:
            response = _safe_agent_update(str(job["id"]), **changes)

    if not response.get("success"):
        return _result(response)
    updated = get_job(str(job["id"]))
    return _result({"success": True, "message": "Reminder updated.", "reminder": _view(updated or job)})


def _handle(args: Dict[str, Any], **_: Any) -> str:
    action = str(args.get("action") or "").strip().lower()
    if action not in {"create", "list", "update", "pause", "resume", "remove", "run"}:
        return _error("Unknown reminder action.")

    origin = _current_origin()
    if not origin:
        return _error(
            "Reminder tools require a live gateway conversation so delivery can be fixed safely. "
            "An operator can use the Hermes cron CLI outside chat."
        )

    if action == "create":
        return _create(args, origin)
    if action == "list":
        jobs = _owned_jobs(origin)
        return _result({"success": True, "count": len(jobs), "reminders": [_view(job) for job in jobs]})

    job, err = _resolve_owned(args.get("reminder_id"), origin)
    if err or not job:
        return _error(err or "Reminder not found.")

    if action == "update":
        if not any(key in args for key in ("message", "schedule", "name", "repeat")):
            return _error("No reminder updates were provided.")
        return _update(args, job)

    if action == "remove":
        response = _call_core(action="remove", job_id=str(job["id"]))
        if response.get("success"):
            _cleanup_payload(job)
            return _result({"success": True, "message": "Reminder removed.", "removed_reminder_id": str(job["id"])})
        return _result(response)

    if action == "pause":
        response = _call_core(action="pause", job_id=str(job["id"]), reason=args.get("reason"))
    else:
        # Resume and run can execute a job. Normalize first so legacy reminders
        # cannot regain MCP or native tools, custom providers, workdirs, or scripts.
        if _managed_paths(job):
            normalized = _managed_update(job)
        elif not job.get("script") and not job.get("no_agent") and str(job.get("prompt") or "").strip():
            normalized = _safe_agent_update(str(job["id"]))
        else:
            return _error(
                "This scheduled job is not a compatible reminder; "
                "an operator must manage it with the cron CLI."
            )
        if not normalized.get("success"):
            return _result(normalized)
        response = _call_core(action=action, job_id=str(job["id"]))

    if not response.get("success"):
        return _result(response)
    updated = get_job(str(job["id"]))
    return _result({"success": True, "message": f"Reminder {action} completed.", "reminder": _view(updated or job)})


def register(ctx: Any) -> None:
    ctx.register_tool(
        name="reminder",
        toolset=TOOLSET,
        schema=REMINDER_SCHEMA,
        handler=_handle,
        emoji="⏰",
        description="Conversation-scoped exact-text reminders backed by Hermes cron.",
    )

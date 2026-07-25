"""Tests for the standalone safe-reminders plugin.

Run in a subprocess with HERMES_HOME pointing at a temporary profile so cron
module constants cannot touch a real Hermes job database.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

PLUGIN_FILE = Path(__file__).resolve().parents[1] / "__init__.py"


def _load_plugin():
    spec = importlib.util.spec_from_file_location("safe_reminders_under_test", PLUGIN_FILE)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def plugin(monkeypatch):
    # The test process is launched with a disposable HERMES_HOME before cron
    # modules are imported. Reset its durable stores before every test.
    home = Path(os.environ["HERMES_HOME"])
    from cron.jobs import save_jobs
    save_jobs([])
    shutil.rmtree(home / "scripts" / "reminders", ignore_errors=True)
    module = _load_plugin()
    origin = {
        "platform": "discord",
        "chat_id": "chat-a",
        "chat_name": "test",
        "thread_id": None,
        "user_id": "user-a",
    }
    monkeypatch.setattr(module, "_current_origin", lambda: origin)
    monkeypatch.setattr(module, "_origin_from_env", lambda: origin)
    # tools.cronjob_tools imported its own reference; patch that too.
    import tools.cronjob_tools as cron_tools
    monkeypatch.setattr(cron_tools, "_origin_from_env", lambda: origin)
    return module


def call(plugin, **args):
    return json.loads(plugin._handle(args))


def test_create_is_exact_model_free_and_origin_scoped(plugin):
    out = call(plugin, action="create", message="Take the bread out. 🥖", schedule="30m")
    assert out["success"] is True
    reminder_id = out["reminder"]["reminder_id"]
    job = plugin.get_job(reminder_id)
    assert job["origin"]["chat_id"] == "chat-a"
    assert job["deliver"] == "origin"
    assert job["no_agent"] is True
    assert job["enabled_toolsets"] == ["no_mcp"]
    assert job["skills"] == []
    assert job["model"] is None
    assert job["provider"] is None
    assert job["base_url"] is None
    assert job["workdir"] is None
    assert job["context_from"] is None
    paths = plugin._managed_paths(job)
    assert paths is not None
    assert paths[1].read_text(encoding="utf-8") == "Take the bread out. 🥖"
    assert paths[0].stat().st_mode & 0o777 == 0o600
    assert paths[1].stat().st_mode & 0o777 == 0o600
    assert "Take the bread" not in paths[0].read_text(encoding="utf-8")


def test_text_cannot_become_python(plugin):
    payload = "'); __import__('os').system('touch /tmp/should-not-exist'); #"
    out = call(plugin, action="create", message=payload, schedule="30m")
    assert out["success"] is True
    job = plugin.get_job(out["reminder"]["reminder_id"])
    script, text = plugin._managed_paths(job)
    assert payload == text.read_text(encoding="utf-8")
    assert payload not in script.read_text(encoding="utf-8")
    from cron.scheduler import _run_job_script
    ok, emitted = _run_job_script(job["script"])
    assert ok is True
    assert emitted == payload


def test_failed_update_restores_original_payload(plugin):
    created = call(plugin, action="create", message="Original", schedule="30m")
    rid = created["reminder"]["reminder_id"]
    failed = call(
        plugin,
        action="update",
        reminder_id=rid,
        message="Should roll back",
        schedule="not a real schedule",
    )
    assert failed["success"] is False
    assert plugin._message_from_job(plugin.get_job(rid)) == "Original"


def test_list_and_mutation_are_conversation_scoped(plugin, monkeypatch):
    own = call(plugin, action="create", message="Own reminder", schedule="30m")
    own_id = own["reminder"]["reminder_id"]
    other_origin = {
        "platform": "discord",
        "chat_id": "chat-b",
        "chat_name": "other",
        "thread_id": None,
        "user_id": "user-b",
    }
    monkeypatch.setattr(plugin, "_current_origin", lambda: other_origin)
    monkeypatch.setattr(plugin, "_origin_from_env", lambda: other_origin)
    import tools.cronjob_tools as cron_tools
    monkeypatch.setattr(cron_tools, "_origin_from_env", lambda: other_origin)
    other = call(plugin, action="create", message="Other reminder", schedule="30m")
    assert other["success"] is True
    listed = call(plugin, action="list")
    assert listed["count"] == 1
    assert listed["reminders"][0]["message"] == "Other reminder"
    denied = call(plugin, action="remove", reminder_id=own_id)
    assert denied["success"] is False
    assert plugin.get_job(own_id) is not None


def test_update_changes_payload_without_changing_id_or_origin(plugin):
    created = call(plugin, action="create", message="First", schedule="30m")
    rid = created["reminder"]["reminder_id"]
    before = plugin.get_job(rid)
    updated = call(
        plugin,
        action="update",
        reminder_id=rid,
        message="Second",
        schedule="every 2h",
        name="Kitchen",
    )
    assert updated["success"] is True
    after = plugin.get_job(rid)
    assert after["id"] == rid
    assert after["origin"] == before["origin"]
    assert after["deliver"] == "origin"
    assert after["enabled_toolsets"] == ["no_mcp"]
    assert plugin._message_from_job(after) == "Second"


def test_pause_resume_and_remove_cleanup(plugin):
    created = call(plugin, action="create", message="Later", schedule="every 2h")
    rid = created["reminder"]["reminder_id"]
    paths = plugin._managed_paths(plugin.get_job(rid))
    assert call(plugin, action="pause", reminder_id=rid)["success"] is True
    assert plugin.get_job(rid)["enabled"] is False
    assert call(plugin, action="resume", reminder_id=rid)["success"] is True
    assert plugin.get_job(rid)["enabled"] is True
    assert call(plugin, action="remove", reminder_id=rid)["success"] is True
    assert plugin.get_job(rid) is None
    assert paths and not paths[0].exists() and not paths[1].exists()


def test_schema_has_no_escape_fields(plugin):
    properties = plugin.REMINDER_SCHEMA["parameters"]["properties"]
    forbidden = {
        "script", "workdir", "skills", "model", "provider", "base_url",
        "enabled_toolsets", "context_from", "no_agent", "deliver",
        "attach_to_session", "prompt", "command", "path",
    }
    assert forbidden.isdisjoint(properties)
    assert plugin.REMINDER_SCHEMA["parameters"]["additionalProperties"] is False


def test_requires_gateway_origin(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_current_origin", lambda: None)
    out = call(plugin, action="list")
    assert out["success"] is False
    assert "live gateway conversation" in out["error"]


def test_rejects_empty_and_oversized_messages(plugin):
    assert call(plugin, action="create", message="   ", schedule="30m")["success"] is False
    huge = "x" * (plugin.MAX_MESSAGE_CHARS + 1)
    assert call(plugin, action="create", message=huge, schedule="30m")["success"] is False

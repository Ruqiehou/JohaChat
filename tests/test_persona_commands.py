"""人设管理命令测试。"""
from __future__ import annotations

import asyncio
import json

import pytest


@pytest.fixture
def persona_env(tmp_path, monkeypatch):
    import importlib

    pm_mod = importlib.import_module("joha.managers.persona_manager")

    registry = tmp_path / "persona_registry.json"
    personas_dir = tmp_path / "personas"
    (personas_dir / "main").mkdir(parents=True)

    registry.write_text(json.dumps({
        "a": {
            "display_name": "小明",
            "description": "旧人设",
            "traits_override": {"expression": {"humor": 7}},
            "created_at": "2024-01-01",
        },
        "b": {
            "display_name": "小红",
            "description": "新人设",
            "traits_override": {},
            "created_at": "2026-01-01",
        },
        "c": {
            "display_name": "小 红",
            "description": "带空格显示名",
            "traits_override": {},
            "created_at": "2026-01-02",
        },
        "_active": "a",
        "_bindings": {},
        "_instance_persona": {"main": "a"},
        "_instance_bindings": {"main": {"200": "b"}},
        "_version": 1,
    }, ensure_ascii=False), encoding="utf-8")
    (personas_dir / "main" / "a.json").write_text(json.dumps({
        "id": "a",
        "sections": [
            {"title": "开场", "content": "你是小明。"},
            {"title": "性格", "content": "随和。"},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    mgr = pm_mod.PersonaManager(
        registry_file=str(registry), personas_dir=str(personas_dir),
    )
    mgr.set_active_instance("main")
    monkeypatch.setattr(pm_mod, "persona_manager", mgr)
    return {"manager": mgr, "registry": registry}


def _run(cmd, **kwargs):
    kwargs.setdefault("bot_api", None)
    kwargs.setdefault("reply_message_id", 0)
    kwargs.setdefault("group_id", 100)
    return asyncio.run(cmd(**kwargs))


def test_persona_list_shows_usage_and_bindings(persona_env):
    from joha.commands.commands_persona import cmd_persona_list

    out = _run(cmd_persona_list)

    assert "当前实例: main" in out
    assert "a (小明)" in out
    assert "绑定群: 200" in out
    assert "用法:" in out


def test_persona_info_uses_group_effective_persona(persona_env):
    from joha.commands.commands_persona import cmd_persona_info

    out_bound = _run(cmd_persona_info, userid="1", group_id=200, args=["/人设信息"])
    assert "b（小红）" in out_bound

    out_default = _run(cmd_persona_info, userid="1", group_id=100, args=["/人设信息"])
    assert "a（小明）" in out_default
    assert "分段人设（2 节）" in out_default
    assert "开场、性格" in out_default

    out_by_name = _run(cmd_persona_info, userid="1", group_id=100, args=["/人设信息", "小红"])
    assert "b（小红）" in out_by_name


def test_switch_persona_by_display_name_persists_instance(persona_env):
    from joha.commands.commands_persona import cmd_switch_persona

    mgr = persona_env["manager"]

    out = _run(cmd_switch_persona, userid="1", group_id=100, args=["/切换人设", "小", "红"])
    assert "✅" in out
    assert "c（小 红）" in out
    assert mgr.get_active_persona_name() == "c"
    assert mgr.get_instance_persona("main") == "c"

    saved = json.loads(persona_env["registry"].read_text(encoding="utf-8"))
    assert saved["_instance_persona"]["main"] == "c"


def test_bind_persona_by_display_name_and_unbind(persona_env):
    from joha.commands.commands_persona import cmd_bind_persona

    mgr = persona_env["manager"]

    out = _run(cmd_bind_persona, userid="1", group_id=100, args=["/绑定人设", "小红"])
    assert "✅" in out and "b（小红）" in out
    assert mgr.get_instance_bindings("main")["100"] == "b"
    assert mgr.get_group_persona_name("100") == "b"

    out = _run(cmd_bind_persona, userid="1", group_id=200, args=["/绑定人设", "100", "小明"])
    assert "✅" in out
    assert mgr.get_instance_bindings("main")["100"] == "a"

    out = _run(cmd_bind_persona, userid="1", group_id=200, args=["/绑定人设", "100", "解绑"])
    assert "已解除" in out
    assert "100" not in mgr.get_instance_bindings("main")
    assert mgr.get_group_persona_name("100") == mgr.get_active_persona_name()

    status = _run(cmd_bind_persona, userid="1", group_id=100, args=["/绑定人设"])
    assert "本群(100)" in status
    assert "未绑定" in status


def test_persona_bindings_shows_display_names(persona_env):
    from joha.commands.commands_persona import cmd_persona_bindings

    out = _run(cmd_persona_bindings, args=["/人设绑定", "main"])

    assert "实例 main" in out
    assert "200 → b（小红）" in out

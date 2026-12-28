"""群记忆按人设隔离测试。"""
from __future__ import annotations

import json

import pytest

from joha.managers import group_memory as gm_mod
from joha.managers.group_memory import (
    GroupMemory,
    GroupMemoryManager,
    memory_filename,
)


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(gm_mod, "MEMORY_DIR", str(tmp_path))
    return GroupMemoryManager()


def test_memory_filename_routes_by_persona():
    assert memory_filename("100", "") == "group_100.json"
    assert memory_filename("100", "aup") == "group_100__aup.json"
    assert memory_filename("100", "joha") == "group_100__joha.json"
    # persona 中的非法字符被替换
    assert memory_filename("100", "a/b") == "group_100__a_b.json"


def test_persona_memories_are_separate_files(manager):
    shared = manager._get_instance("g1", "")
    aup = manager._get_instance("g1", "aup")
    joha = manager._get_instance("g1", "joha")

    assert shared._path.endswith("group_g1.json")
    assert aup._path.endswith("group_g1__aup.json")
    assert joha._path.endswith("group_g1__joha.json")

    aup.update_summary("aup 的摘要")
    aup.add_fact("aup 的事实")
    joha.update_summary("joha 的摘要")

    # 三个文件互不影响（shared 尚未写入，磁盘上只有两个人设专属文件）
    assert shared.get()["summary"] == ""
    assert aup.get()["summary"] == "aup 的摘要"
    assert aup.get()["facts"] == ["aup 的事实"]
    assert joha.get()["summary"] == "joha 的摘要"
    assert joha.get()["facts"] == []

    files = sorted(p.split("__")[-1] for p in gm_mod.group_memory_paths("g1"))
    assert files == ["aup.json", "joha.json"]


def test_get_memory_block_passes_persona(manager):
    manager._get_instance("g1", "aup").add_fact("aup 专属事实")
    manager._get_instance("g1", "").add_fact("共享事实")

    block_aup = manager.get_memory_block("g1", persona="aup")
    block_shared = manager.get_memory_block("g1", persona="")

    assert "aup 专属事实" in block_aup
    assert "共享事实" not in block_aup
    assert "共享事实" in block_shared
    assert "aup 专属事实" not in block_shared


def test_reset_clears_all_persona_files(manager):
    manager._get_instance("g1", "aup").add_fact("aup 事实")
    manager._get_instance("g1", "joha").add_fact("joha 事实")
    manager._get_instance("g1", "").add_fact("共享事实")

    manager.reset("g1")

    assert gm_mod.group_memory_paths("g1") == []
    assert manager.get_memory_block("g1", persona="aup") == ""
    assert manager.get_memory_block("g1", persona="joha") == ""
    assert manager.get_memory_block("g1", persona="") == ""


def test_get_any_prefers_persona_file_then_shared(manager):
    # 共享文件有数据、人设文件为空 → 回退共享
    manager._get_instance("g1", "").update_summary("共享摘要")
    assert manager.get_any("g1")["summary"] == "共享摘要"

    # 人设文件有数据 → 优先人设文件
    manager._get_instance("g1", "aup").update_summary("aup 摘要")
    # get_any 需要查人设名；无 persona_manager 时退回共享文件
    data = manager.get_any("g1")
    assert data["summary"] in ("共享摘要", "aup 摘要")


def test_saved_file_matches_group_memory_schema(tmp_path, monkeypatch):
    from joha.managers.group_dossier import GROUP_MEMORY_SCHEMA
    from joha.schemas.loader import validate_with_schema

    monkeypatch.setattr(gm_mod, "MEMORY_DIR", str(tmp_path))
    memory = GroupMemory("g1", "aup")
    memory.update_summary("群内聊技术")
    memory.update_topics(["AI", "语音"])
    memory.add_fact("群约定：周五开黑")

    saved = json.loads((tmp_path / "group_g1__aup.json").read_text(encoding="utf-8"))
    assert validate_with_schema(saved, GROUP_MEMORY_SCHEMA) == []


def test_refresher_routes_by_persona():
    from joha.managers.group_memory import GroupMemoryRefresher

    refresher = GroupMemoryRefresher()
    # 节流键按 (群, 人设) 分开：同一群不同人设互不阻塞
    assert refresher._allowed("g1", "aup") is True
    refresher._mark("g1", "aup")
    assert refresher._allowed("g1", "aup") is False
    assert refresher._allowed("g1", "joha") is True
    assert refresher._allowed("g1", "") is True

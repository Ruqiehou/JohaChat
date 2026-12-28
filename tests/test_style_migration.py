"""风格数据迁移测试：users/<QQ>/style.json → 用户画像 profile.style。"""
from __future__ import annotations

import json

import pytest

from joha.managers import user_profile as up_mod
from joha.managers.style_learner import StyleLearner
from joha.managers.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    monkeypatch.setattr(up_mod, "PROFILES_DIR", str(tmp_path))
    mgr = UserProfileManager()
    monkeypatch.setattr(up_mod, "user_profile_manager", mgr)
    return mgr


@pytest.fixture
def dirs(tmp_path):
    users_dir = tmp_path / "users"
    legacy_dir = tmp_path / "legacy_styles"
    users_dir.mkdir()
    legacy_dir.mkdir()
    return users_dir, legacy_dir


@pytest.fixture
def learner(dirs):
    users_dir, legacy_dir = dirs
    return StyleLearner(users_dir=str(users_dir), legacy_styles_dir=str(legacy_dir))


def _legacy_style(message_count: int) -> dict:
    return {
        "message_count": message_count,
        "avg_length": 8.0,
        "emoji_usage": 0.1,
        "common_particles": ["啊"],
        "sentence_types": {"statement": message_count},
        "sample_messages": ["哈哈 好耶"],
        "punctuation_avg": {"ellipsis": 0, "comma": 0, "period": 0,
                            "exclamation": 0, "question": 0, "tilde": 0},
        "english_ratio": 0.0,
        "network_slang_usage": 0.0,
        "common_slang": [],
        "formality_score": 0.0,
        "humor_score": 0.2,
        "sentiment_score": 0.5,
        "active_hours": {"20": 1},
        "vocabulary": ["哈哈"],
    }


def test_style_saved_into_profile(manager, learner, tmp_path):
    learner.learn_from_message("10001", "今天好开心哈哈哈")
    learner.save_all()

    profile = manager.peek("10001")
    assert profile is not None
    assert profile.style["message_count"] == 1

    raw = json.loads((tmp_path / "user_profiles.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == up_mod.PROFILE_STORE_VERSION
    assert raw["profiles"]["10001"]["style"]["message_count"] == 1
    # 不再生成旧的独立 style.json
    assert not (tmp_path / "users" / "10001" / "style.json").exists()

    from joha.managers import user_dossier as ud

    assert ud.validate_profile(profile.to_dict()) == []


def test_batch_migrate_legacy_style_files(manager, dirs, tmp_path):
    users_dir, legacy_dir = dirs
    user_dir = users_dir / "10002"
    user_dir.mkdir()
    (user_dir / "style.json").write_text(
        json.dumps(_legacy_style(5), ensure_ascii=False), encoding="utf-8",
    )
    (legacy_dir / "10003.json").write_text(
        json.dumps(_legacy_style(2), ensure_ascii=False), encoding="utf-8",
    )

    learner = StyleLearner(users_dir=str(users_dir), legacy_styles_dir=str(legacy_dir))
    migrated = learner.migrate_legacy_styles()

    assert migrated == 2
    assert manager.peek("10002").style["message_count"] == 5
    assert manager.peek("10003").style["message_count"] == 2
    assert not (user_dir / "style.json").exists()
    assert (user_dir / "style.json.migrated").exists()
    # 批量迁移后已落盘
    raw = json.loads((tmp_path / "user_profiles.json").read_text(encoding="utf-8"))
    assert raw["profiles"]["10002"]["style"]["message_count"] == 5
    assert raw["profiles"]["10003"]["style"]["message_count"] == 2


def test_lazy_migration_on_style_load(manager, dirs):
    users_dir, legacy_dir = dirs
    user_dir = users_dir / "10004"
    user_dir.mkdir()
    (user_dir / "style.json").write_text(
        json.dumps(_legacy_style(3), ensure_ascii=False), encoding="utf-8",
    )

    learner = StyleLearner(users_dir=str(users_dir), legacy_styles_dir=str(legacy_dir))
    learner.get_user_style_prompt("10004")

    assert manager.peek("10004").style["message_count"] == 3
    assert not (user_dir / "style.json").exists()
    assert (user_dir / "style.json.migrated").exists()


def test_migrate_keeps_existing_profile_style(manager, dirs):
    users_dir, legacy_dir = dirs
    manager.set_style("10005", {"message_count": 9, "avg_length": 1.0})
    user_dir = users_dir / "10005"
    user_dir.mkdir()
    (user_dir / "style.json").write_text(
        json.dumps(_legacy_style(1), ensure_ascii=False), encoding="utf-8",
    )

    learner = StyleLearner(users_dir=str(users_dir), legacy_styles_dir=str(legacy_dir))
    learner.migrate_legacy_styles()

    # 画像已有风格数据时不覆盖
    assert manager.peek("10005").style["message_count"] == 9
    # 旧文件仍会被备份，避免重复迁移
    assert not (user_dir / "style.json").exists()
    assert (user_dir / "style.json.migrated").exists()


def test_clear_style_clears_profile_and_legacy(manager, dirs, learner):
    users_dir, _legacy_dir = dirs
    learner.learn_from_message("10006", "哈哈 好耶")
    learner.save_all()

    user_dir = users_dir / "10006"
    user_dir.mkdir(exist_ok=True)
    (user_dir / "style.json").write_text("{}", encoding="utf-8")
    (user_dir / "style.json.migrated").write_text("{}", encoding="utf-8")

    learner.clear_user_style("10006")

    assert manager.peek("10006").style == {}
    assert "10006" not in learner.styles
    assert not (user_dir / "style.json").exists()
    assert not (user_dir / "style.json.migrated").exists()


def test_dossier_reads_style_from_profile(manager, learner):
    learner.learn_from_message("10001", "哈哈 好耶")
    learner.save_all()

    from joha.managers import user_dossier as ud

    dossier = ud.build_dossier("10001")
    assert ud.validate_dossier(dossier) == []
    assert dossier["style"]["message_count"] == 1

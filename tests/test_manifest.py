"""产物指纹清单（``h3.manifest``）的测试。

这张清单存在的唯一理由是：**改了参数之后重跑必须真的重跑**。
所以这里既测"同样的输入指纹不变"，也测"清单坏了不会炸流水线"。
"""

from __future__ import annotations

from pathlib import Path

from h3 import manifest


def test_fingerprint_is_stable_and_key_order_independent():
    a = manifest.fingerprint({"prompt": "a", "seed": 1, "refs": ["A1"]})
    b = manifest.fingerprint({"seed": 1, "refs": ["A1"], "prompt": "a"})
    assert a == b
    assert len(a) == 64


def test_fingerprint_changes_with_any_input():
    base = manifest.fingerprint({"prompt": "a", "seed": 1})
    assert base != manifest.fingerprint({"prompt": "b", "seed": 1})
    assert base != manifest.fingerprint({"prompt": "a", "seed": 2})


def test_file_digest_is_content_addressed(tmp_path: Path):
    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    first.write_bytes(b"same")
    second.write_bytes(b"same")
    assert manifest.file_digest(first) == manifest.file_digest(second)
    second.write_bytes(b"diff")
    assert manifest.file_digest(first) != manifest.file_digest(second)
    assert manifest.file_digest(tmp_path / "missing.png") == ""


def test_state_match_stale_unknown(tmp_path: Path):
    assert manifest.state(tmp_path, "A1.png", "k") == manifest.UNKNOWN
    assert manifest.mark(tmp_path, "A1.png", "k")
    assert manifest.state(tmp_path, "A1.png", "k") == manifest.MATCH
    assert manifest.state(tmp_path, "A1.png", "other") == manifest.STALE


def test_mark_round_trips_and_forget(tmp_path: Path):
    manifest.mark(tmp_path, "A1.png", "k1")
    manifest.mark(tmp_path, "S01.mp4", "k2")
    assert manifest.load(tmp_path) == {"A1.png": "k1", "S01.mp4": "k2"}
    manifest.forget(tmp_path, "A1.png")
    assert manifest.get(tmp_path, "A1.png") is None
    assert manifest.get(tmp_path, "S01.mp4") == "k2"


def test_corrupt_manifest_degrades_to_empty(tmp_path: Path):
    (tmp_path / manifest.MANIFEST_NAME).write_text("{not json", encoding="utf-8")
    assert manifest.load(tmp_path) == {}
    assert manifest.state(tmp_path, "A1.png", "k") == manifest.UNKNOWN
    # 还能正常写回去
    assert manifest.mark(tmp_path, "A1.png", "k")
    assert manifest.state(tmp_path, "A1.png", "k") == manifest.MATCH


def test_missing_directory_is_not_an_error(tmp_path: Path):
    target = tmp_path / "nested" / "deeper"
    assert manifest.mark(target, "x.png", "k")
    assert (target / manifest.MANIFEST_NAME).is_file()

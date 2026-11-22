"""风格包（StylePack）的回归测试。

重点守住四件事：

1. 旧 ``styles/*.txt`` 仍然能读，行为不变；
2. 目录式 ``style.toml`` 的字段、音效规则、视频头部都能生效；
3. 风格进入提示词/产物名/manifest/history，不是只换一段文本；
4. 默认风格不加后缀，非默认风格必须隔离，不能互相覆盖。
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from h3 import clip, prompts, styles


def _write_pack(root: Path, pack_id: str, *, video_header: str = "HEADER") -> Path:
    target = root / pack_id
    target.mkdir(parents=True)
    (target / "style.txt").write_text("A {0} style bible.".format(pack_id),
                                      encoding="utf-8")
    (target / "style.toml").write_text(
        f'''
id = "{pack_id}"
title = "Title {pack_id}"
description = "desc"
prompt_file = "style.txt"
anamorphic = false
aspect = 1.85
target_lufs = -23.0
video_header = "{video_header}"
default_sound = "fallback hum"

[[sound_rules]]
keys = ["雨", "rain"]
phrase = "rain on tin"
''',
        encoding="utf-8",
    )
    return target


def test_legacy_txt_still_loads(tmp_path: Path):
    (tmp_path / "legacy.txt").write_text("LEGACY STYLE", encoding="utf-8")

    pack = styles.load_style("legacy", directory=tmp_path)

    assert pack.id == "legacy"
    assert pack.prompt == "LEGACY STYLE"
    assert pack.video_header is None
    assert pack.version == "legacy"


def test_directory_pack_reads_metadata(tmp_path: Path):
    _write_pack(tmp_path, "demo")

    pack = styles.load_style("demo", directory=tmp_path)

    assert pack.id == "demo"
    assert pack.title == "Title demo"
    assert pack.prompt == "A demo style bible."
    assert pack.anamorphic is False
    assert pack.aspect == 1.85
    assert pack.target_lufs == -23.0
    assert pack.video_header == "HEADER"
    assert pack.default_sound == "fallback hum"
    assert pack.sound_rules == (
        styles.SoundRule(("雨", "rain"), "rain on tin"),
    )


def test_list_styles_skips_template_and_bad_packs(tmp_path: Path):
    _write_pack(tmp_path, "good")
    (tmp_path / "legacy.txt").write_text("LEGACY", encoding="utf-8")
    (tmp_path / "_template").mkdir()
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "style.toml").write_text("id = 'broken'", encoding="utf-8")

    ids = {pack.id for pack in styles.list_styles(tmp_path)}

    assert ids == {"good", "legacy"}


def test_check_styles_reports_a_missing_prompt(tmp_path: Path):
    _write_pack(tmp_path, "good")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "style.toml").write_text(
        'id = "broken"\ntitle = "x"\nprompt_file = "nope.txt"\n',
        encoding="utf-8",
    )

    problems = styles.check_styles(tmp_path)

    assert any(name == "broken" and "不存在" in error for name, error in problems)


def test_id_must_match_directory(tmp_path: Path):
    _write_pack(tmp_path, "real")
    manifest = tmp_path / "real" / "style.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('id = "real"', 'id = "other"'),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="目录名"):
        styles.load_style("real", directory=tmp_path)


def test_style_hash_changes_with_any_output_affecting_field(tmp_path: Path):
    _write_pack(tmp_path, "demo")
    pack = styles.load_style("demo", directory=tmp_path)
    base = styles.style_hash(pack)

    assert styles.style_hash(dataclasses.replace(pack, prompt=pack.prompt + "x")) != base
    assert styles.style_hash(dataclasses.replace(pack, video_header="OTHER")) != base
    assert styles.style_hash(dataclasses.replace(pack, aspect=2.0)) != base
    assert styles.style_hash(None) == styles.style_hash(None)


def test_style_suffix_keeps_default_clean():
    assert styles.with_style_suffix("clip", prompts.DEFAULT_STYLE_PACK) == "clip"
    assert styles.with_style_suffix("clip", None, explicit=True) == "clip@none"

    pack = styles.StylePack(id="noir", title="Noir", prompt="x")
    assert styles.with_style_suffix("clip", pack, explicit=True) == "clip@noir"


def test_default_pack_is_the_old_style_bible():
    pack = prompts.DEFAULT_STYLE_PACK
    assert pack.prompt == prompts.STYLE_BIBLE
    assert pack.video_header == prompts.WUXIA_VIDEO_HEADER
    assert pack.id == "wuxia"
    assert pack.builtin


def test_resolve_style_pack_aliases():
    assert prompts.resolve_style_pack("@default") is prompts.DEFAULT_STYLE_PACK
    assert prompts.resolve_style_pack("@none") is None
    assert prompts.resolve_style_pack(None) is None

    pack = prompts.resolve_style_pack("noir-1940s")
    assert pack is not None
    assert "1940s American film noir" in pack.prompt


def test_clip_uses_pack_video_header_and_sound():
    pack = prompts.resolve_style_pack("noir-1940s")
    texts = clip.compose_clip_prompts(
        "雨夜街头，风衣男人点烟", style=pack, refs_count=1,
    )

    assert "1940s American film noir" in texts.video
    assert "King Hu" not in texts.video
    assert "rain" in texts.soundscape
    assert "film noir" in texts.image


def test_asset_prompt_inherits_default_style():
    from h3 import runner
    from h3.assets import Asset

    asset = Asset(
        id="A1", title="t", width=2048, height=2048, seed=1,
        prompt="a portrait", style=None,
    )
    noir = prompts.resolve_style_pack("noir-1940s")

    text = runner.asset_prompt(asset, default_style=noir)
    assert "film noir" in text
    assert prompts.STYLE_BIBLE not in text


def test_story_split_uses_pack_sound_rules():
    from h3 import storyboard

    noir = prompts.resolve_style_pack("noir-1940s")
    scenes, _note = storyboard.split_scenes(
        "雨夜街头，风衣男人独行。然后他点了一支烟。", style=noir,
    )

    assert any("rain" in scene.soundscape for scene in scenes)
    assert all("bamboo" not in scene.soundscape for scene in scenes)


def test_history_records_style(tmp_path: Path):
    from h3 import history
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    assert history.record(
        settings, history.KIND_VIDEO, "clip/x", 1.0, style="noir-1940s",
    )

    entry = history.load(settings)[-1]
    assert entry.style == "noir-1940s"


def test_web_styles_api_lists_builtin_and_disk(tmp_path: Path):
    from fastapi.testclient import TestClient

    from h3.config import Settings
    from h3.web import app as web_app

    settings = Settings(work_dir=tmp_path)
    client = TestClient(web_app.create_app(settings))

    payload = client.get("/api/styles").json()

    ids = {row["id"] for row in payload["styles"]}
    assert {"wuxia", "noir-1940s", "cyberpunk-blade-runner"} <= ids
    assert all({"id", "title", "description"} <= set(row) for row in payload["styles"])


def test_cli_styles_list_show_check(capsys):
    from h3 import cli

    assert cli.main(["styles", "list"]) == 0
    out = capsys.readouterr().out
    assert "noir-1940s" in out
    assert "wuxia" in out

    assert cli.main(["styles", "show", "wuxia"]) == 0
    assert "胡金铨" in capsys.readouterr().out

    assert cli.main(["styles", "check"]) == 0


def test_cli_clip_adds_style_suffix_in_dry_run(tmp_path: Path, capsys):
    from h3 import cli

    code = cli.main([
        "clip", "雨夜街头", "--style", "noir-1940s", "--dry-run",
        "--work-dir", str(tmp_path), "--server", "http://127.0.0.1:9",
    ])

    assert code == 0
    out = capsys.readouterr().out
    assert "clip@noir-1940s" in out


def test_cli_story_adds_style_suffix_in_dry_run(tmp_path: Path, capsys):
    from h3 import cli

    code = cli.main([
        "story", "雨夜街头，风衣男人独行。然后他点了一支烟。",
        "--style", "noir-1940s", "--dry-run",
        "--work-dir", str(tmp_path), "--server", "http://127.0.0.1:9",
    ])

    assert code == 0
    out = capsys.readouterr().out
    assert "@noir-1940s" in out

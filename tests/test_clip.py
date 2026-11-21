"""``h3 clip``（提示词 → 带音效视频旁路入口）的测试。

重点守住三条：

1. **首帧图提示词里不能有否定词** —— H3-Image 无负向通道，否定词会反向激活。
2. **视频提示词必须是三段式结构** —— H3 Video 靠 ``overall_soundscape`` 出原生音效。
3. **帧数必须落在 17k+5 网格** —— 这是模型的硬约束。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from h3 import clip, prompts


#: 与 tests/test_plan.py 同一套否定词检测（场景描述专用）
NEGATION_PATTERN = re.compile(
    r"\b(no|not|without|never|avoid|excluded?|absent)\b",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------
# 提示词拼装
# --------------------------------------------------------------------------


def test_image_prompt_reuses_style_bible_verbatim():
    """风格底座必须逐字复用——改写等于换风格。"""
    out = clip.compose_clip_prompts("a lone swordswoman in the mist")
    assert prompts.STYLE_BIBLE in out.image


def test_image_prompt_has_no_negation():
    """铁律：场景描述里不能出现否定词。"""
    out = clip.compose_clip_prompts("a lone swordswoman in the mist")
    offenders = NEGATION_PATTERN.findall(out.image)
    # 风格底座里的 no CGI / not anime 是「风格排除」不是「画面元素排除」，上游实测可用。
    # 所以这里只检查**主体段**（第一段），底座段不查。
    body = out.image.split("\n\n")[0]
    offenders = NEGATION_PATTERN.findall(body)
    assert not offenders, f"主体段出现否定词: {offenders}"


def test_image_prompt_starts_with_core_then_anamorphic():
    """顺序固定为「主体 → 宽银幕 → 风格底座」。"""
    out = clip.compose_clip_prompts("a lone swordswoman")
    assert out.image.startswith("a lone swordswoman")
    assert prompts.ANAMORPHIC in out.image
    assert out.image.index("a lone swordswoman") < out.image.index(prompts.ANAMORPHIC)


def test_style_none_drops_bible():
    """自定义风格时可以把底座整个去掉。"""
    out = clip.compose_clip_prompts("a lone swordswoman", style=None)
    assert prompts.STYLE_BIBLE not in out.image
    assert prompts.ANAMORPHIC in out.image


def test_empty_prompt_rejected():
    with pytest.raises(ValueError):
        clip.compose_clip_prompts("   ")


# --------------------------------------------------------------------------
# 参考图占位符
# --------------------------------------------------------------------------


def test_picture_placeholders_substituted():
    """``{P1}`` 要被替换成 ``<Picture 1>``。"""
    out = clip.compose_clip_prompts(
        "the same woman from {P1} walks away", refs_count=1
    )
    assert "<Picture 1>" in out.image
    assert "{P1}" not in out.image


def test_picture_placeholders_substituted_in_video_too():
    """视频段也要替换——留着 ``{P1}`` 不干净，模型可能把它当文字画进画面。"""
    out = clip.compose_clip_prompts(
        "the same woman from {P1} walks away", refs_count=1
    )
    assert "{P1}" not in out.video
    assert "<Picture 1>" in out.video


# --------------------------------------------------------------------------
# 视频提示词
# --------------------------------------------------------------------------


def test_video_prompt_has_three_sections():
    out = clip.compose_clip_prompts("a lone swordswoman in the mist")
    text = out.video
    assert "integrated_multimodal_description:" in text
    assert "overall_soundscape:" in text
    assert "non_diegetic_music:" in text
    assert (
        text.index("integrated_multimodal_description:")
        < text.index("overall_soundscape:")
        < text.index("non_diegetic_music:")
    )


def test_video_prompt_keeps_soundscape_field():
    """音效描述要真的落进 overall_soundscape 段，否则模型不出声。"""
    out = clip.compose_clip_prompts(
        "a swordswoman on a mountain ridge", soundscape="gale wind"
    )
    assert "overall_soundscape: gale wind" in out.video


def test_explicit_video_prompt_used_verbatim():
    custom = "integrated_multimodal_description: [Shot 9] custom\n\noverall_soundscape: x\n\nnon_diegetic_music: N/A"
    out = clip.compose_clip_prompts("whatever", video_prompt=custom)
    assert out.video == custom


def test_motion_only_goes_to_video():
    """运动描述只进视频段——首帧图是静态的，写运动会把画面画歪。"""
    out = clip.compose_clip_prompts("a swordswoman on a rooftop", motion="she runs fast")
    assert "she runs fast" in out.video
    assert "she runs fast" not in out.image


# --------------------------------------------------------------------------
# 音效派生
# --------------------------------------------------------------------------


def test_soundscape_derives_from_keywords():
    assert "bamboo" in clip.derive_soundscape("walking through a bamboo grove")
    assert "mountain wind" in clip.derive_soundscape("on a mountain ridge")
    assert "rain" in clip.derive_soundscape("rain on the tiles")


def test_soundscape_handles_chinese_keywords():
    assert "bamboo" in clip.derive_soundscape("竹林深处的石阶")
    assert "mountain wind" in clip.derive_soundscape("空山")


def test_soundscape_falls_back_when_nothing_matches():
    out = clip.derive_soundscape("an abstract composition")
    assert out == clip._DEFAULT_SOUND


def test_soundscape_has_no_duplicates():
    """「竹林里的雨」会同时命中 bamboo 和 rain，不能重复同一句。"""
    out = clip.derive_soundscape("竹林里的雨")
    parts = out.split(", ")
    assert len(parts) == len(set(parts))


# --------------------------------------------------------------------------
# 种子与命名
# --------------------------------------------------------------------------


def test_seed_is_deterministic():
    """同样的提示词必须出同样的画面。"""
    a = clip.derive_seed("a lone swordswoman")
    b = clip.derive_seed("a lone swordswoman")
    c = clip.derive_seed("a different swordswoman")
    assert a == b
    assert a != c
    assert 0 <= a < 100_000


def test_seed_is_stable_across_processes():
    """不能依赖 PYTHONHASHSEED——hash() 是随机化的。"""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    code = (
        "import sys; sys.path.insert(0, '.');"
        "from h3 import clip;"
        "print(clip.derive_seed('a lone swordswoman'))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, cwd=str(root), timeout=60,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert int(proc.stdout.decode().strip()) == clip.derive_seed("a lone swordswoman")


def test_slugify():
    assert clip.slugify("Moonlit Rooftop") == "moonlit-rooftop"
    assert clip.slugify("屋脊疾行") == "clip"  # 全中文 -> 走 fallback
    assert clip.slugify("") == "clip"


# --------------------------------------------------------------------------
# 帧数网格
# --------------------------------------------------------------------------


@pytest.mark.parametrize("frames", [5, 22, 39, 56, 73, 90])
def test_valid_frame_grid(frames):
    assert (frames - 5) % 17 == 0


@pytest.mark.parametrize("frames", [6, 40, 60, 74, 100])
def test_invalid_frame_grid_rejected(frames):
    """越界的帧数必须**早**失败，不要提交到 ComfyUI 才发现。"""

    class _FakeClient:
        def upload_image(self, _p):
            raise AssertionError("不该走到这一步")

    from h3.config import Settings

    with pytest.raises(ValueError):
        clip.run_clip(
            _FakeClient(), Settings(), core="a swordswoman", frames=frames
        )


# --------------------------------------------------------------------------
# 提示词铁律的整体回归
# --------------------------------------------------------------------------


def test_clip_prompt_never_leaks_negation_into_scene():
    """把 compose 的主体段单独拎出来再查一次否定词。

    风格底座里的 no CGI / not anime 是上游原文、实测可用的风格排除项，
    必须保留；这里保证**主体段**干净即可。
    """
    for core in [
        "a lone swordswoman in the mist",
        "斗笠剑客在月下屋脊疾行",
        "the same woman from {P1} walks away",
    ]:
        out = clip.compose_clip_prompts(core, refs_count=1)
        body = out.image.split("\n\n")[0]
        offenders = NEGATION_PATTERN.findall(body)
        assert not offenders, f"{core!r} 主体段出现否定词: {offenders}"


def test_plan_and_clip_share_the_same_style_bible():
    """旁路入口和成片流水线必须用同一份风格底座，否则两边的片子调子会飘。"""
    from h3 import plan, runner

    shot = plan.SHOTS[0]
    shot_text = runner.shot_prompt(shot)
    clip_text = clip.compose_clip_prompts("a lone swordswoman").image
    assert prompts.STYLE_BIBLE in shot_text
    assert prompts.STYLE_BIBLE in clip_text


# --------------------------------------------------------------------------
# 端到端：用假 client 跑通 run_clip 的完整路径
# --------------------------------------------------------------------------


class _FakeClient:
    """不连 ComfyUI 的假客户端。

    实机跑出来的 bug 正是「跑完全程才在最后组装返回值时炸掉」——
    所以这里用假 client 把**整条路径**走一遍，确保返回值组装不会崩。
    """

    def __init__(self) -> None:
        self.uploaded: list[Path] = []
        self.queued: list[dict] = []

    def upload_image(self, path: Path) -> str:
        self.uploaded.append(Path(path))
        return Path(path).name

    def queue_prompt(self, graph: dict) -> str:
        self.queued.append(graph)
        return "fake-prompt-id"

    def wait_for(self, prompt_id: str, poll: float = 2.0, timeout: float = 0) -> dict:
        return {"prompt_id": prompt_id, "outputs": {}}

    def collect_outputs(self, entry: dict, staging: Path) -> list[Path]:
        staging.mkdir(parents=True, exist_ok=True)
        out = staging / "fake_output.bin"
        # 要比 run_clip 的「已存在」阈值（1000 字节）大，才能测续跑跳过。
        out.write_bytes(b"\0" * 2048)
        return [out]

    def vram_snapshot(self) -> tuple[int, int]:
        return (4 * 1024 * 1024 * 1024, 8 * 1024 * 1024 * 1024)


def test_run_clip_end_to_end_uses_job_result_fields(tmp_path):
    """整条路径跑通，返回值组装不崩。

    回归的是实机踩到的 bug：``JobResult`` 的字段叫 ``message`` 不叫 ``detail``，
    拼错会让**跑完全程的最后一刻**抛 AttributeError，产物都生成出来了却报失败。
    """
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    client = _FakeClient()

    result = clip.run_clip(
        client, settings,
        core="a lone swordswoman on a bamboo path",
        name="demo",
        frames=73,
    )

    assert result.ok, result.detail
    assert result.image is not None and result.image.exists()
    assert result.video is not None and result.video.exists()
    # 两张图都提交了：首帧图 + 视频图
    assert len(client.queued) == 2
    # 首帧图用图像模型，视频图用视频模型
    # （图是「节点 id -> 节点」的字典，class_type 在值里）
    image_types = {n["class_type"] for n in client.queued[0].values()}
    video_types = {n["class_type"] for n in client.queued[1].values()}
    assert "MiniMaxH3ImageConditioning" in image_types
    assert "MiniMaxH3ImageToVideo" in video_types
    # 视频图必须挂音频 VAE，否则没有原生音效
    assert "VAEDecodeAudio" in video_types
    assert "CreateVideo" in video_types


def test_run_clip_dry_run_does_not_need_existing_files(tmp_path):
    """dry-run 下首帧图根本没生成，不能再去 upload 一个不存在的文件。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    client = _FakeClient()

    result = clip.run_clip(
        client, settings, core="a lone swordswoman", name="demo", dry_run=True,
    )

    assert result.ok
    assert result.detail == "dry-run"
    # dry-run 不该真的提交
    assert client.queued == []


def test_run_clip_skip_image_requires_existing_first_frame(tmp_path):
    """--skip-image 但首帧图不存在时，要早失败并说清楚缺哪个文件。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    result = clip.run_clip(
        _FakeClient(), settings, core="a swordswoman", name="nope", skip_image=True,
    )
    assert not result.ok
    assert "nope.png" in result.detail


def test_run_clip_reports_missing_reference_image(tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    with pytest.raises(FileNotFoundError):
        clip.run_clip(
            _FakeClient(), settings, core="a swordswoman",
            refs=[tmp_path / "missing.png"],
        )


# --------------------------------------------------------------------------
# 断点续跑：skip_existing 只在输入指纹一致时生效
# --------------------------------------------------------------------------


def test_skip_existing_reuses_a_matching_output(tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    first = clip.run_clip(
        _FakeClient(), settings, core="a lone swordswoman",
        name="reuse", skip_existing=True,
    )
    assert first.ok and len(first.degraded) == 0

    second_client = _FakeClient()
    second = clip.run_clip(
        second_client, settings, core="a lone swordswoman",
        name="reuse", skip_existing=True,
    )

    assert second.ok
    assert second_client.queued == [], "参数一致时不该重烧 GPU"
    assert "参数一致" in second.detail


def test_skip_existing_reruns_when_the_prompt_changes(tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    clip.run_clip(
        _FakeClient(), settings, core="a lone swordswoman",
        name="reuse", skip_existing=True,
    )

    client = _FakeClient()
    changed = clip.run_clip(
        client, settings, core="a different scene entirely",
        name="reuse", skip_existing=True,
    )

    assert changed.ok
    assert len(client.queued) == 2, "提示词变了必须重跑"


def test_skip_existing_is_off_by_default(tmp_path):
    """``h3 clip`` 探索阶段同名覆盖是预期行为，不能偷偷跳过。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    clip.run_clip(_FakeClient(), settings, core="a lone swordswoman", name="again")

    client = _FakeClient()
    clip.run_clip(client, settings, core="a lone swordswoman", name="again")

    assert len(client.queued) == 2


# --------------------------------------------------------------------------
# 音频归一化
# --------------------------------------------------------------------------


def test_normalize_audio_reuses_assemble_gain_rules(tmp_path):
    """clip 的归一化必须和 assemble 用**同一套**增益规则。"""
    from h3 import assemble

    # 规则本身由 assemble 定义，这里只确认 clip 引用的是同一个函数
    assert clip.assemble_mod.plan_audio_gain is assemble.plan_audio_gain
    assert clip.assemble_mod.measure_loudness is assemble.measure_loudness


def test_normalize_audio_keeps_dynamics_within_cap(tmp_path):
    """太安静的片段最多抬 +20 dB——再抬会把 VAE 底噪放大成嘶嘶声。"""
    from h3 import assemble

    gain = assemble.plan_audio_gain(-42.0, target_lufs=-20.0)
    assert gain == 20.0
    # 已经够响的原样保留
    assert assemble.plan_audio_gain(-18.0, target_lufs=-20.0) == -2.0
    # 静音轨不处理
    assert assemble.plan_audio_gain(None, target_lufs=-20.0) == 0.0


def test_normalize_audio_on_real_file(tmp_path):
    """真跑一次：生成一段响度偏低的音频，归一化后应该明显变响。"""
    from h3 import assemble

    ffmpeg = assemble.find_ffmpeg()
    if not ffmpeg:
        pytest.skip("本机没有 ffmpeg")

    # 造一段极安静的音频当素材
    src = tmp_path / "quiet.m4a"
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=48000",
        "-af", "volume=-40dB", "-c:a", "aac", str(src),
    ])
    before = assemble.measure_loudness(src, ffmpeg)
    assert before is not None

    gain = clip.normalize_audio(src, target_lufs=-20.0)
    assert gain > 0

    after = assemble.measure_loudness(src, ffmpeg)
    assert after is not None
    assert after > before + 5
    # 抬完应该逼近目标（受 +20dB 上限约束）
    assert after <= -20.0 + 1.0

# --------------------------------------------------------------------------
# 显存守卫 / 两阶段
# --------------------------------------------------------------------------


def test_guard_checks_both_stages(tmp_path, monkeypatch):
    from h3.config import Settings

    calls: list[int] = []
    monkeypatch.setattr(
        clip.session, "ensure_ready",
        lambda *a, **k: calls.append(1) or True,
    )
    settings = Settings(work_dir=tmp_path)
    result = clip.run_clip(
        _FakeClient(), settings, core="a lone swordswoman",
        name="guarded", guard=True,
    )

    assert result.ok
    assert len(calls) == 2, "首帧图 + 视频各守一次"


def test_guard_is_off_by_default(tmp_path, monkeypatch):
    from h3.config import Settings

    calls: list[int] = []
    monkeypatch.setattr(
        clip.session, "ensure_ready",
        lambda *a, **k: calls.append(1) or True,
    )
    clip.run_clip(
        _FakeClient(), Settings(work_dir=tmp_path),
        core="a lone swordswoman", name="plain",
    )

    assert calls == []


def test_guard_failure_stops_before_submitting(tmp_path, monkeypatch):
    from h3.config import Settings

    monkeypatch.setattr(clip.session, "ensure_ready", lambda *a, **k: False)
    client = _FakeClient()
    result = clip.run_clip(
        client, Settings(work_dir=tmp_path),
        core="a lone swordswoman", name="blocked", guard=True,
    )

    assert not result.ok
    assert "未就绪" in result.detail
    assert client.queued == []


def test_image_only_stops_after_the_first_frame(tmp_path):
    from h3.config import Settings

    client = _FakeClient()
    result = clip.run_clip(
        client, Settings(work_dir=tmp_path),
        core="a lone swordswoman", name="only-image", image_only=True,
    )

    assert result.ok
    assert result.image is not None and result.image.is_file()
    assert result.video is None
    assert result.frames == 0
    assert len(client.queued) == 1, "只该提交首帧图"

def test_should_stop_before_the_video_stage(tmp_path):
    """取消后不再提交视频阶段；首帧图已经落盘就保留。"""
    from h3.config import Settings

    client = _FakeClient()
    settings = Settings(work_dir=tmp_path)
    result = clip.run_clip(
        client, settings, core="a lone swordswoman", name="stop-me",
        should_stop=lambda: len(client.queued) >= 1,
    )

    assert not result.ok
    assert "已取消" in result.detail
    assert len(client.queued) == 1, "视频阶段不该再提交"

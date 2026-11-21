"""本机历史耗时：把「跑过多少次、每次多久」攒下来，用来在开跑前报一个数。

为什么要有它
------------

``h3 project run`` 在 8GB 卡上要跑 40 分钟到 1 小时。按下去之后，用户唯一能做的
就是等——而「要等多久」这个信息其实**跑过一次之后就存在了**，只是没人记下来。

这个模块做三件事：

1. :func:`record` —— 每个任务跑完追加一行 JSON 到 ``work/history.jsonl``。
   失败也记（``ok=false``），但只用来统计失败率，不参与耗时中位数。
2. :func:`load` —— 读回来，坏行直接跳过（历史文件不该因为一行手改就炸掉整条流水线）。
3. :func:`estimate` —— 给定```(kind, 帧数, 分辨率, 参考图数)``` 预估一个任务的秒数。
   优先用**本机实测**，测不到就按比例外推，再不行退回**参考基线**。

参考基线从哪来
--------------

``docs/05_本机适配报告.md`` 里 RTX 4060 8GB / 16GB 内存的实测数据：

* 视频：39 帧 129.0s、56 帧 152.8–162.8s、73 帧 180.9–191.2s。
  线性拟合出来是 ``67 + 1.6 × 帧数``，三个点都对得上。
* 图片：双参考图镜头**冷启动**实测 1147.6s / 1183.2s，热了只要 327.5s；
  单参考图 58–76s；无参考图 41.3s。参考图数是主导项，分辨率是次要项。

基线只是「没有本机数据时的兜底」，误差可以到数倍——所以渲染时会明确标注
「基线」，并且提示双参考图镜头的冷启动风险。**不要**把它当成 SLA。
"""

from __future__ import annotations

import json
import re
import statistics
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .config import Settings

#: 历史文件名（落在 ``settings.work_dir`` 下，随 ``work/`` 一起被 gitignore）。
HISTORY_FILENAME = "history.jsonl"

#: 两种任务类型。刻意只有两种：视频耗时只跟帧数有关，图片跟分辨率/参考图数有关。
KIND_IMAGE = "image"
KIND_VIDEO = "video"

#: 生产阶段。**同一张 1216x512 的图，可能是「项目首帧」也可能是「分镜图」，
#: 耗时能差一个数量级**——早先只按 kind 取样，结果把项目模式首帧图的冷启动
#: 样本按面积外推去估 3136x1344 的分镜图，10 镜报出 12 小时 32 分（实测 52 分钟）。
#:
#: 所以样本必须按阶段隔离：没有同类样本就老实退回 docs/05 基线，
#: 不许拿别的阶段的样本外推。
STAGE_ASSETS = "assets"
STAGE_SHOTS = "shots"
STAGE_FIRST_FRAME = "first_frame"
STAGE_VIDEO = "video"
UNKNOWN_STAGE = ""


# --------------------------------------------------------------------------
# 参考基线（docs/05 实测，RTX 4060 8GB）
# --------------------------------------------------------------------------

#: 视频：固定开销 + 每帧成本（秒）。拟合自 39/56/73 帧三个实测点。
VIDEO_BASE_SECONDS = 67.0
VIDEO_SECONDS_PER_FRAME = 1.6

#: 图片：按参考图数给的基线秒数（秒）。
#:
#: 双参考图那一档取三个实测镜头的**均值**（886s）：S02 冷启动 1147.6s、
#: S08 冷启动 1183.2s、S06A 已经是热的 327.5s。取均值是因为一次会话里
#: 通常只有头一两镜吃冷启动，按冷启动值估会让整批预算虚高 30% 以上；
#: 单个镜头的冷启动风险由渲染时的 note 单独提示。
IMAGE_BASELINE_SECONDS: dict[int, float] = {0: 41.0, 1: 74.0, 2: 886.0}

#: 超过两张参考图时的每张增量（秒）。没有实测，按双图档 / 2 粗估。
IMAGE_SECONDS_PER_EXTRA_REF = IMAGE_BASELINE_SECONDS[2] / 2

#: 帧数网格步长（``17k+5``）：判断「相邻档位」用。
FRAME_GRID_STEP = 17


def image_baseline_seconds(refs: int) -> float:
    """参考图数 → 基线秒数。"""
    if refs in IMAGE_BASELINE_SECONDS:
        return IMAGE_BASELINE_SECONDS[refs]
    return IMAGE_BASELINE_SECONDS[2] + IMAGE_SECONDS_PER_EXTRA_REF * (refs - 2)


# --------------------------------------------------------------------------
# 记录与读取
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """一条历史记录。"""

    ts: str
    kind: str
    job: str
    seconds: float
    ok: bool = True
    frames: int = 0
    width: int = 0
    height: int = 0
    refs: int = 0
    vram_mib: int = 0
    #: 生产阶段（``assets`` / ``shots`` / ``first_frame`` / ``video``）。
    #: 旧记录没有这个字段，用 :func:`effective_stage` 按任务名补推。
    stage: str = UNKNOWN_STAGE
    #: 实际生效的风格 id（``""`` = 旧记录/默认武侠）。
    style: str = ""

    @property
    def pixels(self) -> int:
        return self.width * self.height


def effective_stage(entry: Entry) -> str:
    """这条记录属于哪个阶段。新记录直接读字段，老记录按任务名推断。

    推断规则刻意保守：认不出来就返回 ``UNKNOWN_STAGE``，预估时不会被
    当成任何阶段的样本——宁可退回基线，也不拿错样本外推。
    """
    if entry.stage:
        return entry.stage
    if entry.kind == KIND_VIDEO:
        return STAGE_VIDEO
    job = entry.job
    if job.startswith("clip/"):
        return STAGE_FIRST_FRAME
    if re.match(r"^S\d", job):
        return STAGE_SHOTS
    if re.match(r"^A\d", job):
        return STAGE_ASSETS
    return UNKNOWN_STAGE


def history_path(settings: Settings) -> Path:
    """历史文件路径。"""
    return Path(settings.work_dir) / HISTORY_FILENAME


def record(
    settings: Settings,
    kind: str,
    job: str,
    seconds: float,
    *,
    ok: bool = True,
    frames: int = 0,
    width: int = 0,
    height: int = 0,
    refs: int = 0,
    vram_mib: int = 0,
    stage: str = UNKNOWN_STAGE,
    style: str = "",
    path: Path | None = None,
) -> bool:
    """追加一条记录，返回是否写成功。

    :param stage: 生产阶段。新记录必须传，否则预估只能按任务名猜；
        ``UNKNOWN_STAGE``（默认）是给测试和兼容旧调用留的。

    **绝不因为记不下来而让流水线失败**：磁盘满、目录只读、文件被占用……
    这些都不该让已经跑出来的片子作废。所以这里吞掉 ``OSError``。
    """
    target = Path(path) if path is not None else history_path(settings)
    payload = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": kind,
        "job": job,
        "seconds": round(float(seconds), 3),
        "ok": bool(ok),
        "frames": int(frames),
        "width": int(width),
        "height": int(height),
        "refs": int(refs),
        "vram_mib": int(vram_mib),
    }
    if stage:
        payload["stage"] = stage
    if style:
        payload["style"] = style
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def load(settings: Settings, path: Path | None = None) -> list[Entry]:
    """读回历史。坏行静默跳过——历史文件不该有能力炸掉流水线。"""
    target = Path(path) if path is not None else history_path(settings)
    if not target.is_file():
        return []
    out: list[Entry] = []
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            raw = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(raw, dict):
            continue
        try:
            out.append(
                Entry(
                    ts=str(raw.get("ts", "")),
                    kind=str(raw["kind"]),
                    job=str(raw.get("job", "")),
                    seconds=float(raw["seconds"]),
                    ok=bool(raw.get("ok", True)),
                    frames=int(raw.get("frames") or 0),
                    width=int(raw.get("width") or 0),
                    height=int(raw.get("height") or 0),
                    refs=int(raw.get("refs") or 0),
                    vram_mib=int(raw.get("vram_mib") or 0),
                    stage=str(raw.get("stage") or UNKNOWN_STAGE),
                    style=str(raw.get("style") or ""),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def usable(entries: Iterable[Entry], kind: str, stage: str | None = None) -> list[Entry]:
    """筛出可用于估计的样本：同类、成功、耗时为正。

    :param stage: 只要这个生产阶段的样本。``None`` = 不按阶段过滤
        （给直接调用 :func:`estimate` 的底层测试留的口子；预测入口必须传）。
    """
    out = [e for e in entries if e.kind == kind and e.ok and e.seconds > 0]
    if stage is None:
        return out
    return [e for e in out if effective_stage(e) == stage]


# --------------------------------------------------------------------------
# 估计
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """一个任务的耗时估计。"""

    seconds: float
    samples: int = 0
    source: str = "baseline"
    """``measured`` = 本机同参实测；``scaled`` = 本机历史外推；``baseline`` = 参考基线。"""

    @property
    def label(self) -> str:
        return {
            "measured": "本机历史",
            "scaled": "历史外推",
            "baseline": "参考基线",
        }.get(self.source, self.source)


def _median(values: Sequence[float]) -> float:
    return float(statistics.median(list(values))) if values else 0.0


def _area_ratio(width: int, height: int, base: Entry) -> float:
    """目标分辨率相对于样本分辨率的面积比。取不到就按 1 算。

    夹在 ``[0.5, 4]``：扩散耗时对像素数是**次线性**的，纯按面积线性外推
    在跨分辨率时会高估；而跨阶段的大倍率已经被 :func:`usable` 的 stage
    过滤挡在门外，这里只防同阶段内的离群值。
    """
    target = width * height
    if target <= 0 or base.pixels <= 0:
        return 1.0
    return _clamp(target / base.pixels, 0.5, 4.0)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def estimate_video(entries: Iterable[Entry], frames: int, *,
                   stage: str | None = STAGE_VIDEO) -> Estimate:
    """视频耗时只跟帧数有关（输出分辨率固定 1216×512）。

    :param stage: 样本阶段。默认 ``video``——``clip`` / ``story`` / ``project``
        和成片的视频走的是同一个模型同一套参数，可以共用样本。
    """
    pool = usable(entries, KIND_VIDEO, stage)
    frames = max(1, int(frames))

    exact = [e.seconds for e in pool if e.frames == frames]
    if exact:
        return Estimate(_median(exact), len(exact), "measured")

    if pool:
        near = [e for e in pool if abs(e.frames - frames) <= FRAME_GRID_STEP]
        bucket = near or pool
        base_seconds = _median([e.seconds for e in bucket])
        base_frames = _median([float(e.frames) for e in bucket if e.frames > 0])
        if base_frames > 0:
            scaled = base_seconds * (frames / base_frames)
            return Estimate(scaled, len(bucket), "scaled")
        return Estimate(base_seconds, len(bucket), "scaled")

    return Estimate(VIDEO_BASE_SECONDS + VIDEO_SECONDS_PER_FRAME * frames, 0, "baseline")


def estimate_image(
    entries: Iterable[Entry],
    *,
    width: int,
    height: int,
    refs: int,
    stage: str | None = None,
) -> Estimate:
    """图片耗时由「参考图数」主导，分辨率是次要项。

    :param stage: 样本阶段（``assets`` / ``shots`` / ``first_frame``）。
        ``None`` = 不按阶段过滤，只给底层测试用；预测入口必须传具体阶段，
        否则项目首帧图的冷启动样本会污染分镜图预估。
    """
    pool = usable(entries, KIND_IMAGE, stage)
    refs = max(0, int(refs))

    exact = [
        e.seconds for e in pool
        if e.refs == refs and e.width == width and e.height == height
    ]
    if exact:
        return Estimate(_median(exact), len(exact), "measured")

    # 同参考图数、不同分辨率 → 按面积外推
    same_refs = [e for e in pool if e.refs == refs]
    if same_refs:
        areas = [e for e in same_refs if e.pixels > 0]
        if areas:
            ratios = [_area_ratio(width, height, e) for e in areas]
            base = _median([e.seconds for e in areas])
            return Estimate(base * _median_float(ratios), len(areas), "scaled")
        return Estimate(_median([e.seconds for e in same_refs]), len(same_refs), "scaled")

    # 有历史但参考图数不同 → 按基线比例折算参考图数，再按面积外推
    if pool:
        bucket = [e for e in pool if e.pixels > 0] or pool
        base = _median([e.seconds for e in bucket])
        base_refs = _median_float([float(e.refs) for e in bucket])
        ratio = image_baseline_seconds(refs) / image_baseline_seconds(int(round(base_refs)))
        area = _median_float([_area_ratio(width, height, e) for e in bucket])
        return Estimate(base * _clamp(ratio, 0.2, 8.0) * area, len(bucket), "scaled")

    return Estimate(image_baseline_seconds(refs), 0, "baseline")


def _median_float(values: Iterable[float]) -> float:
    items = [v for v in values if v > 0]
    return float(statistics.median(items)) if items else 1.0


def estimate(
    entries: Iterable[Entry],
    kind: str,
    *,
    frames: int = 0,
    width: int = 0,
    height: int = 0,
    refs: int = 0,
    stage: str | None = None,
) -> Estimate:
    """按任务类型分派。"""
    items = list(entries)
    if kind == KIND_VIDEO:
        return estimate_video(items, frames, stage=stage)
    return estimate_image(items, width=width, height=height, refs=refs, stage=stage)


# --------------------------------------------------------------------------
# 预测报告
# --------------------------------------------------------------------------


def humanize(seconds: float) -> str:
    """秒 → 人话。"""
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return f"{seconds:.0f} 秒"
    if seconds < 3600:
        return f"{seconds / 60:.1f} 分钟"
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours} 小时 {rest // 60} 分"


def _display_width(text: str) -> int:
    """中文按两列算的显示宽度，用来对齐表格。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


@dataclass(frozen=True)
class Row:
    """预测表里的一行（一个任务）。"""

    stage: str
    label: str
    seconds: float
    source: str
    note: str = ""


@dataclass
class Forecast:
    """一组任务的耗时预测。"""

    rows: list[Row] = field(default_factory=list)

    def add(self, stage: str, label: str, estimate: Estimate, *, note: str = "") -> None:
        self.rows.append(Row(stage, label, estimate.seconds, estimate.source, note))

    @property
    def total_seconds(self) -> float:
        return sum(r.seconds for r in self.rows)

    @property
    def slowest(self) -> Row | None:
        return max(self.rows, key=lambda r: r.seconds) if self.rows else None

    def stages(self) -> list[tuple[str, list[Row]]]:
        """按出现顺序分组。"""
        order: list[str] = []
        groups: dict[str, list[Row]] = {}
        for row in self.rows:
            if row.stage not in groups:
                groups[row.stage] = []
                order.append(row.stage)
            groups[row.stage].append(row)
        return [(stage, groups[stage]) for stage in order]

    def sources(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.rows:
            counts[row.source] = counts.get(row.source, 0) + 1
        return counts

    def eta(self) -> str:
        """一句话预估，给开跑前那一行用。"""
        if not self.rows:
            return ""
        counts = self.sources()
        pieces = []
        for source, label in (("measured", "本机历史"), ("scaled", "历史外推"),
                              ("baseline", "基线")):
            if counts.get(source):
                pieces.append(f"{label} {counts[source]} 项")
        return f"预计 ~{humanize(self.total_seconds)}（{'，'.join(pieces)}）"

    def render(self, *, title: str = "预计耗时", detail: bool = False) -> str:
        """渲染成表格。"""
        if not self.rows:
            return f"=== {title} ===\n（没有任务）"

        lines = [f"=== {title} ==="]
        header = (
            _pad("阶段", 10) + _pad("任务", 6) + _pad("预计", 12) + "依据"
        )
        lines.append(header)
        lines.append("-" * 56)
        for stage, rows in self.stages():
            seconds = sum(r.seconds for r in rows)
            source = _dominant_source(rows)
            lines.append(
                _pad(stage, 10)
                + _pad(str(len(rows)), 6)
                + _pad(humanize(seconds), 12)
                + _source_label(source)
            )
            if detail:
                for row in rows:
                    lines.append(
                        "  "
                        + _pad(row.label, 8)
                        + _pad(humanize(row.seconds), 12)
                        + _source_label(row.source)
                        + (f"  {row.note}" if row.note else "")
                    )
        lines.append("-" * 56)
        lines.append(_pad("合计", 10) + _pad(str(len(self.rows)), 6)
                     + humanize(self.total_seconds))
        slowest = self.slowest
        if slowest is not None and len(self.rows) > 1:
            lines.append(
                f"最慢：{slowest.label} ≈ {humanize(slowest.seconds)}"
                + (f"（{slowest.note}）" if slowest.note else "")
            )
        if any(r.source == "baseline" for r in self.rows):
            lines.append(
                "注：带「基线」的行是按 docs/05 的参考机实测粗估的，"
                "误差可达数倍；本机跑过一次之后会自动改用实测值。"
            )
        return "\n".join(lines)


def _dominant_source(rows: Sequence[Row]) -> str:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.source] = counts.get(row.source, 0) + 1
    return max(counts, key=lambda key: counts[key])


def _source_label(source: str) -> str:
    return {
        "measured": "本机历史",
        "scaled": "历史外推",
        "baseline": "基线",
    }.get(source, source)


# --------------------------------------------------------------------------
# 三条流水线的预测入口
# --------------------------------------------------------------------------


def forecast_film(settings: Settings, entries: list[Entry] | None = None) -> Forecast:
    """``h3 gen`` 三阶段（资产底图 / 分镜图 / 分镜视频）的预测。"""
    from . import plan as plan_mod

    items = load(settings) if entries is None else entries
    forecast = Forecast()

    for asset in plan_mod.ASSETS:
        forecast.add(
            "资产底图", asset.id,
            estimate_image(items, width=asset.width, height=asset.height,
                           refs=len(asset.refs), stage=STAGE_ASSETS),
        )
    for shot in plan_mod.SHOTS:
        forecast.add(
            "分镜图", shot.id,
            estimate_image(items, width=shot.width, height=shot.height,
                           refs=len(shot.refs), stage=STAGE_SHOTS),
            note=_cold_start_note(len(shot.refs)),
        )
    for shot in plan_mod.SHOTS:
        forecast.add(
            "分镜视频", shot.id,
            estimate_video(items, shot.frames),
            note=f"{shot.frames} 帧",
        )
    return forecast


def forecast_project(settings: Settings, project, entries: list[Entry] | None = None) -> Forecast:
    """``h3 project run`` 的逐镜预测（首帧图 + 视频）。"""
    items = load(settings) if entries is None else entries
    forecast = Forecast()

    for shot in project.shots:
        refs = len(shot.asset_refs) + (1 if shot.relays else 0)
        forecast.add(
            "首帧图", shot.id,
            estimate_image(items, width=shot.width, height=shot.height, refs=refs,
                           stage=STAGE_FIRST_FRAME),
            note=_cold_start_note(refs),
        )
        forecast.add(
            "视频", shot.id,
            estimate_video(items, shot.frames),
            note=f"{shot.frames} 帧 / {shot.duration:.2f}s",
        )
    return forecast


def forecast_clip(
    settings: Settings,
    *,
    frames: int,
    refs: int = 0,
    width: int = 0,
    height: int = 0,
    skip_image: bool = False,
    entries: list[Entry] | None = None,
) -> Forecast:
    """``h3 clip`` 的预测：首帧图 + 视频。"""
    from . import clip as clip_mod

    items = load(settings) if entries is None else entries
    forecast = Forecast()
    if not skip_image:
        forecast.add(
            "首帧图", "clip",
            estimate_image(items,
                           width=width or clip_mod.CLIP_IMAGE_RES[0],
                           height=height or clip_mod.CLIP_IMAGE_RES[1],
                           refs=refs, stage=STAGE_FIRST_FRAME),
            note=_cold_start_note(refs),
        )
    forecast.add("视频", "clip", estimate_video(items, frames), note=f"{frames} 帧")
    return forecast


def forecast_story(
    settings: Settings,
    *,
    scenes: int,
    frames: int,
    refs: int = 0,
    width: int = 0,
    height: int = 0,
    skip_image: bool = False,
    entries: list[Entry] | None = None,
) -> Forecast:
    """``h3 story`` 的预测：N 个场景 × (首帧图 + 视频)。"""
    from . import clip as clip_mod

    items = load(settings) if entries is None else entries
    forecast = Forecast()
    for index in range(1, max(0, scenes) + 1):
        label = f"{index:02d}"
        if not skip_image:
            forecast.add(
                "首帧图", label,
                estimate_image(items,
                               width=width or clip_mod.CLIP_IMAGE_RES[0],
                               height=height or clip_mod.CLIP_IMAGE_RES[1],
                               refs=refs, stage=STAGE_FIRST_FRAME),
                note=_cold_start_note(refs),
            )
        forecast.add("视频", label, estimate_video(items, frames), note=f"{frames} 帧")
    return forecast


def _cold_start_note(refs: int) -> str:
    """双参考图镜头的冷启动风险提示。"""
    if refs >= 2:
        return "双参考图，冷启动可达 19 分钟"
    return ""

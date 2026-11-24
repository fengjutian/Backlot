"""项目（Project）：一条可复现的短片。

**和 :mod:`h3.plan` 的区别**
-------------------------
:mod:`h3.plan` 是一条**线性**流水线：5 张资产底图 → 10 张分镜图 → 10 段视频 →
装配。每个分镜**独立**生成，靠参考图（资产）保持人物一致。

项目是**接力**流水线：镜 N 的**视频末帧**抽成 PNG，作为镜 N+1 的唯一参考图。
于是人物长相、服装、场景布局、灯光色温在镜与镜之间天然连贯，
而不是每镜重掷一次。

两条路线都留着：
``h3 gen assets / gen shots / gen video / assemble`` 走 plan 那条，
``h3 project run`` 走接力这条。

**项目文件**
------------
一个项目是 ``h3/projects/<name>.py``，模块里暴露一个 :class:`Project`::

    from h3.project import Project, ProjectShot
    from h3.assets import Asset

    PROJECT = Project(
        name="demo",
        title="示例",
        assets=(
            Asset(id="A1", title="定妆照", width=2048, height=2048,
                  seed=1, prompt="..."),
        ),
        shots=(
            ProjectShot(id="S01", title="起", core="...", frames=39),
            ...
        ),
    )

用 Python 模块而不是 JSON，是为了能在项目文件里写清楚每一镜的设计意图
（为什么用这个机位、为什么这一镜要拉长）—— 那些注释比参数本身更值钱。

**资产跟着项目走**
----------------

项目可以自带资产底图（定妆照）：:attr:`Project.assets` 里定义，
用 ``h3 project assets <name>`` 生成，产物落在 ``work/assets/<id>.png``。
这样换题材时不必去改《空山剑影》的制片计划（:mod:`h3.plan`）。

**帧数**
--------
必须落在 ``17k+5`` 网格上（5 / 22 / 39 / 56 / 73 / 90...），24fps。
39 帧 = 1.63 秒，是快切节奏的常用单位。
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts as prompts_mod
from .assets import Asset
from .media import MediaSpec

#: 项目文件所在目录
PROJECTS_DIR = Path(__file__).resolve().parent / "projects"

#: 风格底座文件所在目录（项目里的 ``style="noir-1940s"`` 指向
#: ``styles/noir-1940s/style.toml``；旧 ``styles/<name>.txt`` 也认）
STYLES_DIR = prompts_mod.STYLES_DIR

#: 默认帧率
FPS = 24

#: 帧数网格：17k+5
FRAME_GRID_STEP = 17
FRAME_GRID_BASE = 5


def valid_frames(frames: int) -> bool:
    """帧数是否落在 ``17k+5`` 网格上。"""
    return frames >= FRAME_GRID_BASE and (frames - FRAME_GRID_BASE) % FRAME_GRID_STEP == 0


@dataclass(frozen=True)
class Character:
    """项目的「角色圣经」：一个角色的外观锚点。

    为什么需要它：项目镜头只有 ``core`` 文案，写到「同一个女人」时模型
    只能靠参考图猜；参考图里谁占画面中心，下一镜就可能变成谁（实测
    S02 末帧男番子居中，S03 女侠直接被换成男性）。

    所以把外观**逐字**写进角色，镜头声明 ``characters=("ling-shuang",)``
    后由 :func:`shot_core` 注入；``anchor`` 是可选的全/半身资产 id，
    高风险镜头可以把它加进 ``refs`` 做第二锚点。
    """

    id: str
    #: 6–15 个具体 token，逐字复用（不要写“same woman”这种相对描述）。
    look: str
    #: 可选锚点资产 id（如 ``"A1"`` 半身 / ``"A2"`` 四视图）。
    anchor: str | None = None


@dataclass(frozen=True, kw_only=True)
class ProjectShot(MediaSpec):
    """项目里的一个镜头。

    ``id / title / width / height / seed / refs / style / note`` 继承自
    :class:`h3.media.MediaSpec`——和资产底图共用同一套「画面规格」定义。

    :param core: 场景描述（**不要写否定词**）。
    :param motion: 运动描述。追加在视频段，首帧图不追加。
    :param sound: 这一镜的环境声。空 = 按关键词自动派生。
    :param music: 这一镜的非叙事配乐（写进 ``non_diegetic_music``）。
    :param refs: 参考图。可以是资产 id（``"A1"``），也可以是 ``"prev"``
        表示接力上一镜的末帧。
    :param characters: 这一镜出现的角色 id（见 :class:`Project.characters`）。
        :func:`shot_core` 会把角色的 ``look`` 逐字拼进 core。
    :param relay_at: 这一镜**产出**的接力帧取结尾前多少秒（默认 -0.08）。
        上一镜末帧里主体不对时，可以取早一点的帧。
    :param expected_motion: ``"action"``（默认）或 ``"still"``。
        ``still`` 表示这一镜本来就应该静（英雄亮相、空镜、凝视），
        ``--qa-retry`` 不会把它当静帧重拍；QA 报告仍会量出实际运动量。
    :param ref_max_side: 这一镜参考图长边上限；``None`` = 用全局
        ``settings.ref_max_side``。挂第二张锚点图时用它单独压小，避免
        「两张 2048 参考图」把单镜拖到 15+ 分钟。
    :param style: 覆盖项目级风格底座的名字。``None`` = 用项目级的。
    :param video_prompt: 完全覆盖视频提示词。给了就原样使用，
        ``{P1}`` **不会**被替换成 ``<Picture 1>``，要自己写。
    """

    core: str
    frames: int = 39
    width: int = 2048
    height: int = 864
    seed: int | None = None
    motion: str = ""
    sound: str = ""
    music: str = ""
    video_prompt: str | None = None
    characters: tuple[str, ...] = ()
    relay_at: float = -0.08
    expected_motion: str = "action"
    ref_max_side: int | None = None
    #: 视频分辨率 ``(宽, 高)``，覆盖内置的 1216×512。``None`` = 沿用 1216×512。
    #: 首帧图和视频必须同一个画幅，否则 i2v 会把 16:9 的构图拉成 2.35:1。
    video_res: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if not valid_frames(self.frames):
            raise ValueError(
                f"镜 {self.id} 的帧数 {self.frames} 不在 17k+5 网格上"
                f"（5/22/39/56/73...）"
            )
        if not self.core.strip():
            raise ValueError(f"镜 {self.id} 的场景描述不能为空")
        if not (-3.0 <= self.relay_at <= 0.0):
            raise ValueError(
                f"镜 {self.id} 的 relay_at={self.relay_at} 必须在 [-3, 0] 内"
                "（负数 = 结尾前多少秒）"
            )
        if self.expected_motion not in {"still", "action"}:
            raise ValueError(
                f"镜 {self.id} 的 expected_motion="
                f"{self.expected_motion!r}，只能是 'still' / 'action'"
            )
        if self.video_res is not None:
            for _value, _name in zip(self.video_res, ("宽", "高"), strict=True):
                if int(_value) % 32:
                    raise ValueError(
                        f"镜 {self.id} 的 video_res 必须是 32 的倍数，"
                        f"得到 {self.video_res}"
                    )
        if self.ref_max_side is not None and self.ref_max_side < 0:
            raise ValueError(
                f"镜 {self.id} 的 ref_max_side={self.ref_max_side} 不能为负"
            )

    @property
    def duration(self) -> float:
        """这一镜的时长（秒）。"""
        return round(self.frames / FPS, 3)

    @property
    def relays(self) -> bool:
        """是否从上一镜末帧接力。"""
        return "prev" in self.refs

    @property
    def asset_refs(self) -> tuple[str, ...]:
        """引用资产的 id（``prev`` 除外）。"""
        return tuple(r for r in self.refs if r != "prev")


@dataclass(frozen=True)
class Project:
    """一条短片。

    :param style: 风格包名字（``styles/<name>/style.toml`` 或旧
        ``styles/<name>.txt``）。``None`` = 用默认武侠底座。
    :param assets: **这个项目自带的资产底图**（定妆照之类）。

        项目模式原本没有这一项——项目只能引用 ``work/assets/`` 里
        已经存在的图，没法自己生成。换题材时这就成了死结：
        赛博剑客线要 A6/A7 两张定妆照，但它们既不属于《空山剑影》的
        资产表，也不该挂到那张计划底下。

        现在资产跟着项目走：``h3 project assets <name>`` 直接把这里
        定义的资产生成为 ``work/assets/<id>.png``。
    :param asset_refs: 本项目用到的资产 id。运行时会去 ``work/assets/`` 找。
    :param target_lufs: 成片的目标响度。``0`` = 不处理。
    """

    name: str
    title: str
    shots: tuple[ProjectShot, ...] = field(default_factory=tuple)
    style: str | None = None
    assets: tuple[Asset, ...] = ()
    asset_refs: tuple[str, ...] = ()
    characters: tuple[Character, ...] = ()
    target_lufs: float = -20.0
    note: str = ""

    def __post_init__(self) -> None:
        if not self.shots:
            raise ValueError(f"项目 {self.name} 没有任何镜头")
        seen: set[str] = set()
        for shot in self.shots:
            if shot.id in seen:
                raise ValueError(f"项目 {self.name} 里镜 id 重复：{shot.id}")
            seen.add(shot.id)
        asset_ids: set[str] = set()
        for asset in self.assets:
            if asset.id in asset_ids:
                raise ValueError(f"项目 {self.name} 里资产 id 重复：{asset.id}")
            asset_ids.add(asset.id)
        character_ids: set[str] = set()
        for character in self.characters:
            if character.id in character_ids:
                raise ValueError(
                    f"项目 {self.name} 里角色 id 重复：{character.id}"
                )
            if not character.look.strip():
                raise ValueError(f"角色 {character.id} 的 look 不能为空")
            character_ids.add(character.id)
        for shot in self.shots:
            for character_id in shot.characters:
                if character_id not in character_ids:
                    raise ValueError(
                        f"镜 {shot.id} 引用了未定义的角色 {character_id!r}"
                    )

    @property
    def duration(self) -> float:
        """整片时长（秒）。"""
        return round(sum(s.duration for s in self.shots), 3)

    @property
    def total_frames(self) -> int:
        return sum(s.frames for s in self.shots)

    def shot(self, shot_id: str) -> ProjectShot | None:
        for s in self.shots:
            if s.id == shot_id:
                return s
        return None

    def asset(self, asset_id: str) -> Asset | None:
        """按 id 找项目自带的资产定义。找不到返回 ``None``。"""
        for a in self.assets:
            if a.id == asset_id:
                return a
        return None

    def character(self, character_id: str) -> Character | None:
        """按 id 找角色。找不到返回 ``None``。"""
        for c in self.characters:
            if c.id == character_id:
                return c
        return None

    def timeline(self) -> list[tuple[float, float, ProjectShot]]:
        """返回 ``(起点秒, 终点秒, 镜头)`` 列表。"""
        out = []
        t = 0.0
        for shot in self.shots:
            out.append((round(t, 3), round(t + shot.duration, 3), shot))
            t += shot.duration
        return out


# --------------------------------------------------------------------------
# 风格底座
# --------------------------------------------------------------------------


def resolve_style(name: str | None) -> str | None:
    """把风格底座名字解析成底座文本。

    见 :func:`h3.prompts.resolve_style`——``@default`` 是默认武侠底座，
    ``@none`` 是明确不要底座，名字指向 ``styles/<name>/style.toml``
    或旧 ``styles/<name>.txt``，
    路径则直接读那个文件。
    """
    return prompts_mod.resolve_style(name)


def style_label(name: str | None) -> str:
    """给 CLI 展示用的底座名字。"""
    return prompts_mod.style_label(name)


# --------------------------------------------------------------------------
# 加载
# --------------------------------------------------------------------------


def _normalize(name: str) -> str:
    """项目名归一：``dragon-inn`` 和 ``dragon_inn`` 视为同一个。"""
    return name.replace("-", "_").strip().lower()


def list_projects() -> list[str]:
    """列出所有项目名（不含下划线开头的）。"""
    if not PROJECTS_DIR.is_dir():
        return []
    return sorted(
        p.stem for p in PROJECTS_DIR.glob("*.py")
        if not p.stem.startswith("_")
    )


def _find_project_file(name: str) -> Path:
    """按名字找项目文件，允许 ``-`` / ``_`` 混写。"""
    if "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(f"非法的项目名：{name}")
    exact = PROJECTS_DIR / f"{name}.py"
    if exact.is_file():
        return exact
    target = _normalize(name)
    for candidate in PROJECTS_DIR.glob("*.py"):
        if candidate.stem.startswith("_"):
            continue
        if _normalize(candidate.stem) == target:
            return candidate
    raise FileNotFoundError(f"项目不存在：{name}（{PROJECTS_DIR}）")


def load_project(name: str) -> Project:
    """按名字加载一个项目。

    :raises FileNotFoundError: 找不到项目文件。
    :raises ValueError: 项目文件里没有 ``PROJECT``，或者它不是一个 Project。
    """
    path = _find_project_file(name)

    spec = importlib.util.spec_from_file_location(
        f"h3.projects.{path.stem}", path
    )
    if spec is None or spec.loader is None:
        raise ValueError(f"项目文件加载失败：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    project = getattr(module, "PROJECT", None)
    if project is None:
        raise ValueError(f"项目文件里没有 PROJECT：{path}")
    if not isinstance(project, Project):
        raise ValueError(
            f"{path} 里的 PROJECT 不是 h3.project.Project，"
            f"实际是 {type(project).__name__}"
        )
    if _normalize(project.name) != _normalize(path.stem):
        raise ValueError(
            f"项目名不一致：文件叫 {path.stem}.py，但 PROJECT.name 是 {project.name}"
        )
    return project


def shot_core(project: Project, shot: ProjectShot) -> str:
    """镜头的最终场景描述：core + 声明角色的 look（逐字去重）。

    角色 look 只追加一次；如果 core 里已经手工写了同一段 look，不会重复。
    """
    text = shot.core.strip()
    for character_id in shot.characters:
        character = project.character(character_id)
        if character is None:
            continue
        look = character.look.strip()
        if look and look not in text:
            text = f"{text}, {look}"
    return text

"""项目静态检查：不连 ComfyUI、不烧 GPU，先把提示词层面的坑挑出来。

为什么需要
----------
S03「女侠被换成男番子」不是模型随机性，是提示词只写了
``same woman from {P1}``——没有具体外观，参考图里谁占中心就变成谁。
这类问题在提交前就能看出来：

* 否定词（H3-Image 无负向通道，``no people`` 会正向激活）；
* 声明了角色却没把 ``look`` 写进 core（角色注入会补，但能查出空 look）；
* ``{P2}`` 用了却没挂第二张参考图（占位符会原样残留、被模型当文字画）；
* ``refs`` 指向不存在的资产 id；
* 第一镜却写 ``prev``；
* ``relay_at`` 越界或没有下一镜接力却设了偏移。

``h3 project lint <name>`` 输出 error / warn；有 error 时退出码 1。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from . import plan as plan_mod
from . import project as project_mod

#: 否定词。风格底座里的 ``no CGI`` 不在 shot 文本里，lint 只查镜头文本。
_NEG_EN = re.compile(r"\b(no|not|without|never|avoid|excluding)\b", re.I)
_NEG_CN = re.compile(r"(不要|没有|无人|无一人|不见|不含|不出现)")
_PLACEHOLDER = re.compile(r"\{P(\d+)\}")
#: 依赖「同一个女人/男人」的相对描述，但没声明角色——接力帧主体一换就翻车。
_WEAK_IDENTITY = re.compile(
    r"\bsame (woman|man|character|figure|swordswoman|swordsman|girl|boy)\b",
    re.I,
)


@dataclass(frozen=True)
class Issue:
    level: str  #: ``"error"`` / ``"warn"``
    shot: str
    message: str

    def render(self) -> str:
        mark = "ERROR" if self.level == "error" else "WARN "
        where = f"[{self.shot}] " if self.shot else ""
        return f"{mark} {where}{self.message}"


def _known_asset_ids(project: project_mod.Project) -> set[str]:
    ids = set(project.asset_refs)
    ids.update(asset.id for asset in project.assets)
    ids.update(asset.id for asset in plan_mod.ASSETS)
    ids.update(
        character.anchor for character in project.characters
        if character.anchor
    )
    return ids


def lint_project(project: project_mod.Project) -> list[Issue]:
    """返回项目的问题列表；空列表 = 通过。"""
    issues: list[Issue] = []
    known_assets = _known_asset_ids(project)
    shots = list(project.shots)
    for index, shot in enumerate(shots):
        # 1) 否定词
        for field_name, text in (("core", shot.core), ("motion", shot.motion)):
            if _NEG_EN.search(text) or _NEG_CN.search(text):
                issues.append(Issue(
                    "error", shot.id,
                    f"{field_name} 里有否定词；H3 无负向通道，只会正向激活",
                ))
                break

        # 2) 角色声明与 look
        for character_id in shot.characters:
            character = project.character(character_id)
            if character is None:
                issues.append(Issue(
                    "error", shot.id, f"引用了未定义的角色 {character_id!r}",
                ))
            elif not character.look.strip():
                issues.append(Issue(
                    "error", shot.id, f"角色 {character_id} 的 look 是空的",
                ))

        # 3) 弱身份描述：只写 same woman/man，却没声明 characters
        if not shot.characters and _WEAK_IDENTITY.search(shot.core):
            issues.append(Issue(
                "warn", shot.id,
                "core 用「same woman/man」这类相对身份描述，却没声明 characters；"
                "接力帧主体一换就可能换人，建议注入逐字 look",
            ))

        # 4) 占位符与参考图数量
        refs_count = len(shot.refs)
        used = [int(match) for match in _PLACEHOLDER.findall(shot.core)]
        if used and max(used) > refs_count:
            issues.append(Issue(
                "error", shot.id,
                f"core 用了 {{P{max(used)}}}，但只挂了 {refs_count} 张参考图",
            ))
        if shot.video_prompt and _PLACEHOLDER.search(shot.video_prompt):
            issues.append(Issue(
                "error", shot.id,
                "video_prompt 是逐字使用的，{P1} 不会被替换，需自己写 <Picture 1>",
            ))

        # 4) 参考图 id
        for ref_id in shot.asset_refs:
            if ref_id not in known_assets:
                issues.append(Issue(
                    "error", shot.id,
                    f"参考图 {ref_id!r} 不在项目资产/计划资产里",
                ))
        if shot.relays and index == 0:
            issues.append(Issue(
                "error", shot.id, "第一镜不能引用 prev（没有上一镜可接）",
            ))

        # 5) relay_at
        if not (-3.0 <= shot.relay_at <= 0.0):
            issues.append(Issue(
                "error", shot.id,
                f"relay_at={shot.relay_at} 必须在 [-3, 0] 内",
            ))
        elif shot.relay_at != -0.08:
            next_relays = index + 1 < len(shots) and shots[index + 1].relays
            if not next_relays:
                issues.append(Issue(
                    "warn", shot.id,
                    f"relay_at={shot.relay_at} 不会生效：下一镜没有接力",
                ))

        # 6) 动作镜头最好有相机/位移描述（只提醒，不判错）
        if not shot.motion.strip():
            issues.append(Issue(
                "warn", shot.id,
                "motion 为空：视频会退化成「首帧微动」，动作镜建议写一个节拍",
            ))

    return issues


def summarize(issues: Iterable[Issue]) -> tuple[int, int]:
    """返回 ``(errors, warnings)`` 数量。"""
    errors = warnings = 0
    for issue in issues:
        if issue.level == "error":
            errors += 1
        else:
            warnings += 1
    return errors, warnings

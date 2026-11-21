"""资产底图与项目镜头共有的「画面规格」字段。

:class:`h3.assets.Asset`（一张定妆照/场景图）和
:class:`h3.project.ProjectShot`（项目里的一镜）原本各写了一遍
``id / title / width / height / seed / refs / style / note``。
两边对「这一帧画面是什么规格」的定义必须一致，所以抽成基类，
以后加字段只改这一处。

用 ``kw_only=True`` 是为了让子类能自由给字段加默认值
（``ProjectShot.width`` 有默认 2048，``Asset.width`` 没有），
不必被 dataclass 的「默认值必须排在后面」规则绑住。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class MediaSpec:
    """一张画面产物的身份与画布规格。"""

    #: 资产 id（``"A1"``）或镜头 id（``"S01"``）。
    id: str
    #: 人类可读的片名。
    title: str
    #: 出图宽度（像素）。
    width: int
    #: 出图高度（像素）。
    height: int
    #: 采样种子。``None`` = 由调用方按提示词派生（项目镜头用）。
    seed: int | None
    #: 参考图 id。资产之间引用（``"A1"``）；项目镜头还可写 ``"prev"``。
    refs: tuple[str, ...] = ()
    #: 风格底座：``None`` = 默认武侠底座，``"@none"`` = 明确不要，其他 = 名字/路径。
    style: str | None = None
    #: 设计备注（为什么用这个机位/这张底图）。不参与生成。
    note: str = ""

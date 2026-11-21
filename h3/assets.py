"""资产底图（Asset）：一张「剧组资产底图」。

资产是**两条流水线共用**的概念：

* :mod:`h3.plan`（线性流水线）用它生成《空山剑影》的 A1–A5；
* :mod:`h3.project`（接力流水线）用它生成项目自带的定妆照
  （赛博剑客线的 A6 剑客 / A7 仿生战士）。

所以这个 dataclass 单独住一个模块，而不是挂在 ``plan`` 底下——
否则换题材的项目就得依赖《空山剑影》那张制片计划，那是错的依赖方向。
``plan.Asset`` 仍然可用（``h3/plan.py`` 从这里 import）。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Asset:
    """一张「剧组资产底图」。出好之后被分镜当作参考图锁死角色与场景。

    :param id: 资产 id（``"A1"``）。产物落在 ``work/assets/<id>.png``。
    :param width: 出图宽度（像素）。
    :param height: 出图高度（像素）。
    :param seed: 采样种子。**改提示词就等于换 seed**——本仓库的
        ``derive_seed`` 从 core 文字派生种子，所以想换构图得显式改 seed
        或加 ``--seed-bump``。
    :param prompt: 资产图的正向描述（**不要写否定词**）。
    :param refs: 参考图 id。可以是别的资产（``"A1"``），指 ``work/assets/``。
    :param anamorphic: 是否追加宽银幕声明。定妆照通常为 ``False``。
    :param style: 这个资产用哪份风格底座。

        ``None`` = 用默认底座（武侠）；``"@none"`` = 明确不加底座；
        其他名字 = 去 :data:`h3.prompts.STYLES_DIR` 里找。

        换题材时**资产和分镜必须共用同一份底座**——否则定妆照和成片
        的调子会飘。``styles/cyberpunk-blade-runner.txt`` 就是给
        A6/A7 用的。
    """

    id: str
    title: str
    width: int
    height: int
    seed: int
    prompt: str
    refs: tuple[str, ...] = ()
    anamorphic: bool = False
    note: str = ""
    style: str | None = None

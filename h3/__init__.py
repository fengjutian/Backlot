"""片场 Backlot —— MiniMax H3 / H3-Image 自动化工具链。

把「参考图 → 分镜图 → 带音效视频 → 成片」这条链路做成可复现的命令行流程。

    python -m h3 doctor          # 环境体检
    python -m h3 gen assets      # 出 5 张资产底图
    python -m h3 gen shots       # 出 10 张分镜图
    python -m h3 gen video       # 出 10 段带音效视频
    python -m h3 assemble        # 合成 20.04s 成片

装包之后命令名是 ``backlot``；``h3`` 作为兼容别名保留，两者是同一个入口。
"""

from __future__ import annotations

__version__ = "1.1.0"
__all__ = ["__version__"]

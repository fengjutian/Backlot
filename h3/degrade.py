"""OOM 阶梯降级：显存不够时按固定顺序退让，而不是直接报错收工。

为什么要有它
------------

``--ref-max-side 1536`` 是本项目最大的那根显存杠杆，实测能把双参考图镜头的
冷启动从 19 分钟压到 5.5 分钟（``docs/05``）。但它现在是**手动**的：
跑之前没人知道自己需不需要，跑到第 7 镜炸了才知道——而那时候已经烧了半小时。

这里把「人的处置动作」编码成一条**有序阶梯**，只在失败原因确实是显存不足时
才往下走一格，并且每走一格都大声说出来。顺序是有讲究的：

1. **先压参考图。** 参考图按 VAE 潜空间 token 数参与注意力，一张 4.2MP 的图
   ≈ 16k token，和整张输出图一样多。压它省下的显存最多、画面代价最小
   （面部细节会掉一点，但构图不变）。
2. **再降首帧图分辨率。** 视频输出固定 1216×512，首帧给到 1.77MP 已经绰绰有余；
   降到 0.75 倍仍在 1MP 以上，构图完全不受影响。
3. **最后才减帧数。** 这会**改变成片时长**，所以默认**不允许**——
   只有显式给了 ``--allow-shorter`` 才启用。项目模式下永远不允许：
   时轴是写死的，悄悄改一镜的帧数会让整条片子的卡点全错。

不降级的情形
------------

* 报错不是显存不足（比如 API 图被拒）——降级毫无用处，只会浪费一次重跑。
* 阶梯已经到底。
* 调用方显式 ``degrade=False``。

这两种情况都该原样报错，并让 :mod:`h3.advice` 去说下一步。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 视频帧数网格（``17k+5``）的步长与最小值。
FRAME_STEP = 17
MIN_FRAMES = 22

#: 首帧图的降级倍数。低于 0.6 之后画面开始明显发糊，不值得再降。
IMAGE_SCALES: tuple[float, ...] = (0.75, 0.6)

#: 参考图长边阶梯（像素）。只在**比当前设置更小**时才会加进阶梯。
REF_SIDES: tuple[int, ...] = (1024, 768, 512)

#: 输出图片尺寸对齐（ComfyUI 的 VAE 下采样 + patchify 要求 32 的倍数）。
RES_ALIGN = 32

#: 对齐后的最小边。
MIN_RES = 256


_OOM_PATTERN = re.compile(
    r"out of memory|OutOfMemoryError|free:\s*0 bytes|currently allocated|"
    r"allocation failure|显存不足|cuda oom|memory allocation",
    re.IGNORECASE,
)


def is_oom(subject: object) -> bool:
    """这段错误是不是「显存不够」。

    :param subject: 异常对象或错误文本。
    """
    text = subject if isinstance(subject, str) else f"{type(subject).__name__}: {subject}"
    return bool(_OOM_PATTERN.search(text))


@dataclass(frozen=True)
class Step:
    """阶梯上的一格。

    ``None`` 表示「这一项不动」——刻意不用 ``0`` 当哨兵，因为 ``ref_max_side=0``
    本身是合法取值（不缩放）。
    """

    level: int
    label: str
    ref_max_side: int | None = None
    image_scale: float = 1.0
    frames: int | None = None


def previous_grid(frames: int) -> int | None:
    """帧数网格上的上一档；已经到地板就返回 ``None``。"""
    if frames <= MIN_FRAMES:
        return None
    candidate = frames - FRAME_STEP
    return candidate if candidate >= MIN_FRAMES else None


def scale_res(width: int, height: int, scale: float) -> tuple[int, int]:
    """按倍数缩放分辨率，并对齐到 32 的倍数。"""
    if scale >= 1.0 or width <= 0 or height <= 0:
        return width, height

    def align(value: float) -> int:
        aligned = int(round(value / RES_ALIGN)) * RES_ALIGN
        return max(MIN_RES, aligned)

    return align(width * scale), align(height * scale)


def image_ladder(base_ref_max_side: int, *, has_refs: bool) -> tuple[Step, ...]:
    """首帧图阶段的降级阶梯。

    :param base_ref_max_side: 当前设置的参考图长边上限（``0`` = 不缩放）。
    :param has_refs: 这一镜有没有挂参考图。没挂图时压参考图这一步要跳过。
    """
    steps: list[Step] = [Step(0, "原样")]
    current_ref = base_ref_max_side

    if has_refs:
        for side in REF_SIDES:
            # 只往更小的方向走：当前已经是 768 时，1024 那一档没有意义。
            if base_ref_max_side == 0 or side < base_ref_max_side:
                current_ref = side
                steps.append(
                    Step(len(steps), f"参考图长边 → {side}", ref_max_side=side)
                )

    for scale in IMAGE_SCALES:
        steps.append(
            Step(
                len(steps),
                f"首帧图 ×{scale:g}",
                ref_max_side=current_ref if has_refs else None,
                image_scale=scale,
            )
        )

    return tuple(steps)


def video_ladder(frames: int, *, allow_shorter: bool = False) -> tuple[Step, ...]:
    """视频阶段的降级阶梯。

    默认只有「原样」一格——减帧数会改变成片时长，必须由调用方明确授权。
    """
    steps: list[Step] = [Step(0, "原样")]
    if not allow_shorter:
        return tuple(steps)

    current = frames
    while True:
        nxt = previous_grid(current)
        if nxt is None:
            break
        current = nxt
        steps.append(Step(len(steps), f"帧数 → {current}", frames=current))
        if len(steps) >= 4:  # 最多降三档，再降就没有成片价值了
            break
    return tuple(steps)


def ladder_note(steps: tuple[Step, ...], *, kind: str) -> str:
    """一句话描述这条阶梯，用于日志开头。"""
    if len(steps) <= 1:
        return f"（{kind}阶段没有可降级的档位）"
    labels = " → ".join(step.label for step in steps)
    return f"（{kind}阶段降级阶梯：{labels}）"

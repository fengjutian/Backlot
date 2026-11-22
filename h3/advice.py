"""失败诊断：把错误文本翻译成「原因 + 下一步」。

为什么要有它
------------

``docs/04_踩坑与排错手册.md`` 把每个坑的成因和处置都写清楚了，但它在文档里。
用户在一条 47 分钟的批量出片跑到第 7 镜时，看到的是::

    [FAIL] S07      0.0s  -              POST /prompt -> HTTP 500: {"error": ...

然后去翻 30 KB 的手册——这才是真正浪费时间的地方。错误信息自己应该说出下一步。

所以这里把「手册里最常命中的那几条」编码成一张**有序**规则表：给定错误文本，
返回一条 :class:`Advice`（短标签 / 原因 / 下一步 / 可直接粘贴的命令）。

规则表是**有序**的，先匹配先返回，顺序本身就是优先级：先判 CUDA 心跳，再判显存。
反了会出事——OOM 的尾巴上常常也带着 ``CUDA error`` 字样，判反了就是让人去重启
一个本来还健康的进程，而真正该做的只是把参考图压小。

怎么用
------

::

    from h3 import advice
    block = advice.explain(str(exc))     # 空串 = 没有命中规则
    if block:
        print(block)

批量任务用 :func:`summarize`：同一类失败只讲一次，不刷屏。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config import comfy_launch_command

#: ComfyUI 启动命令（**唯一来源**是 h3.config.COMFY_LAUNCH_FLAGS）。
#:
#: 以前这里手抄了一份，还漏了 8GB 卡救星组的三件套——照着提示启动，
#: 正好复现 docs/04 §5.5 的 OOM。
_COMFY_CMD = comfy_launch_command(r"C:\ComfyUI\venv\Scripts\python.exe")


@dataclass(frozen=True)
class Advice:
    """一条诊断结论。"""

    kind: str
    """短标签，用来去重和测试（``oom`` / ``cuda-sticky`` / ...）。"""

    cause: str
    """发生了什么，以及为什么。"""

    next_step: str
    """下一步做什么。"""

    commands: tuple[str, ...] = ()
    """可以直接粘贴的命令（可空）。"""

    def render(self, *, indent: str = "  ") -> str:
        """渲染成给人看的多行文本。"""
        lines = [
            f"{indent}原因：{self.cause}",
            f"{indent}下一步：{self.next_step}",
        ]
        for command in self.commands:
            lines.append(f"{indent}  {command}")
        return "\n".join(lines)


@dataclass(frozen=True)
class _Rule:
    kind: str
    pattern: re.Pattern[str]
    advice: Advice


def _rule(kind: str, pattern: str, cause: str, next_step: str,
          commands: tuple[str, ...] = ()) -> _Rule:
    return _Rule(
        kind,
        re.compile(pattern, re.IGNORECASE),
        Advice(kind, cause, next_step, commands),
    )


#: 有序规则表。**顺序即优先级**，插入新规则时想清楚它该排在哪。
#:
#: 一条规则只对 ``pattern`` 命中的文本生效；都不命中时 :func:`diagnose` 返回
#: ``None``，调用方按老办法打印原始错误——宁可不说，也不要瞎猜。
_RULES: tuple[_Rule, ...] = (
    # ---- 1. 显存不够：压参考图 → 降分辨率 → 减帧数 ----
    # 规则表里排在 CUDA 前面，但实际判定时由 :func:`diagnose` 先做粘滞错误预检。
    _rule(
        "oom",
        r"out of memory|OutOfMemoryError|free:\s*0 bytes|currently allocated|"
        r"allocation failure|显存不足|cuda oom",
        "显存不够。8GB 卡上生图模型和视频模型不能同时驻留，而 ComfyUI "
        "空闲时不会主动卸载模型——刚跑完一镜就提交下一镜，"
        "就会在已占 6.13 GiB 之上再要 5.64 GiB。",
        "按「压参考图 → 降首帧分辨率 → 减帧数」的顺序退让；"
        "参考图是按潜空间 token 数参与注意力的，压它最省时间。"
        "单镜重试前记得先清队列（工具会自动做，手搓脚本不会）。",
        (
            "python -m h3 gen shots --ref-max-side 1536",
            "python -m h3 -v project run <name> --from 7",
        ),
    ),
    # ---- 2. CUDA 上下文已废：重试毫无意义，只能换进程 ----
    _rule(
        "cuda-sticky",
        r"sticky|illegal memory access|device-side assert|"
        r"cuda error:|cudaError|分配器卡死|/system_stats.*\b5\d\d\b",
        "ComfyUI 的 CUDA 上下文已经废了——进程还活着、端口还在监听，"
        "但 /system_stats 直接报 5xx，队列里那个 prompt 会永远卡在 running。",
        "别原地重试：重试只会排在卡死的 job 后面一起等。杀掉进程重起，"
        "再从失败的那一镜续跑（h3 project run 的 --from / gen 的 --only）。",
        (
            "tasklist | findstr python     # 确认是哪个进程占着 8188",
            _COMFY_CMD,
        ),
    ),
    # ---- 3. 服务没起来 ----
    _rule(
        "comfy-down",
        r"连不上 comfyui|connection refused|newconnectionerror|"
        r"failed to establish|10061|connectionreseterror|"
        r"max retries exceeded|urlerror|nodename nor servname",
        "连不上 ComfyUI 服务。要么它没起，要么端口和 --server / H3_SERVER 对不上。",
        "先确认服务在监听，再确认地址一致（默认 http://127.0.0.1:8188）。",
        (
            "python -m h3 doctor --no-online",
            _COMFY_CMD,
        ),
    ),
    # ---- 4. API 图被拒：键名 / 枚举漂移 ----
    _rule(
        "graph-rejected",
        r"拒绝了这个 api 图|node_errors|required input is missing|"
        r"value not in list|returned no output|invalid input",
        "ComfyUI 拒绝了这张 API 图——多半是节点键名或枚举值跟着 ComfyUI 版本漂了。",
        "把实际提交的图打出来，对着 docs/02 的键名表逐项核对："
        "images.image_1 带点号、shift_video 不叫 shift、RandomNoise 用 noise_seed。"
        "这几个键名写错一个，整张图都会被拒。",
        ("python -m h3 dump-graph --shot S03",),
    ),
    # ---- 5. 跑完了但没有产物 ----
    _rule(
        "no-output",
        r"没有产出任何文件",
        "ComfyUI 认为这一镜跑完了，但 history 的 outputs 里没有文件——"
        "通常是 SaveImage / CreateVideo 的前缀或输出目录不对。",
        "看 ComfyUI 控制台最后几行，确认 <ComfyUI>/output 下有没有 h3/ 子目录。",
        ("python -m h3 doctor",),
    ),
    # ---- 6. 超时 ----
    _rule(
        "timeout",
        r"超时|timeout|timed out",
        "单个任务超过了 --timeout（默认 3600s）。低配机器上双参考图镜头的"
        "冷启动实测可到 19 分钟，加上模型加载很容易顶到上限。",
        "把超时提高再跑；如果同一条命令反复超时，按 CUDA 卡死处理（重启进程）。",
        ("python -m h3 -v gen shots --only S08 --timeout 7200",),
    ),
    # ---- 7. 帧数网格 ----
    _rule(
        "frame-grid",
        r"17k\+5|不在 17k|帧数必须",
        "帧数不在模型的硬约束网格上。H3 Video 的 length 只接受 17k+5。",
        "改成 5 / 22 / 39 / 56 / 73 / 90…… 之一，然后看 plan 里的时轴。",
        ("python -m h3 plan",),
    ),
    # ---- 8. 后续抽帧失败（接力链断了） ----
    _rule(
        "relay-frame",
        r"抽不出末帧|抽不出接力帧|接力帧缺失",
        "这一镜的视频不完整或时长太短（< 0.08s），ffmpeg 抽不到末帧，"
        "下一镜的接力源就断了。",
        "确认那个 .mp4 能正常播放；必要时 --force / --seed-bump 重出这一镜，"
        "接力链会从这一镜重新接上。",
        ("python -m h3 project run <name> --from <失败镜号>",),
    ),
    # ---- 9. ffmpeg 不在 ----
    _rule(
        "ffmpeg",
        r"ffmpeg|ffprobe|ffmpeg 未找到|找不到 ffmpeg",
        "找不到 ffmpeg / ffprobe。裁剪、拼接、抽末帧、响度测量全都要它。",
        "装一个并让它进 PATH，或者用 --ffmpeg / --ffprobe 显式指定。",
        ("winget install --id Gyan.FFmpeg -e",),
    ),
    # ---- 10. 前置产物缺失 ----
    _rule(
        "missing-input",
        r"参考图不存在|参考图缺失|缺少参考图|分镜图.*不存在|"
        r"参考资产缺失|首帧图.*不存在",
        "前置产物还没生成，或者被 --work-dir 指到了另一个目录。",
        "按依赖顺序跑：资产底图 → 分镜图 → 视频。",
        (
            "python -m h3 gen assets",
            "python -m h3 gen shots",
            "python -m h3 gen video",
        ),
    ),
)

#: 按 kind 索引，供 :func:`diagnose` 做预检。
_BY_KIND: dict[str, Advice] = {rule.kind: rule.advice for rule in _RULES}

#: 走预检、不再进顺序匹配的两个 kind。
_PRECHECKED = frozenset({"cuda-sticky", "oom"})

#: 「这个 CUDA 上下文肯定死了」的硬标志。**命中即粘滞**，不看别的字样。
#:
#: ``recovered from an allocation failure by trimming the pool and retrying``
#: 也在里面：日志里**连续刷**这一行是分配器卡死的典型症状（docs/04），
#: 那种状态下重试 prompt 没意义，只能换进程。
_STICKY_HARD = re.compile(
    r"sticky|illegal memory access|device-side assert|"
    r"/system_stats[^\n]{0,60}?\b5\d\d\b|分配器卡死|"
    r"recovered from an allocation failure",
    re.IGNORECASE,
)

#: 显存不足的判定。和 :data:`h3.degrade._OOM_PATTERN` 刻意分开：
#: 那边决定「要不要降级」，这边决定「怎么解释给人听」。
_OOM = re.compile(
    r"out of memory|OutOfMemoryError|free:\s*0 bytes|currently allocated|"
    r"allocation failure|显存不足|cuda oom",
    re.IGNORECASE,
)


def diagnose(subject: object) -> Advice | None:
    """从异常或错误文本里判断发生了什么。

    判两次而不是一次，因为「CUDA 上下文死了」和「显存不够」的文本会互相污染：

    * 真正的粘滞错误（``sticky`` / ``illegal memory access`` / ``device-side
      assert`` / ``/system_stats`` 5xx）**无论夹带什么别的字样**都先判它——
      这种情况下降级重试毫无意义。
    * 其余情况下先判显存不足：``CUDA error: out of memory`` 这种文本既是
      「CUDA 出错」也是「显存不足」，但该做的处置是降级，不是重启。

    :param subject: 异常对象、异常字符串或任意错误文本。
    :return: 命中时返回 :class:`Advice`，都不命中返回 ``None``。
    """
    text = subject if isinstance(subject, str) else f"{type(subject).__name__}: {subject}"
    if not text.strip():
        return None
    if _STICKY_HARD.search(text):
        return _BY_KIND["cuda-sticky"]
    if _OOM.search(text):
        return _BY_KIND["oom"]
    for rule in _RULES:
        if rule.kind in _PRECHECKED:
            continue
        if rule.pattern.search(text):
            return rule.advice
    return None


def explain(subject: object, *, indent: str = "  ") -> str:
    """命中规则时返回渲染好的诊断块，否则返回空串。"""
    found = diagnose(subject)
    return "" if found is None else found.render(indent=indent)


def summarize(subjects: object, *, indent: str = "  ") -> str:
    """把一批错误汇总成诊断块，同一类只讲一次。

    :param subjects: 可迭代的错误对象/文本（比如一个 :class:`BatchReport`
        里所有失败任务的 ``message``）。传单个字符串也行。
    """
    if isinstance(subjects, str):
        subjects = [subjects]
    seen: dict[str, Advice] = {}
    for item in subjects:
        found = diagnose(item)
        if found is not None and found.kind not in seen:
            seen[found.kind] = found
    if not seen:
        return ""
    lines = ["", "--- 诊断 ---"]
    for advice in seen.values():
        lines.append(f"[{advice.kind}] {advice.cause}")
        lines.append(f"{indent}下一步：{advice.next_step}")
        for command in advice.commands[:2]:
            lines.append(f"{indent}  {command}")
    return "\n".join(lines)

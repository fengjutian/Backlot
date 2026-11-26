"""``h3`` 的命令行参数定义（从 ``cli.py`` 拆出来的纯 argparse 部分）。

为什么单独一个模块
------------------

``cli.py`` 一度有 1400 行：命令实现、输出格式、参数定义全挤在一起。
参数定义只依赖 ``graphs`` / ``clip`` / ``storyboard`` / ``assemble`` 里的常量，
和命令实现没有关系；拆出来之后：

* ``cli.py`` 只留「拿到 args 之后做什么」；
* 参数面可以单独测（``cli.build_parser`` 仍是公开入口）；
* 新增子命令时不必在 1000 行里翻找。

命令实现通过 ``commands`` 注册表注入，**本模块不 import cli**，没有循环依赖。
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Callable, Mapping

from . import __version__
from . import assemble as assemble_mod
from . import clip as clip_mod
from . import graphs
from . import storyboard as storyboard_mod
from .config import Settings

#: ``--video-lora`` 档位表（真身在 :mod:`h3.graphs`，这里只做转发）。
VIDEO_LORA_CHOICES = graphs.VIDEO_LORA_CHOICES


# --------------------------------------------------------------------------
# 参数解析
# --------------------------------------------------------------------------


def _add_video_options(parser: argparse.ArgumentParser) -> None:
    """三个入口（gen / clip / story）共用的视频参数。

    以前这段在三个子命令里各抄一遍，已经漂过：``--video-steps`` 的默认值
    三处都是 8，配 4 步 LoRA 或基座都是错的。现在只写一份，步数由档位带出。
    """
    parser.add_argument(
        "--video-steps", type=int, default=None,
        help="视频采样步数。默认跟着 --video-lora 走"
             "（8step=8 / 4step=4 / turbo-*=8 / none=20），显式给才覆盖",
    )
    parser.add_argument(
        "--video-lora", choices=sorted(VIDEO_LORA_CHOICES), default="8step",
        help="视频 Turbo LoRA 档位："
             + " / ".join(f"{name}={steps}步"
                          for name, (_file, steps) in VIDEO_LORA_CHOICES.items()),
    )
    parser.add_argument(
        "--video-attention", default=graphs.VIDEO_SAMPLER["attention"],
        help="视频注意力后端；传 default 用 ComfyUI 默认的 pytorch attention",
    )
    parser.add_argument(
        "--video-sigma-shift", action="store_true",
        help="显式接 MiniMaxH3SigmaShift（社区权重路线用，官方路线默认不接）",
    )
    parser.add_argument(
        "--lora-low-vram", action="store_true",
        help="MiniMaxH3TurboLoRA 用 low_vram（merge 进权重，峰值显存最低，"
             "但量化基座上会明显变软；8GB 卡 OOM 时才开）",
    )


def _add_global_options(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    """把全局参数挂到 parser 上。

    ``suppress=True`` 用于子解析器：默认值设为 ``argparse.SUPPRESS``，
    这样「用户没写这个参数」时 argparse **不会碰这个属性**，
    主解析器已经解析出来的值就不会被子解析器的默认值覆盖。
    效果是 ``h3 --comfy-root X doctor`` 和 ``h3 doctor --comfy-root X`` 都能用。
    """
    if suppress:
        extra: dict[str, Any] = {"default": argparse.SUPPRESS}
    else:
        extra = {}

    parser.add_argument(
        "--comfy-root",
        help="ComfyUI 安装目录（默认 C:\\ComfyUI）",
        **({"default": str(Settings().comfy_root)} if not suppress else extra),
    )
    parser.add_argument(
        "--server",
        help="ComfyUI 地址（默认 http://127.0.0.1:8188）",
        **({"default": Settings().server} if not suppress else extra),
    )
    parser.add_argument(
        "--work-dir",
        help="产物目录（默认 <仓库>/work）",
        **({"default": str(Settings().work_dir)} if not suppress else extra),
    )
    parser.add_argument(
        "--ref-max-side",
        type=int,
        help="参考图长边上限像素（0=不缩放）。压参考图能大幅降低条件序列长度，"
             "在低内存机器上是最大的提速杠杆",
        **({"default": Settings().ref_max_side} if not suppress else extra),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        help="单个任务的超时秒数（默认 3600）",
        **({"default": Settings().timeout} if not suppress else extra),
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="输出详细日志",
        **({"default": False} if not suppress else extra),
    )


#: 产品名：装包后的主命令。
PROG_NAME = "backlot"
#: 兼容名：``python -m h3`` 和旧脚本用它，两者是同一个入口。
LEGACY_PROG_NAME = "h3"


def _prog_name(executable: str | None = None) -> str:
    """按「用户敲的是哪个命令」决定 usage / ``--version`` 显示什么。

    ``backlot`` 与 ``h3`` 是同一入口的两个 console script，显示哪一个
    取决于 ``sys.argv[0]``。拿不到脚本名时（``python -m h3``、直接调
    ``build_parser()``）一律显示 ``h3``，旧文档里的 ``usage: h3 ...``
    就仍然对得上。
    """
    raw = executable if executable is not None else (sys.argv[0] or "")
    name = os.path.basename(raw)
    if name.lower().endswith(".exe"):
        name = name[:-4]
    return PROG_NAME if name == PROG_NAME else LEGACY_PROG_NAME


def build_parser(
    commands: Mapping[str, Callable],
    *,
    prog: str | None = None,
) -> argparse.ArgumentParser:
    """构造解析器；``prog`` 缺省时按入口脚本名推断（见 :func:`_prog_name`）。"""
    prog = prog or _prog_name()
    parser = argparse.ArgumentParser(
        prog=prog,
        description="片场 Backlot · MiniMax H3 / H3-Image 本地短片流水线",
    )
    parser.add_argument(
        "--version", action="version", version=f"{prog} {__version__}",
        help="打印版本号后退出",
    )
    _add_global_options(parser, suppress=False)

    # 子命令也接受同一批全局参数（用 SUPPRESS 避免默认值互相覆盖）
    common = argparse.ArgumentParser(add_help=False)
    _add_global_options(common, suppress=True)

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", parents=[common], help="环境体检")
    p.add_argument("--no-online", action="store_true", help="不检查 ComfyUI 服务")
    p.set_defaults(func=commands["cmd_doctor"])

    p = sub.add_parser("plan", parents=[common], help="查看制片计划")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=commands["cmd_plan"])

    p = sub.add_parser("models", parents=[common], help="模型清单")
    p.add_argument("--verify", action="store_true", help="检查本地文件是否齐全")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=commands["cmd_models"])

    p = sub.add_parser("styles", parents=[common], help="风格包（StylePack）")
    styles_sub = p.add_subparsers(dest="styles_command", required=True)
    sp = styles_sub.add_parser("list", parents=[common], help="列出可用风格")
    sp.set_defaults(func=commands["cmd_styles_list"])
    sp = styles_sub.add_parser("show", parents=[common], help="查看一个风格包")
    sp.add_argument("name", help="风格 id、@default 或 @none")
    sp.set_defaults(func=commands["cmd_styles_show"])
    sp = styles_sub.add_parser("check", parents=[common], help="校验 styles 目录")
    sp.set_defaults(func=commands["cmd_styles_check"])

    p = sub.add_parser("gen", parents=[common], help="生成产物")
    p.add_argument("stage", choices=["assets", "shots", "video"])
    p.add_argument("--only", help="只跑指定 id，逗号分隔（如 A1,S03）")
    p.add_argument("--skip", help="跳过指定 id，逗号分隔")
    p.add_argument("--force", action="store_true", help="忽略已有产物，强制重跑")
    p.add_argument("--seed-bump", type=int, default=0, help="seed 偏移量（用于换构图）")
    p.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    _add_video_options(p)
    p.set_defaults(func=commands["cmd_gen"])

    p = sub.add_parser("dump-graph", parents=[common], help="打印某个任务的 API 图")
    p.add_argument("--shot", help="镜头 id（如 S03）")
    p.add_argument("--asset", help="资产 id（如 A1）")
    p.set_defaults(func=commands["cmd_dump_graph"])

    p = sub.add_parser(
        "clip", parents=[common],
        help="给一句提示词，出一段带原生音效的武侠片段（旁路入口，不碰 plan.py）",
    )
    p.add_argument("prompt", nargs="+", help="场景描述。可以不加引号，直接写一整句")
    p.add_argument("--name", help="片段名（默认从提示词派生）")
    p.add_argument("--ref", action="append",
                   help="参考图路径，可重复。挂上人物图能锁住造型")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"视频帧数，必须落在 17k+5 网格（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--seed", type=int,
                   help="种子（默认按提示词确定性派生，同样提示词出同样画面）")
    p.add_argument("--motion", default="",
                   help="额外的运动描述，只进视频段，不进首帧图")
    p.add_argument("--sound", help="音效描述（默认按场景关键词自动派生）")
    p.add_argument("--video-prompt", help="完整视频提示词（给了就原样使用，不再拼装）")
    p.add_argument("--style", help="风格包：@default（默认武侠）/ @none（不加底座）"
                                  "/ 目录式 id（如 noir-1940s）/ 旧 txt 名 / 路径。"
                                  "`h3 styles list` 可看全部")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度（32 的倍数）")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度（32 的倍数）")
    p.add_argument("--skip-image", action="store_true",
                   help="跳过首帧图，直接用已存在的 <name>.png 出视频")
    p.add_argument("--normalize-lufs", type=float, default=0.0,
                   help="音频目标响度（LUFS）。H3 原生音效电平偏低（实测 -42 LUFS），"
                        "默认 0=不处理；想听清楚就传 -20 之类")
    p.add_argument("--allow-shorter", action="store_true",
                   help="显存不足时允许用「减帧数」这一档自动降级（会缩短成片，默认不允许）")
    p.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    p.add_argument("--no-guard", action="store_true",
                   help="关掉显存守卫（不等队列/空闲显存、不自动卸模型）；排障用")
    _add_video_options(p)
    p.set_defaults(func=commands["cmd_clip"])

    p = sub.add_parser(
        "story", parents=[common],
        help="给一段故事，自动拆成多个镜头逐个出片并串成一条",
    )
    p.add_argument("prompt", nargs="+", help="故事提示词。可以不加引号，直接写一整段")
    p.add_argument("--name", help="片名（默认从提示词派生）")
    p.add_argument("--ref", action="append",
                   help="参考图路径，可重复。挂上人物图能锁住造型")
    p.add_argument("--limit", type=int, default=0,
                   help=f"最多几个场景。0=自动（自动也封顶 {storyboard_mod.MAX_SCENES}）")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"每镜帧数，必须落在 17k+5 网格（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--seed", type=int,
                   help="种子（默认按每镜描述确定性派生，同样提示词出同样画面）")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度（32 的倍数）")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度（32 的倍数）")
    p.add_argument("--skip-image", action="store_true",
                   help="跳过首帧图，直接用已存在的 <name>-NN.png 出视频")
    p.add_argument("--style", help="风格包：@default（默认武侠）/ @none（不加底座）"
                                  "/ 目录式 id（如 noir-1940s）/ 旧 txt 名 / 路径。"
                                  "`h3 styles list` 可看全部")
    p.add_argument("--normalize-lufs", type=float, default=storyboard_mod.DEFAULT_STORY_LUFS,
                   help=f"成片目标响度（LUFS）。默认 {storyboard_mod.DEFAULT_STORY_LUFS}"
                        "（和 h3 assemble 的成片一致）；0 = 不处理")
    p.add_argument("--allow-shorter", action="store_true",
                   help="显存不足时允许逐镜用「减帧数」这一档自动降级"
                        "（成片可能变短，默认不允许）")
    p.add_argument("--force", action="store_true",
                   help="已有镜头也重跑。默认按输入指纹跳过已完成的镜头"
                        "（中途失败时重跑只补没跑完的）")
    p.add_argument("--phase-split", action=argparse.BooleanOptionalAction,
                   default=True,
                   help="先批量出首帧图、再批量出视频（省模型切换）。"
                        "用 --no-phase-split 做 A/B 对照；两者输出等价")
    p.add_argument("--retries", type=int, default=2,
                   help="单镜最多尝试几次（含第一次）。只有显存不足才重试")
    p.add_argument("--no-guard", action="store_true",
                   help="关掉显存守卫（排障用）")
    p.add_argument("--dry-run", action="store_true",
                   help="只拆分并打印每镜的 API 图，不提交、不拼接、不联网")
    _add_video_options(p)
    p.set_defaults(func=commands["cmd_story"])

    p = sub.add_parser(
        "project", parents=[common],
        help="项目模式：末帧接力的多镜短片（h3/projects/<name>.py）",
    )
    project_sub = p.add_subparsers(dest="project_command", required=True)

    # 子命令也挂 common：``h3 project run dragon-inn --verbose`` 这种写法
    # 和其它子命令保持一致（以前这里会报 unrecognized arguments）。
    pp = project_sub.add_parser("list", parents=[common], help="列出所有项目")
    pp.set_defaults(func=commands["cmd_project_list"])

    pp = project_sub.add_parser("show", parents=[common],
                                help="摊开一个项目的分镜与提示词")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--prompts", action="store_true", help="连每镜的场景/运动/音效一起打出来")
    pp.set_defaults(func=commands["cmd_project_show"])

    pp = project_sub.add_parser(
        "assets", parents=[common], help="生成项目自带的资产底图（定妆照）")
    pp.add_argument("name", help="项目名（如 cyberpunk-duel）")
    pp.add_argument("--only", help="只跑指定 id，逗号分隔（如 A6,A7）")
    pp.add_argument("--skip", help="跳过指定 id，逗号分隔")
    pp.add_argument("--force", action="store_true", help="忽略已有产物，强制重跑")
    pp.add_argument("--seed-bump", type=int, default=0, help="seed 偏移量（用于换构图）")
    pp.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    pp.set_defaults(func=commands["cmd_project_assets"])

    pp = project_sub.add_parser(
        "lock", parents=[common],
        help="锁定配方与产物 SHA（默认整片；pinned 后不再重算）")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--shots", help="只锁这些镜（逗号分隔；默认全片）")
    pp.set_defaults(func=commands["cmd_project_lock"])

    pp = project_sub.add_parser(
        "unlock", parents=[common],
        help="解除 pinned（--shots 只解这些；默认删整个锁）")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--shots", help="只解这些镜（逗号分隔）")
    pp.set_defaults(func=commands["cmd_project_unlock"])

    pp = project_sub.add_parser(
        "verify", parents=[common],
        help="校验锁：输入/产物 SHA 有任何漂移就返回 1")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.set_defaults(func=commands["cmd_project_verify"])

    pp = project_sub.add_parser(
        "identity", parents=[common],
        help="生成身份复核图：定妆照 + 每镜首帧并排（人工检查换人/换装）")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--out", help="输出路径（默认 work/qa/<name>-identity.png）")
    pp.set_defaults(func=commands["cmd_project_identity"])

    pp = project_sub.add_parser(
        "ab", parents=[common],
        help="单镜 A/B：同提示词跑 N 个 seed，按运动量选最好的一版")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--shot", required=True, help="只跑这一镜（如 S09）")
    pp.add_argument("--candidates", type=int, default=3,
                    help="候选数量（默认 3）")
    pp.add_argument("--seed-step", type=int, default=101,
                    help="候选之间的 seed 步长（默认 101）")
    pp.add_argument("--apply", action="store_true",
                    help="把运动量最大的一版写回正式产物（会更新 manifest）")
    pp.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径")
    pp.set_defaults(func=commands["cmd_project_ab"])

    pp = project_sub.add_parser(
        "lint", parents=[common],
        help="提交前静态检查：否定词/角色 look/参考图/占位符/relay_at")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.set_defaults(func=commands["cmd_project_lint"])

    pp = project_sub.add_parser(
        "run", parents=[common],
        help="跑一个项目（逐镜末帧接力 → 拼接 → 响度归一化）")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--from", dest="start", type=int, default=1,
                    help="从第几镜开始（1 起）。断点续跑用；越界直接报错")
    pp.add_argument("--limit", type=int, default=0,
                    help="最多跑几镜（在 --only/--skip 筛选之后）。0=全部")
    pp.add_argument("--only", help="只跑指定镜 id，逗号分隔（如 S03,S05）")
    pp.add_argument("--skip", help="跳过指定镜 id，逗号分隔")
    pp.add_argument("--force", action="store_true",
                    help="已有产物也重跑（改了提示词/返工时用；默认按输入指纹跳过）")
    pp.add_argument("--draft", action="store_true",
                    help="草稿模式：接力镜头跳过首帧图（直接用上一镜末帧），"
                         "产物带 -draft 后缀，不覆盖正式成片")
    pp.add_argument("--seed-bump", type=int, default=0,
                    help="所有镜头 seed 统一偏移（换构图/换一版；参与指纹）")
    pp.add_argument("--qa-retry", type=int, default=0, metavar="N",
                    help="每镜生成后量帧间差异，判为静帧时自动换 seed 重拍，"
                         "最多 N 次（需要 numpy + Pillow）")
    pp.add_argument("--out", help="成片名前缀（默认用项目名）")
    pp.add_argument("--retries", type=int, default=3,
                    help="单镜最多尝试几次（含第一次；重试前会清队列 + 卸显存）")
    pp.add_argument("--no-assemble", action="store_true", help="只出片段，不拼成片")
    pp.add_argument("--restart-each-shot", action="store_true",
                    help="每镜之前重启一次 ComfyUI。8GB 卡上实测："
                         "一个新实例的第一张图能成，之后必 OOM；"
                         "每镜多约 45 秒换稳定")
    pp.add_argument("--dry-run", action="store_true",
                    help="只打印每镜的提示词，不提交、不联网")
    pp.add_argument("--qa", action="store_true",
                    help="成片后跑量化验收（静帧级镜头/跨镜色调漂移）；"
                         "需要 numpy + Pillow，不达标时退出码为 1")
    pp.set_defaults(func=commands["cmd_project_run"])

    p = sub.add_parser(
        "predict", parents=[common],
        help="开跑前预估耗时（读 work/history.jsonl + docs/05 基线，不连 ComfyUI）",
    )
    predict_target = p.add_mutually_exclusive_group()
    predict_target.add_argument("--project", help="预测某个项目（h3/projects/<name>.py）")
    predict_target.add_argument("--story", help="预测一段故事：先按规则拆分，再算 N 镜的耗时")
    predict_target.add_argument("--clip", action="store_true", help="预测单条 clip")
    p.add_argument("--limit", type=int, default=0, help="--story 的场景数上限（0=自动）")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"--clip / --story 的每镜帧数（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--ref", action="append", help="参考图路径，可重复（只用来数张数）")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度")
    p.add_argument("--skip-image", action="store_true",
                   help="--clip / --story 时跳过首帧图，只算视频")
    p.add_argument("--history", help="历史文件路径（默认 <work>/history.jsonl）")
    p.add_argument("--detail", action="store_true", help="逐个任务列出来，不只给阶段合计")
    p.add_argument("--json", action="store_true", help="输出 JSON（给脚本用）")
    p.set_defaults(func=commands["cmd_predict"])

    p = sub.add_parser(
        "web", parents=[common],
        help="起浏览器输入页（需 pip install fastapi uvicorn python-multipart）",
    )
    p.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本地")
    p.add_argument("--port", type=int, default=8080, help="端口，默认 8080")
    p.add_argument("--token", default=None,
                   help="访问 token（默认读 H3_WEB_TOKEN；设了才启用访问控制）。"
                        "非本机监听时强烈建议设置，第一次用 /?token=… 打开")
    p.add_argument("--allow-insecure", action="store_true",
                   help="绑定非本机地址且没设 token 时，确实要在无鉴权状态下暴露")
    p.set_defaults(func=commands["cmd_web"])

    p = sub.add_parser("assemble", parents=[common], help="合成成片")
    p.add_argument("--out", help="输出路径")
    p.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径")
    p.add_argument("--ffprobe", help="ffprobe 可执行文件路径")
    p.add_argument("--fade-in", type=float, default=0.5, help="开头淡入秒数")
    p.add_argument("--fade-out", type=float, default=0.5, help="结尾淡出秒数")
    p.add_argument("--aspect", type=float, default=assemble_mod.DEFAULT_ASPECT,
                   help="成片目标画幅比，如 2.35（0=不裁切，保留素材原始画幅）")
    p.add_argument("--audio-target-lufs", type=float,
                   default=assemble_mod.DEFAULT_AUDIO_TARGET_LUFS,
                   help="音频响度目标（LUFS）。0=不做归一化。"
                        "只往上抬且抬有限，保留剧本刻意安排的动态反差")
    p.add_argument("--title", help="叠加的片名（需要 --title-font）")
    p.add_argument("--title-font", help="字体文件路径（.ttf/.otf）")
    p.add_argument("--keep-temp", action="store_true", help="保留中间文件")
    p.set_defaults(func=commands["cmd_assemble"])

    p = sub.add_parser(
        "deliver", parents=[common],
        help="交付后处理：2× 上采样 / 淡入淡出 / 片名 / 底噪 / 切点微淡")
    p.add_argument("video", help="输入成片（如 work/clip/dragon-inn.mp4）")
    p.add_argument("--out", help="输出路径（默认 work/deliver/<name>-2x.mp4）")
    p.add_argument("--scale", type=int, default=2, help="上采样倍数（1=不上采样）")
    p.add_argument("--fade-in", type=float, default=0.4, help="片头淡入秒数")
    p.add_argument("--fade-out", type=float, default=0.6, help="片尾淡出秒数")
    p.add_argument("--title", help="叠加片名（中文用默认微软雅黑）")
    p.add_argument("--font", default=None, help="片名字体路径")
    p.add_argument("--bed-db", type=float, default=None,
                   help="铺底噪的增益（如 -42；默认不铺）")
    p.add_argument("--cuts", help="镜头切点秒数，逗号分隔（做 45ms 微淡）")
    p.add_argument("--cut-fade-ms", type=int, default=45,
                   help="切点微淡宽度（毫秒，0=关）")
    p.add_argument("--crf", type=int, default=17, help="x264 CRF（越小越清晰）")
    p.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径")
    p.add_argument("--dry-run", action="store_true", help="只打印命令，不编码")
    p.set_defaults(func=commands["cmd_deliver"])

    p = sub.add_parser("contact", parents=[common], help="生成产物缩略图墙")
    p.set_defaults(func=commands["cmd_contact"])

    p = sub.add_parser("all", parents=[common], help="一条龙：资产 → 分镜 → 视频 → 成片")
    p.add_argument("--skip-video", action="store_true", help="只跑到分镜图")
    p.add_argument("--fade-in", type=float, default=0.5)
    p.add_argument("--fade-out", type=float, default=0.5)
    p.add_argument("--title")
    p.add_argument("--title-font")
    p.set_defaults(func=commands["cmd_all"])

    return parser



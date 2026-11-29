"""从 `scripts/shoot_selfie_vlog.py` 直接导出提示词全表到 docs/21。

为什么要脚本导出而不是手抄：docs/04 §2.2 记过一次事故——文档里的提示词是手抄的，
后来代码改了、文档没改，有人照文档把否定词带回了代码。这里是同一条教训的第二次应用：
凡是「文档里的提示词」，都必须从代码生成。

用法::

    python scripts/dump_selfie_prompts.py
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TARGET = ROOT / "docs" / "21_自拍vlog小兔子灯_提示词全表.md"

#: 每一档 refine 的一句话说明（顺序即文档顺序）。
REFINE_NOTES = {
    "bare": "去内搭：吊带直接贴身，肩上只有它自己的细缎带肩带。",
    "full": "版型 +1 档（`softly gathered over a fuller bust`）——576 宽下几乎看不出。",
    "fuller": "版型 +2 档（`filled out over a noticeably fuller, softly rounded bust`），成片用这档。",
    "max": "版型 +3 档 + 薄棉。**碎花丢了**（变成素色罗纹），所以还要再出一档。",
    "max-floral": "版型同 `max`，碎花写两遍——保住了。",
    "modal": "换薄莫代尔。**吊带被画成短袖紧身 T**（`cut close and softly clinging` 的副作用）。",
    "modal2": "薄莫代尔 + 写死细肩带/无袖/裸肩。肩带回来了，**碎花又没了**。",
    "modal3": "薄莫代尔 + 碎花写两遍。三样齐了，但**皮肤开始起黑点**。",
    "modal-clean": "回到干净首帧重开链 + 干净皮肤 + 印花只在布上。皮肤干净，**右臂多出一只薄纱袖**。",
    "modal-clean2": "再加上「无袖、双臂全裸、哑光实心」。干净 + 无袖 + 锐，**素色**（成片用这档）。",
}


def load_module():
    spec = importlib.util.spec_from_file_location(
        "shoot_selfie_vlog", ROOT / "scripts" / "shoot_selfie_vlog.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    m = load_module()
    out: list[str] = []
    add = out.append

    add("# 21 · 自拍 vlog · 小兔子灯：提示词全表\n")
    add("> **本文由 `work/_dump_selfie_prompts.py` 从 `scripts/shoot_selfie_vlog.py` 直接导出**，")
    add("> 不是手抄。代码改了重跑一次即可，避免文档与实际提示词漂移（见 docs/04 §2.2）。\n")
    add("> 项目实录见 [docs/20](20_项目实录_自拍vlog小兔子灯.md)。\n")
    add("---\n")

    add("## 1. 角色 / 场景 / 光（逐字复用）\n")
    for label, value in (
        ("LOOK · 人物", m.LOOK),
        ("ROOM · 场景", m.ROOM),
        ("LIGHT · 光", m.LIGHT),
    ):
        add(f"### {label}\n")
        add("```text")
        add(value)
        add("```\n")

    add("## 2. 首帧图提示词（`<Picture 1>`）\n")
    add("```text")
    add(m.IMAGE_CORE)
    add("```\n")
    add("**两条硬规则**：场景描述里不出现 `no XXX`（H3-Image 无负向提示词路径，")
    add("否定词会把概念正向激活）；首帧只写静帧，运动全部留给视频段。\n")

    add("## 3. 换装 / 改版重绘（`--phase refine`）\n")
    add("做法：拿现有首帧当 `<Picture 1>` 参考图重绘，只替换**服装那一句**，")
    add("其余（脸、痣、丸子头、姿势、房间、光线）逐字不动。\n")
    add("| 档位 | 改了什么 |")
    add("| --- | --- |")
    for key in m.REFINE_CORES:
        add(f"| `{key}` | {REFINE_NOTES.get(key, '')} |")
    add("")
    for key, core in m.REFINE_CORES.items():
        add(f"### `--refine {key}`\n")
        add("```text")
        add(core)
        add("```\n")

    add("## 4. 视频提示词（三段式）\n")
    add("`integrated_multimodal_description` 写画面与调度，`overall_soundscape` 写环境声")
    add("+ **台词原文**，`non_diegetic_music: N/A`——后两段是结构化字段，原生音效即来自此。\n")
    add("| 版本 | 差异 |")
    add("| --- | --- |")
    add("| `v1` | 初版。空镜式描述 + `waves twice`，语速 4.62 字/秒 |")
    add("| `v2` | 只改措辞（relaxed / unhurried / never rushed）+ 回头只转一点 |")
    add("| `v3` | v2 +「第一个画面就开口、末字落片尾」（配 `--frames 209`） |")
    add("| `v4` | v3 + 钉住构图（`no reframing and no tilt up or down`） |")
    add("| `v5` | v4 + 薄布肩线轮廓光 |")
    add("| `v6` | v5 + 皮肤干净 / 印花只在布上 / `crisp and sharp` |")
    add("")
    for key, prompt in m.VIDEO_PROMPTS.items():
        add(f"### `--prompt {key}`\n")
        add("```text")
        add(prompt)
        add("```\n")

    add("## 5. 台词\n")
    add("```text")
    add("哈喽大家好！今天终于放假啦，带你们看看我新买的小兔子灯，是不是超级可爱？")
    add("```\n")
    add("34 字。**台词只写在 `overall_soundscape` 里**，不进首帧图；H3 音视频联合生成，")
    add("口型天生同步。Vosk 复核逐字命中（「哈喽」被听成 HELLO，其余 33 字全对）。\n")

    add("## 6. 这次新增的写法铁律\n")
    add("1. **语速不是风格参数，是「字数 ÷ 秒数」。** 同一句 34 字：192 帧 → 4.62 字/秒，")
    add("   209 帧 → 4.01 字/秒；只写 `unhurried` 两版字速一模一样。要慢只能给秒数，")
    add("   并让台词铺满整条（首帧就开口、末字落片尾），否则开头笑、结尾收会白吃掉 1 秒多。")
    add("2. **改版必用参考图重绘，别重抽脸。** 但 refine 会**攒噪点**，五连之后皮肤会起黑点；")
    add("   正确做法是回到最初那张干净首帧重开一条链。")
    add("3. **密集小图案在小分辨率下会「漏」到皮肤上。** 碎花的黑点会铺满脖子锁骨；")
    add("   写死 `her skin is clean, even and smooth...` + `the print sitting on the fabric only`。")
    add("4. **版型要用服装语言，不要写身体部位。** `bodice filled out over a fuller bust` 能涨一档")
    add("   且不肿脸；直接写身体部位会把肩宽、脸型一起画肿，还容易把布画透。")
    add("5. **改结构要三件一起写**：`two thin ribbon straps` + `sleeveless` + `both arms completely bare`。")
    add("   只写 `cut close and softly clinging` 会把细吊带画成短袖紧身 T，甚至画出一只薄纱袖；")
    add("   同时用 `matte, solid, lined and fully opaque` 压住「薄 = 透」。")
    add("6. **同一套提示词的视频 seed 是抽签。** 7711 后半段机位压下去、7712 全程稳；")
    add("   209 帧比 192 帧更容易漂——多 0.7 秒就多攒 0.7 秒的漂移。\n")

    TARGET.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {TARGET} ({len(out)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

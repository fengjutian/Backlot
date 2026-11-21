# 风格包（StylePack）编写指南

一个风格包 = **一段逐字复用的视觉底座** + **一组元数据**（视频头部、音效词汇、画幅、响度）。
它只决定“看起来/听起来像什么”，不决定“拍什么”；剧情、资产、分镜属于 `h3/projects/*.py`。

设计全文见 [docs/07 多风格与风格包设计](../docs/07_多风格与风格包设计.md)。

---

## 1. 快速开始

```powershell
# 看现有风格
python -m h3 styles list

# 从模板复制一份
Copy-Item -Recurse styles\_template styles\my-style
# 改 style.toml 的 id/title/description，改 style.txt 的正文

# 校验
python -m h3 styles check

# 预览（不连 ComfyUI）
python -m h3 clip "雨夜街头，风衣男人点烟" --style my-style --dry-run
```

也可以用旧格式：直接放 `styles/my-style.txt`，`id` 就是文件名。  
旧格式没有视频头部/音效元数据，视频仍用内置武侠头部——**新风格建议用目录格式**。

---

## 2. 目录结构

```
styles/my-style/
  style.toml     # 元数据（必填）
  style.txt      # 视觉底座正文（必填）
  README.md      # 可选：说明、示例、禁用词
```

`_` 开头的目录（如 `_template`）不会被 `h3 styles list` 收录。

---

## 3. `style.toml` 字段

```toml
id = "my-style"                 # 必填：小写 slug，与目录名一致
title = "我的风格"               # 必填：人读名称
description = "一句话说明"       # Web 下拉框展示
version = "1"                   # 改正文/元数据时升版本（人读）
prompt_file = "style.txt"       # 默认就是 style.txt
anamorphic = true               # 是否追加 "Anamorphic 2.35:1..." 
aspect = 2.35                   # 可选：成片目标画幅（Phase 3 生效）
target_lufs = -20.0             # 可选：成片目标响度（Phase 3 生效）

video_header = "Live-action 1940s American film noir on 35mm black-and-white negative film."
default_sound = "rain on wet asphalt, distant traffic, a low empty room tone"

[[sound_rules]]
keys = ["雨", "rain"]
phrase = "rain drumming on the roof and dripping from the eaves"

[[sound_rules]]
keys = ["街", "street", "city"]
phrase = "wet asphalt hiss and distant traffic"
```

### 字段说明

| 字段 | 作用 | 不填时 |
| --- | --- | --- |
| `video_header` | 视频提示词第一行（影片质感/年代/介质） | 内置武侠头部 |
| `default_sound` | 音效关键词都没命中时的兜底 | 内置武侠兜底 |
| `sound_rules` | 场景关键词 → 音效短语，命中即累加 | 内置武侠规则 |
| `anamorphic` | 图片提示词是否追加宽银幕声明 | `true` |
| `aspect` / `target_lufs` | 成片画幅/响度 | 全局默认 2.35 / -20 |

---

## 4. `style.txt` 怎么写

### 4.1 逐字复用

风格包正文必须**整段逐字复用**：

- 不要在运行时改写、拼接、翻译；
- 同一批产物（资产、分镜、视频）指向同一份 `style.txt`；
- 改风格 = 改这一个文件 + 升 `version`，然后在 `style.toml` 里同步。

### 4.2 只写“风格”，不写“内容”

推荐：

```
Visual style: a genuine frame from a 1940s American film noir, shot on 35mm
black-and-white negative, high-contrast chiaroscuro lighting, hard key light
through venetian blinds, deep shadows, wet asphalt reflections, cigarette smoke
in the air, visible silver grain, slight halation, low-key composition with
generous negative space.
```

不要写：

```
一个穿风衣的侦探在雨夜街头点烟，背后有霓虹灯……
```

后者是**内容提示词**，应该放在 `h3 clip` 的 core / `ProjectShot.core` 里。风格包写死人物/场景，会让所有题材都长成同一部片。

### 4.3 否定词规则

- **风格段**可以写风格排除，例如 `no CGI`、`not anime`、`no digital glow`——这是风格约束；
- **场景描述**（用户输入/项目 `core`）**绝不写** `no people` / `without rain` 这类否定词；
  H3-Image 没有负向通道，否定词会正向激活对应概念（详见 docs/04）。
- 需要“空镜”时，不要写 `no people`；用 `styles/no-figures-*.txt` 这类去掉了人物激活器的底座，并在场景里只写环境。

### 4.4 长度

风格正文会拼进每一张图/每一段视频的提示词：

- 建议 80–160 个英文词；
- 不要把“构图/镜头/人物/材质/光线/胶片”全部堆满；只写这个风格**区别于其他风格**的部分；
- 视频头部单独一条，不要重复正文。

---

## 5. 音效规则

`sound_rules` 是确定性的关键词映射，不调用 LLM：

- 中文、英文都认；
- 命中即累加，按 TOML 顺序；
- 同一 phrase 自动去重；
- 一个都没命中时用 `default_sound`。

示例：

```toml
[[sound_rules]]
keys = ["雨", "rain", "storm"]
phrase = "rain hammering the window and water running down the gutter"

[[sound_rules]]
keys = ["枪", "gun", "shot"]
phrase = "a single sharp pistol crack with a long street echo"
```

注意：**风格包只提供“可选音效词汇”**；具体某镜要什么声音，仍应在 `ProjectShot.sound` / `h3 clip --sound` 里写清楚。显式值优先于风格包。

---

## 6. 视频头部

`video_header` 决定视频提示词第一行的“影片身份”，例如：

- 武侠：`Live-action 1970s King Hu wuxia film on 35mm Eastmancolor film.`
- 黑色：`Live-action 1940s American film noir on 35mm black-and-white negative film.`
- 赛博：`Live-action 1982 analog science-fiction film on 35mm anamorphic film.`

它应该和 `style.txt` 的介质/年代一致。**不要**让赛博项目继续用武侠头部——这是 Phase 1 要修的已知问题。

---

## 7. 命名与版权

- `id` 用小写 slug：`noir-1940s`、`neon-noir-1982`、`period-wuxia-35mm`；
- 避免直接拿电影名/导演名当 id 或标题；可以写“灵感来源”，但正文用描述性语言；
- 风格包是提示词资产，分发前确认没有直接复制他人的受版权保护文本。

---

## 8. 校验与预览

```powershell
python -m h3 styles list
python -m h3 styles show my-style
python -m h3 styles check

# 图片/视频提示词预览（不提交）
python -m h3 clip "雨夜街头，风衣男人点烟" --style my-style --dry-run
```

`--dry-run` 会打印：

- 首帧图提示词（core + anamorphic + style.txt）；
- 视频提示词（`video_header` + 场景 + 音效三段式）。

确认视频第一行是你要的风格，而不是武侠。

---

## 9. 旧格式迁移

旧文件 `styles/my-style.txt` 仍然可用：

- id = 文件名；
- 正文 = 文件内容；
- 没有 `video_header` / `sound_rules`（沿用内置武侠）。

如果要给旧风格加视频头部/音效，建议迁移成目录：

```
styles/my-style/
  style.toml
  style.txt   # 把原 .txt 内容原样移过来
```

迁移后旧命令 `--style my-style` 不变。

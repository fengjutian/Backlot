# MiniMax H3 + H3-Image 本地短片流水线

> 用**单张 8GB 显卡**在本地跑通「参考图 → 分镜图 → 带原生音效的视频 → 20 秒成片」的完整工程化实现。

本仓库复刻自 [hiwise/comfyui](https://github.com/hiwise/comfyui/tree/main/minimax-h3%26h3-image) 的
《空山剑影》工作流，并在其之上补齐了上游**没有公开**的部分：

| 上游提供了 | 本仓库补齐 |
| --- | --- |
| 2 份 ComfyUI UI 工作流 | **API 版的自动化工具链**（`h3` 命令行） |
| 2 篇创作方案文档 | **A1–A5 / S01–S10 全部提示词成稿**（上游只有摘要） |
| 部署要点概述 | **逐节点 API 键名速查**（直接摘自 ComfyUI v0.45.0 源码） |
| 3 条实战踩坑记录 | **扩展排错手册** + 11 项自动回归测试 |

---

## 快速开始

```powershell
# ① 装 ComfyUI（复用系统已装的 torch，省 2.5GB 磁盘）
powershell -ExecutionPolicy Bypass -File scripts\setup_comfyui.ps1 `
    -ComfyRoot C:\ComfyUI -ModelsRoot D:\ComfyUI-models -ReuseSystemTorch

# ② 下模型（约 45.84 GiB，自动挑源 + 校验 sha256）
powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -ComfyRoot C:\ComfyUI

# ③ 体检
python -m h3 doctor --comfy-root C:\ComfyUI

# ④ 起 ComfyUI（8GB 显存专用参数）
C:\ComfyUI\venv\Scripts\python.exe C:\ComfyUI\main.py `
    --preview-method none --use-split-cross-attention --reserve-vram 1.5

# ⑤ 跑流水线
python -m h3 gen assets     # 5 张资产底图
python -m h3 gen shots      # 10 张分镜图
python -m h3 gen video      # 10 段带音效视频
python -m h3 assemble       # 20.04s 成片
```

> 本机（RTX 4060 8GB / **16GB 内存**）建议把 ⑤ 拆成两次跑，中间重启 ComfyUI。
> 详见 [docs/05 本机适配报告](docs/05_本机适配报告.md)。

---

## 目录结构

```
minimax-h3/
├── README.md                       本文件
├── docs/
│   ├── 01_部署指南.md               ComfyUI 0.45+ / 模型清单 / 虚拟内存 / ffmpeg
│   ├── 02_工作流与参数速查.md        逐节点说明 + API 键名对照表 + 完整 API 图
│   ├── 03_创作方案与提示词全表.md     A1–A5 / S01–S10 全部提示词成稿
│   ├── 04_踩坑与排错手册.md          实战坑 + 扩展排错 + 出片自检清单
│   ├── 05_本机适配报告.md            本机硬件实测与落地顺序
│   ├── 06_命令行自动化参考.md         h3 工具完整用法
│   └── upstream/                    上游原始文档（剧本与视听设计、提示词全表）
├── workflows/                      上游 3 份 ComfyUI UI 工作流（可直接拖进浏览器）
├── h3/                             流水线工具（纯标准库，零第三方依赖）
│   ├── config.py                   路径与模型注册表（含精确字节数 / sha256）
│   ├── prompts.py                  风格底座与提示词拼装
│   ├── plan.py                     制片计划：资产表 / 分镜表 / 时轴（唯一事实来源）
│   ├── graphs.py                   ComfyUI API 图构建器 + 校验器
│   ├── client.py                   ComfyUI HTTP 客户端
│   ├── runner.py                   批量调度（断点续跑、串行、计时）
│   ├── assemble.py                 ffmpeg 裁剪 / 拼接 / 淡入淡出
│   ├── doctor.py                   环境体检
│   └── cli.py                      命令行入口
├── scripts/                        setup / download_models / run_h3 / run_pipeline / sync_docs_prompts
└── tests/                          140 项 pytest 回归测试
```

---

## 这条流水线在做什么

```
       5 张资产底图                       10 张分镜图                      10 段视频
  ┌───────────────────┐            ┌───────────────────┐          ┌───────────────────┐
  │ A1 凌霜定妆照 ★    │──┐         │ S01 极远景   无参考 │          │ S01 73帧 3.0s 有声 │
  │ A2 四视图    ←A1   │  │         │ S02 双参考   A1+A5 │          │ S02 73帧 3.0s 有声 │
  │ A3 核心道具表      │  ├──►      │ S03 单参考   A1    │          │ ...                │
  │ A4 东厂番子        │  │         │ S04 单参考   A4    │          │ S09 73帧 3.0s 有声 │
  │ A5 雾中竹林        │──┘         │ S08 双参考   A1+A4 │          └─────────┬─────────┘
  └───────────────────┘            └───────────────────┘                    │
         字符级一致性的锚点          按场景复杂度挂 0/1/2 张参考图                 │
                                                                            ▼
                                                            ffmpeg 裁剪→拼接→黑场淡入淡出
                                                                            │
                                                                            ▼
                                                              《空山剑影》20.04s / 2.35:1
```

**核心原则**：别让视频模型凭空猜主角和背景长什么样，全部交给前面的参考图锁死。
参考图分配是全流程最省时间的杠杆——极远景不挂图、单人镜只挂 A1、群战才挂双图，
上游实测这一项就省下约 6 分钟。

---

## 关键设计决策

**关掉提示词扩写（PE）分支。**
上游 UI 工作流里 `TextGenerateV2` 会额外加载 `qwen3.5_9b_w4a8_gptq`（6.84 GiB）。
本仓库直接提供提示词成稿，整条 PE 分支不进 API 图，省下磁盘、显存和一次加载。

**手写 API 图，不做 UI→API 转换。**
上游的 UI 工作流混着 PE 分支、`ImageCompare` 调试节点和一个 Taxi 示例图。
手写 API 图更可控，而且每个输入键名都能对着 ComfyUI v0.45.0 源码逐个核对
（`images.image_1` 带点号、`shift_video` 不叫 `shift`、`RandomNoise` 用 `noise_seed`——
这几个键名写错一个，ComfyUI 就会直接拒绝整张图）。

**串行 + 断点续跑。**
8GB 显存上生图模型和视频模型不能同时驻留，任何时候只提交一个 prompt。
默认跳过已存在的产物，中途挂了重跑同一条命令即可接着走。

**裁剪时重编码，不用 `-c copy`。**
`-c copy` 配合 `-t` 只能在关键帧处断开，会丢首帧并造成音画不同步。

---

## 文档索引

| 文档 | 什么时候看 |
| --- | --- |
| [01 部署指南](docs/01_部署指南.md) | 装环境、下模型、配虚拟内存 |
| [02 工作流与参数速查](docs/02_工作流与参数速查.md) | 改参数、接 API、核对节点键名 |
| [03 创作方案与提示词全表](docs/03_创作方案与提示词全表.md) | 改剧情、换提示词、查时轴 |
| [04 踩坑与排错手册](docs/04_踩坑与排错手册.md) | 出图不对、OOM、闪退、乱码 |
| [05 本机适配报告](docs/05_本机适配报告.md) | 本机怎么装、内存够不够、多久能跑完 |
| [06 命令行自动化参考](docs/06_命令行自动化参考.md) | 用 `h3` 跑流水线 |
| [upstream/00 剧本与视听设计](docs/upstream/00_剧本与视听设计_空山剑影.md) | 胡金铨美学拆解 + 20 秒卡秒剧本 |
| [upstream/01 人物与分镜提示词全表](docs/upstream/01_人物与分镜提示词全表.md) | 上游原始提示词表 |

---

## 开发

```powershell
python -m pytest tests -q     # 120 项测试
```

测试覆盖：时轴连续性、17k+5 帧数网格、32 倍数与 ~4.2MP 分辨率约束、
参考图依赖关系、**提示词否定词回归**（守住「无 CFG 模型不写 `no XXX`」这条铁律）、
API 图键名与非法参数拦截、ffmpeg 命令拼装、CLI 端到端。

---

## 许可与来源

- 文档与工作流改编自 [hiwise/comfyui](https://github.com/hiwise/comfyui) 的 `minimax-h3&h3-image` 资料包。
- 模型来自 [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3)、
  [Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image)、
  以及社区仓库 [berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8](https://huggingface.co/berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8)（⚠️ 非官方，见 [docs/01 §3.4](docs/01_部署指南.md)）。
- 模型权重遵循各自的社区许可协议，本仓库不重新分发任何权重。

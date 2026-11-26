# ONE HIT · SS26 造型手册（15s / 16:9）

本目录是《ONE HIT》的本地交付副本（成片 28.8 MB，可随时从 `work/film/` 重新同步）。

| 文件 | 说明 |
| --- | --- |
| `ONE_HIT_SS26_15s_1080p.mp4` | 成片：15.000s / 1920×1080 / 24fps / AAC 48kHz / -16.02 LUFS |
| `ONE_HIT_海报帧.png` | 开场海报帧（ONE HIT 在人物身后） |
| `ONE_HIT_尾帧.png` | 收尾主视觉（抱臂 + 字标） |

- 复盘与教训：[`docs/11_项目实录_ONE_HIT.md`](../../docs/11_项目实录_ONE_HIT.md)
- 提示词全表：[`docs/12_ONE_HIT_提示词全表.md`](../../docs/12_ONE_HIT_提示词全表.md)
- 复现：`python -m h3 project assets fashion-lookbook` →
  `python scripts/fashion_lookbook_shots.py --video-res 1280x736` →
  `python scripts/fashion_lookbook_audio.py` →
  `python scripts/assemble_fashion_lookbook.py`

# 案例海报帧

README 顶部「[案例](../../README.md#案例四部成片)」区用的四张缩略图。

原图都在本机交付目录 `work/film/`（2–4 MB 的 PNG，`work/` 整个目录不入库），
这里是从原图压出来的 1200 px 宽 JPEG，只有这张压过的图进仓库——不然一张海报帧
就够把仓库撑大一倍。成片 mp4 一律不入库，`work/film/` 里跑一遍就有。

| 文件 | 原图（`work/film/`） | 原始尺寸 | 对应成片 |
| --- | --- | --- | --- |
| `kongshan.jpg` | `成片10镜缩略图.png` | 1204×1280 | 《空山剑影》20.000s |
| `tang-palace.jpg` | `大明宫词_海报帧.png` | 2560×1440 | 《大明宫词》15.000s |
| `tokyo-rain.jpg` | `雨夜东京_海报帧.png` | 1920×1080 | 《雨夜东京》20.000s |
| `one-hit.jpg` | `ONE_HIT_海报帧.png` | 1920×1080 | 《ONE HIT》15.000s |

## 重新生成

```powershell
pip install -e ".[qa]"                    # 只为了 Pillow
python scripts/make_case_thumbnails.py    # 默认 1200 px / JPEG q88
```

换更清晰的版本：`python scripts/make_case_thumbnails.py --width 1600`。
缺哪张原图就跳过哪张并提示，不会整个脚本失败——换台机器 checkout 时
`work/` 是空的，这是正常的。

> 换海报帧的话记得同时改这张表，以及 README 里的 `<img src="docs/cases/…">`。

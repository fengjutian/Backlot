"""按项目保存「选中的 seed」，避免 seed_bump / A/B 的成果下次被重算。

`--seed-bump 101` 只在当次命令生效；如果全量跑再按 `derive_seed(core)` 算，
就会认为这一镜参数变了。单镜 A/B 的 `--apply` 也同理。

所以把选中的 seed 落到 ``work/clip/<项目名>.seeds.json``：

```json
{"S09": 71178}
```

runner / recipe 都优先读这个覆盖，再退回 ``shot.seed`` / ``derive_seed(core)``。
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import Settings


def seeds_path(settings: Settings, project_name: str) -> Path:
    return settings.clips_dir / f"{project_name}.seeds.json"


def load_seeds(settings: Settings, project_name: str) -> dict[str, int]:
    path = seeds_path(settings, project_name)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in data.items():
        if isinstance(key, str) and isinstance(value, int):
            out[key] = value
    return out


def set_seed(settings: Settings, project_name: str, shot_id: str, seed: int) -> Path:
    data = load_seeds(settings, project_name)
    data[shot_id] = int(seed)
    path = seeds_path(settings, project_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def get_seed(settings: Settings, project_name: str, shot_id: str) -> int | None:
    return load_seeds(settings, project_name).get(shot_id)

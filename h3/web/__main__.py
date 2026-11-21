"""``python -m h3.web`` —— 起输入页。

    python -m h3.web --port 8080

默认只绑 127.0.0.1：这个服务能直接把显卡跑满，
不应该暴露到公网上。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m h3.web",
        description="启动 H3 短片生成输入页（FastAPI + uvicorn）。",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本地")
    parser.add_argument("--port", type=int, default=8080, help="端口，默认 8080")
    parser.add_argument("--comfy-root", default=r"C:\ComfyUI", help="ComfyUI 目录")
    parser.add_argument("--server", default="http://127.0.0.1:8188", help="ComfyUI 地址")
    parser.add_argument("--work-dir", default=None, help="产物目录，默认 <仓库>/work")
    parser.add_argument("--reload", action="store_true", help="改代码自动重启（开发用）")
    args = parser.parse_args(argv)

    try:
        import uvicorn
    except ImportError:
        print(
            "缺少 uvicorn。装一下：\n"
            "    pip install fastapi uvicorn python-multipart\n"
            "（python-multipart 是参考图上传用的）",
            file=sys.stderr,
        )
        return 1

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from h3 import console
    from h3.config import Settings
    from h3.web.app import create_app

    # 和 ``python -m h3`` 用同一套编码策略：中文 Windows 的 GBK 控制台
    # 不能硬写 UTF-8，重定向到管道时也要和主程序一致。
    console.configure_stdio()

    work_dir = Path(args.work_dir) if args.work_dir else Path(__file__).resolve().parents[2] / "work"
    settings = Settings(
        comfy_root=Path(args.comfy_root),
        server=args.server,
        work_dir=work_dir,
    )
    app = create_app(settings)

    print(f"输入页: http://{args.host}:{args.port}")
    print(f"ComfyUI: {args.server}")
    print(f"产物目录: {settings.work_dir}")

    if args.reload:
        uvicorn.run(
            "h3.web.app:create_app",
            host=args.host,
            port=args.port,
            reload=True,
            factory=True,
        )
    else:
        uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

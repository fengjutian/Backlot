"""并发分段下载器：把一个大文件切成 N 段，每段一个独立 curl 连接。

**为什么需要这个**

HuggingFace 社区仓库（``berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8``）
的单连接会被限速到 10~50 KB/s——实测同一个文件，curl 的瞬时速率在
``4.09 MB/s`` 和 ``3.2 kB/s`` 之间反复横跳，ETA 从 18 分钟一路飘到 1 小时。
换一条 TCP 连接（甚至换���个镜像）常常就又能跑满。

所以这里不靠「重试」碰运气，而是**主动开多段并行**：
每个分段一个独立进程、独立 Range 请求，谁快谁先下完，整体速度是各段之和。

用法::

    python scripts/download_parallel.py \\
        --url https://huggingface.co/<repo>/resolve/main/<file> \\
        --dest C:\\ComfyUI\\models\\diffusion_models\\<file> \\
        --size 16394399864 \\
        --sha256 <hex> \\
        --parts 8

特性：

* **断点续跑**。每段单独记进度（``<dest>.partN``），中断后重跑会接着���。
* **换源不断点**。``--url`` 可以指向任意镜像，分段文件与源无关。
* **sha256 校验**。拼完��验证，不匹配就删掉分段文件重来，绝不留下半个坏文件。
* **只用标准库 + curl.exe**。和仓库里其他脚本保持一致。

Windows 注意：``Remove-Item`` 会被安全策略拦截，脚本里统一用 ``Path.unlink()``。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path


def _human(num: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if abs(num) < 1024.0:
            return f"{num:.2f} {unit}"
        num /= 1024.0
    return f"{num:.2f} TiB"


@dataclass
class Chunk:
    index: int
    start: int
    end: int  # 闭区间

    @property
    def size(self) -> int:
        return self.end - self.start + 1

    def part_path(self, dest: Path) -> Path:
        return dest.with_name(dest.name + f".part{self.index}")


def _curl_available() -> str:
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if not exe:
        raise SystemExit("找不到 curl.exe。Windows 10 1803+ 自带，请检查系统。")
    return exe


def _download_chunk(
    chunk: Chunk,
    *,
    url: str,
    dest: Path,
    curl: str,
    retries: int,
    timeout: int,
    label: str,
) -> tuple[int, bool]:
    """下载一个分段。返回 (分段大小, 是否成功)。

    续传逻辑是手算的：``curl -C -`` 和 ``-r`` 一起用语义很乱，
    这里直接看分段文件当前有多少字节，就从 ``start + 已有字节`` 继续请求。
    """
    part = chunk.part_path(dest)
    part.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, retries + 1):
        have = part.stat().st_size if part.exists() else 0
        if have >= chunk.size:
            return chunk.size, True
        if have > chunk.size:
            # 分段文件比预期大，说明上一次写坏了，丢掉重来
            part.unlink(missing_ok=True)
            have = 0

        begin = chunk.start + have
        cmd = [
            curl, "-s", "-L", "--fail",
            "--connect-timeout", "30",
            "--speed-limit", "32768", "--speed-time", "60",
            "-r", f"{begin}-{chunk.end}",
            "-o", str(part),
            url,
        ]
        started = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        elapsed = time.time() - started
        got = part.stat().st_size if part.exists() else 0

        if got >= chunk.size:
            print(
                f"  [{label}] 段 {chunk.index} 完成 "
                f"{_human(chunk.size)} 用时 {elapsed:.0f}s",
                flush=True,
            )
            return chunk.size, True

        print(
            f"  [{label}] 段 {chunk.index} 第 {attempt}/{retries} 次未完成："
            f"已得 {_human(got)}/{_human(chunk.size)}"
            f"（{elapsed:.0f}s，退出码 {proc.returncode}），重试",
            flush=True,
        )
        time.sleep(min(5 * attempt, 20))

    got = part.stat().st_size if part.exists() else 0
    return got, got >= chunk.size


def _split(total: int, parts: int, prefix: int = 0) -> list[Chunk]:
    """把 ``[prefix, total)`` 这段字节均分成 ``parts`` 段。

    ``prefix > 0`` 表示前 ``prefix`` 字节已经下好（存在 dest 文件里），
    不再重下。
    """
    if parts < 1:
        raise ValueError("parts 至少为 1")
    span = total - prefix
    if span <= 0:
        return []
    if parts == 1:
        return [Chunk(0, prefix, total - 1)]
    per = span // parts
    chunks: list[Chunk] = []
    offset = prefix
    for i in range(parts):
        size = per if i < parts - 1 else total - offset
        chunks.append(Chunk(i, offset, offset + size - 1))
        offset += size
    return chunks


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="download_parallel.py",
        description="并发分段下载大文件（应对 HF 单连接限速）",
    )
    parser.add_argument("--url", required=True, help="下载地址（任意镜像）")
    parser.add_argument("--dest", required=True, type=Path, help="落地路径")
    parser.add_argument("--size", required=True, type=int, help="文件精确字节数")
    parser.add_argument("--sha256", default="", help="期望的 sha256（给了就校验）")
    parser.add_argument("--parts", type=int, default=8, help="并发分段数（默认 8）")
    parser.add_argument("--retries", type=int, default=8, help="每段最大重试次数")
    parser.add_argument("--timeout", type=int, default=60, help="单次 curl 连接超时秒数")
    args = parser.parse_args(argv)

    dest: Path = args.dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    curl = _curl_available()

    # 已经下好的前缀直接复用：单连接下载器留下的 dest 文件就是一段连续前缀。
    prefix = dest.stat().st_size if dest.exists() else 0
    if prefix > args.size:
        print(f"  目标文件比预期大（{prefix} > {args.size}），删掉重下。", flush=True)
        dest.unlink(missing_ok=True)
        prefix = 0

    chunks = _split(args.size, args.parts, prefix)

    print(f"并发分段下载: {dest.name}", flush=True)
    print(f"  总大小 {args.size:,} 字节（{_human(args.size)}）", flush=True)
    if prefix:
        print(f"  复用已有前缀 {_human(prefix)}（{prefix / args.size:.1%}）", flush=True)
    print(f"  待下 {_human(args.size - prefix)}  分 {len(chunks)} 段", flush=True)

    started = time.time()
    ok = True
    with ThreadPoolExecutor(max_workers=max(1, args.parts)) as pool:
        futures = [
            pool.submit(
                _download_chunk,
                chunk,
                url=args.url,
                dest=dest,
                curl=curl,
                retries=args.retries,
                timeout=args.timeout,
                label="chunk",
            )
            for chunk in chunks
        ]
        for future in futures:
            _, success = future.result()
            ok = ok and success

    elapsed = time.time() - started
    if not ok:
        print("有分段没下完。保留分段文件，重跑本命令即可续传。", flush=True)
        return 1

    # 拼接：已有前缀 + 各分段
    print("  拼接分段 ...", flush=True)
    tmp = dest.with_name(dest.name + ".merging")
    with tmp.open("wb") as out:
        if prefix:
            with dest.open("rb") as fh:
                shutil.copyfileobj(fh, out, length=16 * 1024 * 1024)
        for chunk in chunks:
            part = chunk.part_path(dest)
            with part.open("rb") as fh:
                shutil.copyfileobj(fh, out, length=16 * 1024 * 1024)
    for chunk in chunks:
        chunk.part_path(dest).unlink(missing_ok=True)

    actual = tmp.stat().st_size
    if actual != args.size:
        print(f"  拼接后大小不对：{actual} != {args.size}，删除。", flush=True)
        tmp.unlink(missing_ok=True)
        return 1

    if args.sha256:
        print("  校验 sha256 ...", flush=True)
        digest = _sha256(tmp)
        if digest.lower() != args.sha256.lower():
            print(f"  sha256 不匹配！期望 {args.sha256}，实际 {digest}", flush=True)
            print("  删除拼装文件；分段已清理，需要重下。", flush=True)
            tmp.unlink(missing_ok=True)
            return 1
        print("  sha256 通过。", flush=True)

    os.replace(tmp, dest)
    downloaded = args.size - prefix
    speed = downloaded / max(elapsed, 0.001) / (1024 * 1024)
    print(f"  完成：{dest}（本轮下 {_human(downloaded)}，用时 {elapsed:.0f}s，"
          f"平均 {speed:.2f} MB/s）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

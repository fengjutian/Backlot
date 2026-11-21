"""ComfyUI HTTP API 客户端（纯标准库实现）。

刻意不引入 requests / websocket 等依赖：这套工具的唯一硬前提是
「系统里有一个能跑 ComfyUI 的 Python」，多一个依赖就多一个装不上的理由。

用到的接口：

===========================  ==========================================
``POST /upload/image``       上传参考图（multipart/form-data）
``POST /prompt``             提交 API 图，返回 prompt_id
``GET  /history/{id}``       查询执行结果
``GET  /view``               下载产物（图片 / 视频）
``GET  /system_stats``       读显存占用
``GET  /object_info``        读节点定义（校验 API 图用）
===========================  ==========================================
"""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping


class ComfyError(RuntimeError):
    """ComfyUI 返回了错误，或连接失败。"""


# --------------------------------------------------------------------------
# 图片尺寸读取（纯标准库，不引 PIL）
# --------------------------------------------------------------------------


def image_size(path: Path | str) -> tuple[int, int]:
    """读出图片的像素尺寸 ``(宽, 高)``。

    只支持 PNG 与 JPEG——这两样覆盖了 ComfyUI 的全部产物，且都能用标准库解析。
    解析不出来就抛 :class:`ComfyError`。
    """
    src = Path(path)
    try:
        head = src.read_bytes()[:64]
    except OSError as exc:
        raise ComfyError(f"读不了 {src}: {exc}") from exc

    if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
        width = int.from_bytes(head[16:20], "big")
        height = int.from_bytes(head[20:24], "big")
        return width, height

    if head[:2] == b"\xff\xd8":
        return _jpeg_size(src)

    raise ComfyError(f"认不出 {src.name} 的格式（只支持 PNG / JPEG）")


def _jpeg_size(src: Path) -> tuple[int, int]:
    """扫 JPEG 的 SOFn 标记取尺寸。"""
    data = src.read_bytes()
    index = 2
    end = len(data)
    while index + 9 < end:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        seg_len = int.from_bytes(data[index + 2:index + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height = int.from_bytes(data[index + 5:index + 7], "big")
            width = int.from_bytes(data[index + 7:index + 9], "big")
            return width, height
        index += 2 + seg_len
    raise ComfyError(f"扫不出 {src.name} 的 JPEG 尺寸")


class ComfyClient:
    """ComfyUI 的薄客户端。"""

    def __init__(self, server: str = "http://127.0.0.1:8188", timeout: float = 120.0) -> None:
        self.server = server.rstrip("/")
        self.timeout = timeout
        self.client_id = str(uuid.uuid4())
        #: ``class_type -> /object_info/<class>`` 的缓存。
        #: 一张图通常 8~17 个节点，一次跑批里反复提交的是同一批节点定义，
        #: 每张图都重新拉一遍纯属浪费（还不小）。
        self._schema_cache: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # 底层
    # ------------------------------------------------------------------

    def _url(self, path: str) -> str:
        return f"{self.server}/{path.lstrip('/')}"

    def _get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        url = self._url(path)
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise ComfyError(f"GET {url} -> HTTP {exc.code}: {body[:500]}") from exc
        except Exception as exc:  # noqa: BLE001 - 网络异常统一转成 ComfyError
            raise ComfyError(f"GET {url} 失败: {exc}") from exc

    def _post_json(self, path: str, payload: Any) -> Any:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._url(path),
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise ComfyError(f"POST {path} -> HTTP {exc.code}: {body[:800]}") from exc
        except Exception as exc:  # noqa: BLE001
            raise ComfyError(f"POST {path} 失败: {exc}") from exc

    # ------------------------------------------------------------------
    # 接口
    # ------------------------------------------------------------------

    def ping(self) -> bool:
        """服务是否在线。"""
        try:
            self._get_json("/system_stats")
            return True
        except ComfyError:
            return False

    def system_stats(self) -> dict[str, Any]:
        return self._get_json("/system_stats")

    def device_info(self) -> list[dict[str, Any]]:
        """返回 GPU 列表，含显存总量/空闲（字节）。"""
        stats = self.system_stats()
        return stats.get("devices", [])

    def vram_snapshot(self, stats: Mapping[str, Any] | None = None) -> tuple[int, int]:
        """返回 ``(已用, 总量)`` 字节；取不到就返回 (0, 0)。

        :param stats: 已经取到的 ``/system_stats`` 结果。传进来就不再多打一次
            请求——健康检查每 5 秒一次，一次一请求和一次两请求差一倍。
        """
        try:
            devices = (stats if stats is not None else self.system_stats()).get("devices", [])
        except ComfyError:
            return (0, 0)
        for dev in devices:
            total = dev.get("vram_total") or 0
            free = dev.get("vram_free") or 0
            if total:
                return (int(total) - int(free), int(total))
        return (0, 0)

    def object_info(self, class_type: str | None = None) -> dict[str, Any]:
        """节点定义。``class_type`` 为空时返回全部节点（很大）。"""
        path = f"/object_info/{class_type}" if class_type else "/object_info"
        return self._get_json(path)

    def node_schema(self, class_type: str) -> dict[str, Any]:
        """单个节点的定义（带缓存）。

        ComfyUI 的 ``/object_info/<class>`` 返回 ``{class: spec}``（也可能直接是
        ``spec``，不同版本略有差异），这里统一取成 ``spec``。
        """
        if class_type not in self._schema_cache:
            payload = self._get_json(f"/object_info/{class_type}")
            spec: Any = {}
            if isinstance(payload, dict):
                spec = payload.get(class_type, payload)
            self._schema_cache[class_type] = spec if isinstance(spec, dict) else {}
        return self._schema_cache[class_type]

    def graph_problems(self, graph: Mapping[str, Any]) -> list[str]:
        """用 ``/object_info`` 校验一张 API 图，返回问题列表（空 = 通过）。

        只拉图里实际用到的 class，并按 class 缓存——一次跑批里
        反复提交的是同一批节点定义。
        """
        from . import graphs

        schemas: dict[str, dict[str, Any]] = {}
        for node in graph.values():
            class_type = node.get("class_type")
            if isinstance(class_type, str) and class_type not in schemas:
                schemas[class_type] = self.node_schema(class_type)
        return graphs.validate_graph(graph, schemas)

    def upload_image(self, path: Path | str, subfolder: str = "", overwrite: bool = True) -> str:
        """上传一张图到 ComfyUI 的 ``input/``，返回可用于 ``LoadImage`` 的文件名。

        ComfyUI 侧的引用名格式是 ``<subfolder>/<filename>``（subfolder 为空时就是文件名）。
        """
        src = Path(path)
        if not src.is_file():
            raise ComfyError(f"参考图不存在: {src}")

        filename = src.name
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        boundary = f"----h3{uuid.uuid4().hex}"

        parts: list[bytes] = []
        for key, value in (
            ("overwrite", "true" if overwrite else "false"),
            ("subfolder", subfolder),
            ("type", "input"),
        ):
            parts.append(f"--{boundary}\r\n".encode())
            parts.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode())
            parts.append(f"{value}\r\n".encode())
        parts.append(f"--{boundary}\r\n".encode())
        parts.append(
            f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'.encode()
        )
        parts.append(f"Content-Type: {content_type}\r\n\r\n".encode())
        parts.append(src.read_bytes())
        parts.append(f"\r\n--{boundary}--\r\n".encode())

        body = b"".join(parts)
        req = urllib.request.Request(
            self._url("/upload/image"),
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise ComfyError(f"上传 {src.name} 失败: HTTP {exc.code} {detail[:300]}") from exc
        except Exception as exc:  # noqa: BLE001
            raise ComfyError(f"上传 {src.name} 失败: {exc}") from exc

        name = payload.get("name") or filename
        sub = payload.get("subfolder") or subfolder
        return f"{sub}/{name}" if sub else name

    def queue_prompt(self, graph: Mapping[str, Any], *, validate: bool = True) -> str:
        """提交 API 图，返回 prompt_id。

        :param validate: 提交前用 ``/object_info`` 逐节点核对键名（默认开）。
            这是**本地拦截**：ComfyUI 升级导致节点键名/枚举漂移时，
            错误会在这里被说清楚，而不是变成一句 ``node_errors: {...}``。
            关掉只用于排障。
        """
        if validate:
            problems = self.graph_problems(graph)
            if problems:
                raise ComfyError(
                    "API 图没有通过本地校验（还没提交给 ComfyUI）：\n  - "
                    + "\n  - ".join(problems)
                    + "\n\n对着 `python -m h3 dump-graph` 的输出核对键名；"
                    "确认是 ComfyUI 版本漂移的话，先看 docs/02 的键名表。"
                )
        payload = {"prompt": dict(graph), "client_id": self.client_id}
        result = self._post_json("/prompt", payload)
        if "error" in result:
            detail = result.get("error", {})
            extra = result.get("node_errors", {})
            raise ComfyError(
                "ComfyUI 拒绝了这个 API 图:\n"
                f"  error: {json.dumps(detail, ensure_ascii=False)[:800]}\n"
                f"  node_errors: {json.dumps(extra, ensure_ascii=False)[:800]}"
            )
        prompt_id = result.get("prompt_id")
        if not prompt_id:
            raise ComfyError(f"提交后没有拿到 prompt_id: {json.dumps(result)[:300]}")
        return prompt_id

    def history(self, prompt_id: str) -> dict[str, Any]:
        return self._get_json(f"/history/{prompt_id}")

    # ------------------------------------------------------------------
    # 队列 / 显存 / 健康（公共面：别让调用方去摸 _get_json）
    # ------------------------------------------------------------------

    def queue(self) -> dict[str, Any]:
        """当前队列（``queue_running`` / ``queue_pending``）。"""
        return self._get_json("/queue")

    def delete_queue(self, prompt_ids: list[str]) -> Any:
        """从队列里删掉指定 prompt。"""
        return self._post_json("/queue", {"delete": prompt_ids})

    def free(self, *, timeout: float = 20.0) -> None:
        """让 ComfyUI 卸载模型、释放显存。

        ``POST /free`` 返回 200 + **空 body**，所以不能走
        :meth:`_post_json`（它强制解析 JSON，会抛 ``JSONDecodeError``）。
        """
        req = urllib.request.Request(
            self._url("/free"),
            data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()

    def health(self, *, timeout: float = 10.0) -> bool | None:
        """CUDA 上下文还活着吗。

        :return: ``True`` = 健康，``False`` = 明确 5xx，``None`` = 判断不了。
        """
        try:
            req = urllib.request.Request(self._url("/system_stats"))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status == 200
        except urllib.error.HTTPError as exc:
            return False if exc.code >= 500 else None
        except Exception:  # noqa: BLE001 - 网络抖动也归到「判断不了」
            return None


    def wait_for(
        self,
        prompt_id: str,
        *,
        poll: float = 2.0,
        timeout: float = 3600.0,
        on_progress: Callable[[float], None] | None = None,
    ) -> dict[str, Any]:
        """轮询等待执行结束，返回该 prompt 的 history 条目。

        **必须识别 ``execution_interrupted``**：用户取消、ComfyUI 重启、
        外部 ``/interrupt`` 都会留下这个事件，但不会带 ``execution_error``。
        以前只认 error，被中断的 prompt 会让调用方空转到 ``timeout``（默认
        一小时）——取消按钮看起来点了没反应，就是这个原因。

        :raises ComfyError: 超时、执行报错或被中断。
        """
        deadline = time.time() + timeout
        started = time.time()
        while time.time() < deadline:
            hist = self.history(prompt_id)
            entry = hist.get(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("completed"):
                    return entry
                for message in status.get("messages", []):
                    if not (isinstance(message, list) and len(message) == 2):
                        continue
                    event, detail = message
                    if event == "execution_error":
                        raise ComfyError(
                            "执行出错:\n"
                            f"  node: {detail.get('node_id')} type: {detail.get('node_type')}\n"
                            f"  exception: {detail.get('exception_type')}: {detail.get('exception_message')}"
                        )
                    if event == "execution_interrupted":
                        raise ComfyError("执行被中断（取消、ComfyUI 重启或外部 /interrupt）")
                if status.get("status_str") == "error":
                    raise ComfyError(
                        f"ComfyUI 执行失败（status={status.get('status_str')}）"
                    )
            if on_progress:
                on_progress(time.time() - started)
            time.sleep(poll)
        raise ComfyError(f"等待 {prompt_id} 超时（{timeout:.0f}s）")

    def download(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        """下载产物字节。"""
        params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
        url = self._url("/view") + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            raise ComfyError(f"下载产物 {filename} 失败: {exc}") from exc

    def collect_outputs(self, entry: Mapping[str, Any], dest_dir: Path) -> list[Path]:
        """把 history 条目里的产物落到 ``dest_dir``，返回落盘路径列表。"""
        dest_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        for _node_id, node_out in (entry.get("outputs") or {}).items():
            for kind in ("images", "gifs", "videos"):
                for item in node_out.get(kind, []) or []:
                    filename = item.get("filename")
                    if not filename:
                        continue
                    data = self.download(
                        filename,
                        item.get("subfolder", ""),
                        item.get("type", "output"),
                    )
                    suffix = Path(filename).suffix or ".bin"
                    target = dest_dir / f"{Path(filename).stem}{suffix}"
                    target.write_bytes(data)
                    saved.append(target)
        return saved

    def interrupt(self) -> None:
        """打断当前执行。"""
        try:
            self._post_json("/interrupt", {})
        except ComfyError:
            pass

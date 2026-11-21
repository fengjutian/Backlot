"""ComfyUI 客户端：**提交前**用 /object_info 校验 API 图。"""

from __future__ import annotations

import pytest

from h3.client import ComfyClient, ComfyError

SCHEMAS = {
    "UNETLoader": {
        "input": {"required": {"unet_name": ["COMBO", {"options": ["a.safetensors"]}]}},
    },
    "KSampler": {
        "input": {
            "required": {
                "model": ["MODEL"],
                "seed": ["INT", {}],
                "steps": ["INT", {}],
            }
        },
    },
}


@pytest.fixture()
def fake_client(monkeypatch):
    client = ComfyClient("http://example.invalid")
    calls: list[str] = []
    posts: list[tuple[str, dict]] = []

    def fake_get(path, params=None):
        class_type = path.rsplit("/", 1)[-1]
        calls.append(class_type)
        return {class_type: SCHEMAS[class_type]} if class_type in SCHEMAS else {}

    def fake_post(path, payload):
        posts.append((path, payload))
        return {"prompt_id": "p1"}

    monkeypatch.setattr(client, "_get_json", fake_get)
    monkeypatch.setattr(client, "_post_json", fake_post)
    return client, calls, posts


def _valid_graph():
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "a.safetensors"}},
        "2": {
            "class_type": "KSampler",
            "inputs": {"model": ["1", 0], "seed": 1, "steps": 8},
        },
    }


def test_valid_graph_is_submitted(fake_client):
    client, calls, posts = fake_client
    assert client.queue_prompt(_valid_graph()) == "p1"
    assert len(posts) == 1
    assert sorted(calls) == ["KSampler", "UNETLoader"]


def test_schema_is_cached_across_submissions(fake_client):
    client, calls, posts = fake_client
    client.queue_prompt(_valid_graph())
    client.queue_prompt(_valid_graph())
    # 第二次提交复用缓存，不该再打 /object_info
    assert sorted(calls) == ["KSampler", "UNETLoader"]
    assert len(posts) == 2


def test_unknown_input_is_blocked_before_submit(fake_client):
    client, _calls, posts = fake_client
    graph = _valid_graph()
    graph["2"]["inputs"]["seedX"] = 1
    with pytest.raises(ComfyError, match="本地校验"):
        client.queue_prompt(graph)
    assert posts == []


def test_unknown_node_class_is_blocked(fake_client):
    client, _calls, posts = fake_client
    graph = _valid_graph()
    graph["3"] = {"class_type": "NoSuchNode", "inputs": {}}
    with pytest.raises(ComfyError, match="未知 class_type"):
        client.queue_prompt(graph)
    assert posts == []


def test_dangling_link_is_blocked(fake_client):
    client, _calls, posts = fake_client
    graph = _valid_graph()
    graph["2"]["inputs"]["model"] = ["99", 0]
    with pytest.raises(ComfyError, match="不存在的节点"):
        client.queue_prompt(graph)
    assert posts == []


def test_validation_can_be_disabled_for_troubleshooting(fake_client):
    client, _calls, posts = fake_client
    graph = _valid_graph()
    graph["2"]["inputs"]["seedX"] = 1
    assert client.queue_prompt(graph, validate=False) == "p1"
    assert len(posts) == 1

def test_wait_for_raises_when_prompt_is_interrupted(monkeypatch):
    """被 /interrupt 打断时不能空转到超时——取消按钮依赖这条。"""
    client = ComfyClient("http://example.invalid")

    monkeypatch.setattr(
        client, "history",
        lambda pid: {pid: {"status": {
            "completed": False,
            "status_str": "error",
            "messages": [["execution_interrupted", {"prompt_id": pid}]],
        }}},
    )

    with pytest.raises(ComfyError, match="中断"):
        client.wait_for("p1", poll=0, timeout=1)


def test_wait_for_raises_on_error_status_without_messages(monkeypatch):
    client = ComfyClient("http://example.invalid")
    monkeypatch.setattr(
        client, "history",
        lambda pid: {pid: {"status": {
            "completed": False, "status_str": "error", "messages": [],
        }}},
    )

    with pytest.raises(ComfyError, match="执行失败"):
        client.wait_for("p1", poll=0, timeout=1)

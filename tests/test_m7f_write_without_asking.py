"""验证发给中控模型的可写分派规则和工具参数说明。"""

from test_m5a_serve import http
from test_m7c_orchestrator import answer, orchestrator, send, wait_idle


def test_write_confirmation_guidance_is_stable(http, git_repo, orchestrator):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    with orchestrator(answer(), answer()) as fake:
        send(http, url, "检查分派规则")
        wait_idle(http, url, 1)
        send(http, url, "再检查一次")
        assert wait_idle(http, url, 2)["error"] is None

    first, second = (request.body for request in fake.requests)
    system = first["messages"][0]
    assert system["role"] == "system"
    rules = system["content"]
    assert "以可写方式分派时，直接调用 delegate，不用先问用户能不能写。" in rules
    assert "需要确认的可写分派由 sebland 自动出确认卡片，等用户处理。" in rules
    assert "confirm_write 为 false 时，用户已允许它在会话工作目录直接写。" in rules
    assert "ask_user 只用来问需求里拿不准的地方。" in rules
    assert rules.encode("utf-8") == second["messages"][0]["content"].encode("utf-8")

    delegate = next(tool["function"] for tool in first["tools"] if tool["function"]["name"] == "delegate")
    access = delegate["parameters"]["properties"]["access"]
    assert access["description"] == "使用 write 时，sebland 会按 agent 的设置自动出确认卡片，不用先问用户。"

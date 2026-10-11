from app.copilot.controlled_edit import (
    deterministic_context_trim,
    is_meaningfully_shorter,
    requests_shortening,
    shortening_target,
    visible_length,
)


def test_shortening_request_and_budget():
    text = "设计 Agent 工作流，实现意图路由、结构化工具调用和职业事实检索。"

    assert requests_shortening("再短一点") is True
    assert requests_shortening("再短一些，但保留工具调用") is True
    assert requests_shortening("解释原因") is False
    assert shortening_target(text) < visible_length(text)


def test_formatting_only_change_is_not_meaningful_shortening():
    current = "- **设计 Agent 工作流并实现工具调用。**"
    candidate = "设计 Agent 工作流并实现工具调用。"

    assert visible_length(candidate) == visible_length(current)
    assert is_meaningfully_shorter(candidate, current) is False


def test_context_trim_only_removes_known_locator_label():
    current = "使用 Python 和 FastAPI 开发求职辅助平台。（CareerTrace）"

    result = deterministic_context_trim(
        current,
        removable_context_labels=["项目经历", "CareerTrace"],
    )

    assert result == "使用 Python 和 FastAPI 开发求职辅助平台。"
    assert is_meaningfully_shorter(result, current) is True


def test_context_trim_does_not_remove_unknown_parenthetical_fact():
    current = "实现混合检索（BM25 与向量召回）。"

    result = deterministic_context_trim(
        current,
        removable_context_labels=["CareerTrace"],
    )

    assert result is None

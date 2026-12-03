from types import SimpleNamespace

import pytest

from core.plan_safety import RenderedLesson, render_lessons_block, sanitize_lessons


def _raise_on_read(now):
    raise RuntimeError("unreadable evidence")


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"confidence": _raise_on_read}, id="confidence-call"),
        pytest.param({"confidence": "invalid"}, id="confidence-conversion"),
        pytest.param({"confidence": float("nan")}, id="nan-confidence"),
        pytest.param({"confidence": float("inf")}, id="infinite-confidence"),
        pytest.param({"applied": SimpleNamespace(view=_raise_on_read)}, id="observation-call"),
        pytest.param(
            {"applied": SimpleNamespace(view=lambda now: (0, float("inf")))},
            id="observation-conversion",
        ),
    ],
)
def test_malformed_rule_is_skipped_before_valid_peer(fields):
    strategy = "restart_service"
    bad = SimpleNamespace(strategy=strategy, **fields)
    good = SimpleNamespace(
        strategy=strategy,
        confidence=lambda now: 0.876,
        applied=SimpleNamespace(view=lambda now: (1, 3.2)),
    )

    lessons = sanitize_lessons([bad, good], now=100.0, limit=1)

    assert render_lessons_block(lessons) == (
        "LEARNED_RULES:\n- strategy=restart_service confidence=0.88 observations=3"
    )


@pytest.mark.parametrize(
    ("strategy", "confidence", "observations"),
    [
        (None, 0.8, 3),
        ("restart_service\n", 0.8, 3),
        ("restart_service", "0.8", 3),
        ("restart_service", float("-inf"), 3),
        ("restart_service", 0.8, 3.5),
        ("restart_service", 0.8, True),
    ],
)
def test_rendered_lesson_rejects_invalid_fields(strategy, confidence, observations):
    with pytest.raises(ValueError):
        RenderedLesson(strategy, confidence, observations)


def test_sanitize_lessons_uses_custom_allowlist():
    custom = SimpleNamespace(strategy="custom_strategy", confidence="0.8")
    default = SimpleNamespace(strategy="restart_service", confidence=0.9)

    assert sanitize_lessons([custom, default], now=100.0) == [
        RenderedLesson("restart_service", 0.9, 0)
    ]
    assert sanitize_lessons([custom, default], now=100.0, allowed={custom.strategy}) == [
        RenderedLesson("custom_strategy", 0.8, 0)
    ]
    assert sanitize_lessons([custom, default], now=100.0, allowed=set()) == []

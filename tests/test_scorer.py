import pytest
from pydantic import ValidationError

from src.scorer import JobScore, _build_user_message, _parse_json


def test_parse_json_handles_markdown_fences():
    reply = '```json\n{"fit_score": 70}\n```'
    assert _parse_json(reply) == {"fit_score": 70}


def test_parse_json_ignores_surrounding_text():
    assert _parse_json('Here you go: {"a": 1} Hope that helps!') == {"a": 1}


def test_parse_json_raises_when_no_object():
    with pytest.raises(ValueError):
        _parse_json("no json here")


def test_job_score_rejects_out_of_range_scores():
    with pytest.raises(ValidationError):
        JobScore(
            fit_score=150, matching_skills=[], gaps=[],
            reason="x", apply_recommendation=True,
        )


def test_job_score_accepts_valid_reply():
    score = JobScore(
        fit_score=62, matching_skills=["SQL"], gaps=[],
        reason="ok", apply_recommendation=True,
    )
    assert score.fit_score == 62


def test_user_message_has_location_rule_and_truncates_long_descriptions(cfg):
    job = {
        "title": "Data Analyst",
        "company": "Acme",
        "location": "Boston",
        "description": "x" * 9000,
    }
    msg = _build_user_message("resume text", job, cfg)
    assert "Location rule" in msg
    assert "Nashville, TN" in msg
    assert "<job_posting>" in msg
    assert "x" * 8001 not in msg


def test_user_message_includes_past_decisions_only_when_given(cfg):
    job = {"title": "Data Analyst", "company": "Acme", "location": "Nashville",
           "description": "Analyze data."}
    assert "<past_decisions>" not in _build_user_message("resume", job, cfg)
    msg = _build_user_message("resume", job, cfg, feedback="- BI Analyst @ Globex")
    assert "<past_decisions>" in msg
    assert "- BI Analyst @ Globex" in msg
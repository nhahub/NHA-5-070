import pytest
from souqsmart.feedback import service


def test_feedback_persists_and_aggregates(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", tmp_path / "feedback.sqlite3")
    saved = service.save_feedback(
        session_id="s1", request_id="r1", agent_type="search",
        rating="good", reason="relevance", product_ids=["PHN-051"],
    )
    assert saved["feedback_id"]
    stats = service.get_feedback_analytics()
    assert stats["total_feedback"] == 1
    assert stats["positive_feedback_rate"] == 100.0
    assert stats["good_relevance_rate"] == 100.0
    assert stats["by_agent"] == {"search": 1}


def test_duplicate_feedback_for_same_request_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "DB_PATH", tmp_path / "feedback.sqlite3")
    args = dict(session_id="s1", request_id="r1", agent_type="search",
                rating="good", reason="relevance")
    service.save_feedback(**args)
    with pytest.raises(Exception, match="UNIQUE constraint failed"):
        service.save_feedback(**args)

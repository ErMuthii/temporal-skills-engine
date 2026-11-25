import json

import pytest

from skillgap.api.main import app
from skillgap.database.session import get_session
from skillgap.market.report_transport import ReportBytesCache
from skillgap.services import practice_ideas


@pytest.mark.parametrize("grounded", [True, False])
def test_practice_idea_uses_server_evidence_and_caches_success(client, monkeypatch, grounded):
    task_id = "write-a-query" if grounded else None
    excerpts = "Use SQL to group synthetic test records by category. Contact test@example.test."

    async def report(_session, batch_id, skill_id, **scope):
        assert (batch_id, skill_id, scope["role"]) == ("synthetic-batch", "skill:sql", "data_ai")
        return {
            "state": "available" if grounded else "insufficient_evidence",
            "skill_name": "SQL",
            "skill_kind": "language",
            "items": [
                {
                    "id": task_id,
                    "title": "Group records with SQL",
                    "examples": [{"excerpt": excerpts, "source_url": "https://example.com/job"}],
                }
            ]
            if grounded
            else [],
        }

    class Session:
        released = False

        async def rollback(self):
            self.released = True

    session = Session()
    requests = []
    exercise = {
        "title": "Count training records",
        "steps": [
            "Make a table with four rows.",
            "Group the rows by category.",
            "Count each group.",
        ],
        "check": "The sum of the grouped counts must equal four.",
    }

    def send(payload, key, *, timeout):
        assert session.released and key == "synthetic-key" and timeout == 12
        assert payload["model"] == "openai/gpt-oss-20b"
        context = json.loads(payload["messages"][1]["content"])
        assert "https://" not in json.dumps(context)
        assert context["role"] == "Data engineer"
        assert context["excerpts"] == (
            [excerpts.replace("test@example.test", "[email redacted]")] if grounded else []
        )
        requests.append(payload)
        provider_output = {"title": exercise["title"], "check": exercise["check"]}
        provider_output.update(zip(practice_ideas.STEP_FIELDS, exercise["steps"], strict=True))
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": json.dumps(provider_output)},
                }
            ]
        }

    monkeypatch.setattr(practice_ideas, "_api_key", lambda: "synthetic-key")
    monkeypatch.setattr(practice_ideas, "learning_task_report", report)
    monkeypatch.setattr(practice_ideas, "_request", send)
    monkeypatch.setattr(practice_ideas, "_completed", ReportBytesCache())
    app.dependency_overrides[get_session] = lambda: session
    try:
        url = (
            "/api/v1/market/batches/synthetic-batch/skills/skill%3Asql/practice-idea"
            "?role=data_ai&target_role=data_engineer"
        )
        for _ in range(2):
            response = client.post(url, json={"task_id": task_id})
            assert response.status_code == 200
            assert response.json() == {
                **exercise,
                "basis": "task_excerpts" if grounded else "general",
            }
        assert len(requests) == 1
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_provider_rate_limit_returns_retry_message_without_exposing_details(monkeypatch):
    def send(*_args, **_kwargs):
        raise practice_ideas.GroqHTTPFailure(429)

    monkeypatch.setattr(practice_ideas, "_request", send)
    with pytest.raises(practice_ideas.PracticeIdeaUnavailable, match="hit its limit") as caught:
        practice_ideas._generate({"skill": "SQL"}, "synthetic-key")
    assert caught.value.status == 429

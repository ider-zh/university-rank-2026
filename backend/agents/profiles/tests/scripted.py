import json

from backend.agents.profiles.session import SessionError, TurnResult


class ScriptedSession:
    """Deterministic offline twin for tests; no subprocess or network."""

    def __init__(self, answers: list[dict] | None = None):
        self.sid = "ses_test000000000000"
        self.calls: list[dict] = []
        self._answers = list(answers or [])

    def start(self, prompt: str, title: str) -> TurnResult:
        return self._next(prompt, title)

    def continue_turn(self, sid: str, prompt: str) -> TurnResult:
        if sid != self.sid:
            raise SessionError("unknown test session")
        return self._next(prompt, None)

    def _next(self, prompt: str, title: str | None) -> TurnResult:
        self.calls.append({"prompt": prompt, "title": title})
        if not self._answers:
            raise SessionError("scripted answers exhausted")
        answer = self._answers.pop(0)
        text = json.dumps(answer, ensure_ascii=False)
        return TurnResult(
            self.sid,
            answer,
            text,
            ["step_start", "text", "finish"],
            {
                "call_id": f"test{len(self.calls)}",
                "tokens": {"input": 1, "output": 1, "total": 2},
                "event_types": ["text"],
            },
        )

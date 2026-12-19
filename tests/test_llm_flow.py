import json
from pathlib import Path

from escriba import llm

LINES = (Path(__file__).parent / "fixtures" / "reunion_es.txt").read_text(encoding="utf-8").splitlines()


class FakeClient:
    def __init__(self):
        self.calls = []

    def chat(self, system, user, schema, num_ctx, num_predict, options=None):
        self.calls.append({"system": system, "user": user, "schema": schema})
        if schema is None:  # fase "map": viñetas de una parte
            return "- punto de la parte", {}
        return json.dumps({"title": "Migración", "summary": "s", "topics": [], "decisions": [],
                           "action_items": [{"task": "t", "owner": "Otros", "due": ""}],
                           "open_questions": [], "participants": ["Laura", "Yo"]}), {"eval_count": 1}


def test_short_meeting_single_call_spanish():
    c = FakeClient()
    notes, m = llm.make_notes(c, LINES, "es", "", "2026-12-18 10:00", 235, 8192)
    assert len(c.calls) == 1 and m["chunks"] == 1
    assert "Write every value in Spanish" in c.calls[0]["system"]
    assert '"Yo" is the person who recorded' in c.calls[0]["system"]
    assert notes["participants"] == ["Laura"] and notes["action_items"][0]["owner"] == ""


def test_long_meeting_map_reduce():
    c = FakeClient()
    notes, m = llm.make_notes(c, LINES * 6, "es", "Ana", "2026-12-18 10:00", 1400, 4096)
    assert m["chunks"] > 1
    assert len(c.calls) == m["chunks"] + 1
    assert all(x["schema"] is None for x in c.calls[:-1]) and c.calls[-1]["schema"] is not None
    assert "notes extracted from its consecutive parts" in c.calls[-1]["user"]
    assert '"Ana" is the person who recorded' in c.calls[-1]["system"]
    budget = int((4096 - llm.RESERVED_TOKENS) * llm.CHARS_PER_TOKEN)
    assert all(len(x["user"]) < budget + 200 for x in c.calls)


def test_english_labels():
    c = FakeClient()
    llm.make_notes(c, ["[00:00] Me: hi"], "en", "", "2026-12-18", 60, 8192)
    assert '"Me" is the person' in c.calls[0]["system"] and '"Others" means' in c.calls[0]["system"]

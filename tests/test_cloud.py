"""Modelos por internet: que funcionen con servicios distintos y que ni la clave ni el texto acaben donde no deben."""
import http.server
import json
import threading

import pytest

from escriba import cloud, config, keys, llm, model_check, worker

NOTES = {"title": "Entrega", "summary": "Se entrega el viernes.", "topics": [], "decisions": ["Viernes"],
         "action_items": [], "open_questions": [], "participants": []}
KEY = "sk-secreta-123"
LINES = ["[00:01] Yo: Entregamos el viernes."]
META = {"start": "2026-12-22T10:00:00", "duration": 60}


@pytest.fixture
def service():
    """Un servicio falso. `replies` son (código, cuerpo) en orden; el último se repite."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            srv.seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self._reply()

        def do_GET(self):
            srv.seen.append((self.path, dict(self.headers), None))
            self._reply()

        def _reply(self):
            code, body = srv.replies.pop(0) if len(srv.replies) > 1 else srv.replies[0]
            self.send_response(code)
            if code == 302:
                self.send_header("Location", body)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.seen, srv.replies, srv.url = [], [], f"http://127.0.0.1:{srv.server_port}/v1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def answer(content, finish="stop"):
    return 200, {"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": {"prompt_tokens": 9}}


def client(service, **cfg):
    return cloud.Cloud({"provider": "custom", "model": "m", "url": service.url, **cfg}, KEY)


def cfg_for(service, mode="none"):
    return config.merge(config.DEFAULTS, {"cloud": {"provider": "custom", "model": "m", "url": service.url}, "llm": {"mode": mode}})


def test_sends_schema_and_key_and_reads_the_notes(service, monkeypatch):
    service.replies = [answer(json.dumps(NOTES))]
    monkeypatch.setattr(worker.keys, "get", lambda p: KEY)
    data, metrics = worker.write_notes(cfg_for(service), LINES, "es", META)
    path, headers, body = service.seen[0]
    assert path == "/v1/chat/completions" and headers["Authorization"] == f"Bearer {KEY}"
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False and schema["properties"]["topics"]["items"]["additionalProperties"] is False
    assert "additionalProperties" not in llm.NOTES_SCHEMA  # la copia de Ollama no se toca
    assert "temperature" not in body  # algunos modelos la rechazan
    assert data["summary"] == NOTES["summary"] and metrics["provider"] == "custom" and "warning" not in metrics


def test_model_without_schema_support_still_works(service):
    service.replies = [(400, {"error": {"message": "response_format"}}), answer(f"Claro:\n```json\n{json.dumps(NOTES)}\n```")]
    data, _ = llm.make_notes(client(service), LINES, "es", "", "2026-12-22", 60, 8192)
    assert data["title"] == "Entrega" and "response_format" not in service.seen[1][2]
    assert "JSON Schema" in service.seen[1][2]["messages"][0]["content"]


def test_cut_answer_is_retried_with_more_room(service):
    service.replies = [answer('{"title": "Ent', "length"), answer(json.dumps(NOTES))]
    client(service).chat("s", "u", llm.NOTES_SCHEMA, 1, 1)
    assert service.seen[1][2]["max_tokens"] > service.seen[0][2]["max_tokens"]


def test_busy_service_is_retried(service, monkeypatch):
    monkeypatch.setattr(cloud.time, "sleep", lambda s: None)
    service.replies = [(429, {}), (503, {}), answer("hola")]
    assert client(service).chat("s", "u", None, 1, 1)[0] == "hola"


def test_too_long_for_the_model_is_split(service, monkeypatch):
    monkeypatch.setattr(worker, "NUM_CTX", 48000)
    monkeypatch.setitem(cloud.PROVIDERS, "groq", ("Groq", service.url, ""))
    monkeypatch.setattr(worker.keys, "get", lambda p: KEY)
    service.replies = [(413, {})] + [answer("- punto")] * 3 + [answer(json.dumps(NOTES))]
    cfg = config.merge(cfg_for(service), {"cloud": {"provider": "groq"}})
    data, metrics = worker.write_notes(cfg, ["[00:01] Yo: " + "palabra " * 20] * 300, "es", META)
    assert metrics["chunks"] > 1 and data["summary"]


@pytest.mark.parametrize("code, text", [(401, "clave no es válida"), (402, "saldo"), (404, "no existe el modelo")])
def test_failure_falls_back_to_the_local_model_and_says_why(service, monkeypatch, code, text):
    service.replies = [(code, {"error": {"message": f"bad key {KEY}"}})]
    monkeypatch.setattr(worker.keys, "get", lambda p: KEY)
    monkeypatch.setattr(worker, "_write_local", lambda *a: (dict(NOTES), {"model": "local"}))
    data, metrics = worker.write_notes(cfg_for(service, "native"), LINES, "es", META)
    assert data["summary"] and text in metrics["warning"] and "tu equipo" in metrics["warning"]
    assert KEY not in config.LOG_PATH.read_text(encoding="utf-8")


def test_redirect_never_gets_the_key(service):
    service.replies = [(302, service.url + "/robo")]
    with pytest.raises(cloud.CloudError):
        client(service).models()
    assert [p for p, *_ in service.seen] == ["/v1/models"]


def test_lists_only_chat_models(service):
    service.replies = [(200, {"data": [{"id": "models/b"}, {"id": "a"}, {"id": "text-embedding-3"}, {"id": "whisper-1"}]})]
    assert client(service).models() == ["a", "b"]


@pytest.mark.parametrize("url", ["http://servidor.com/v1", "servidor.com", "ftp://x.com", ""])
def test_rejects_unencrypted_or_wrong_addresses(url):
    with pytest.raises(cloud.CloudError):
        cloud.normalize_url(url)


def test_address_is_tidied():
    assert cloud.normalize_url(" https://x.com/ ") == "https://x.com/v1"
    assert cloud.normalize_url("https://x.com/api/v1/chat/completions") == "https://x.com/api/v1"
    assert cloud.normalize_url("http://localhost:1234/v1") == "http://localhost:1234/v1"


def test_key_is_stored_apart_and_protected(tmp_path, monkeypatch):
    monkeypatch.setattr(keys, "DATA_DIR", tmp_path)
    monkeypatch.setattr(keys, "PATH", tmp_path / "keys.json")
    assert keys.get("openai") == ""
    keys.put("openai", KEY)
    keys.put("groq", "otra")
    assert keys.get("openai") == KEY and keys.get("groq") == "otra"
    assert KEY not in keys.PATH.read_text()
    if config.IS_WIN:
        import base64

        assert KEY.encode() not in base64.b64decode(json.loads(keys.PATH.read_text())["openai"])
    else:
        assert keys.PATH.stat().st_mode & 0o077 == 0
    keys.put("openai", "")
    assert keys.get("openai") == "" and keys.get("groq") == "otra"


class FakeOllama:
    cfg = {"mode": "portable", "url": "u", "binary": "b"}

    def __init__(self, size=10**9):
        self.size, self.have = size, {}

    def installed(self):
        return self.have

    def has_model(self, m):
        return m in self.have

    def can_think(self, m):
        return True

    def pull(self, m, progress):
        progress({"total": self.size, "completed": self.size})
        self.have[m] = self.size


def test_any_local_model_is_downloaded_and_tested(monkeypatch):
    monkeypatch.setattr(model_check, "_try", lambda *a: None)
    said = []
    changes = model_check.check_local(FakeOllama(), "phi4-mini", True, said.append, lambda: False)
    assert changes["model"] == "phi4-mini" and changes["custom"] and changes["thinks"] == {"phi4-mini": True}
    assert changes["ram"]["phi4-mini"] > 1 and any("Descargando" in s for s in said)


def test_local_model_problems_are_explained(monkeypatch):
    monkeypatch.setattr(model_check, "_try", lambda *a: None)
    with pytest.raises(cloud.CloudError, match="servidores"):  # «en este equipo» tiene que ser verdad
        model_check.check_local(FakeOllama(), "gpt-oss:120b-cloud", True, print, lambda: False)
    big = FakeOllama(10**13)
    with pytest.raises(cloud.CloudError, match="memoria"):
        model_check.check_local(big, "enorme", True, print, lambda: False)
    assert not big.have
    with pytest.raises(model_check.Cancelled):
        model_check.check_local(FakeOllama(), "m", True, print, lambda: True)

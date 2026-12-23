"""Lo que no debe pasar: que la transcripción salga del equipo o que se ejecute una descarga alterada."""
import hashlib
import http.server
import sys
import threading
import zipfile

import pytest

from escriba import config, llm, ollama_install


def test_transcript_never_goes_through_a_system_proxy(monkeypatch):
    received = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    try:
        with pytest.raises(OSError):  # el puerto 9 no atiende: solo respondería el proxy
            llm.Ollama({"url": "http://127.0.0.1:9", "model": "m"}).chat("s", "secreto", None, 1, 1)
    finally:
        server.shutdown()
        server.server_close()
    assert received == []


@pytest.fixture
def release(tmp_path, monkeypatch):
    """Una descarga falsa y la suma que publica GitHub para ella."""
    archive = tmp_path / "origen.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("ollama.exe", "x")
    data = archive.read_bytes()
    monkeypatch.setattr(ollama_install, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ollama_install, "OLLAMA_DIR", tmp_path / "ollama")
    monkeypatch.setattr(ollama_install, "asset_name", lambda: "o.zip")
    monkeypatch.setattr(ollama_install, "_download", lambda url, dest, size, progress: dest.write_bytes(data))
    monkeypatch.setattr(ollama_install, "_extract", lambda *a: pytest.fail("se extrajo sin comprobar"))
    return data


@pytest.mark.parametrize("published", ["0" * 64, ""])
def test_altered_or_unverifiable_download_is_never_extracted(release, tmp_path, monkeypatch, published):
    monkeypatch.setattr(ollama_install, "_release_asset", lambda name: ("u", len(release), "v1", published))
    with pytest.raises(RuntimeError, match="Ollama"):
        ollama_install.install(False, log=lambda *a: None)
    assert not (tmp_path / "o.zip").exists() and not (tmp_path / "o.zip.part").exists()


def test_intact_download_is_extracted(release, monkeypatch):
    class Extracted(Exception):
        pass

    def extract(*a):
        raise Extracted

    monkeypatch.setattr(ollama_install, "_release_asset",
                        lambda name: ("u", len(release), "v1", hashlib.sha256(release).hexdigest()))
    monkeypatch.setattr(ollama_install, "_extract", extract)
    with pytest.raises(Extracted):
        ollama_install.install(False, log=lambda *a: None)


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows la carpeta ya es privada del usuario")
def test_recordings_are_private_to_the_user(tmp_path, monkeypatch):
    for name in ("DATA_DIR", "SESSIONS_DIR", "MODELS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / "datos" / ("" if name == "DATA_DIR" else name))
    config.ensure_dirs({"notes_dir": str(tmp_path / "notas")})
    assert (tmp_path / "datos").stat().st_mode & 0o077 == 0

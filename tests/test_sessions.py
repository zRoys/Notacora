import json
from pathlib import Path
from types import SimpleNamespace as S

import pytest

from escriba import config, sessions, worker

SECOND = b"\0\0" * config.SAMPLE_RATE


def make(root, name, meta=None, seconds=30):
    d = root / name
    d.mkdir()
    (d / "mic.pcm").write_bytes(SECOND * seconds)
    if meta is not None:
        (d / "meta.json").write_text(meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
    return d


def names(root, keep_audio=False):
    return [p.name for p in sessions.pending(root, keep_audio)]


def test_pending_selects_only_unfinished(tmp_path):
    make(tmp_path, "1-interrumpida", {"status": "recording"})
    make(tmp_path, "2-pendiente", {"status": "pending", "attempts": 2})
    make(tmp_path, "3-terminada", {"status": "done"})
    make(tmp_path, "4-agotada", {"status": "pending", "attempts": sessions.MAX_ATTEMPTS})
    make(tmp_path, "5-version-anterior", {"app": "Teams", "duration": 30})
    make(tmp_path, "6-meta-rota", '{"app": "Te')
    make(tmp_path, "7-vacia", {"status": "recording"}, seconds=0)
    assert names(tmp_path) == ["1-interrumpida", "2-pendiente", "5-version-anterior", "6-meta-rota"]
    assert names(tmp_path, keep_audio=True) == ["1-interrumpida", "2-pendiente", "6-meta-rota"]


def test_pending_skips_session_with_live_worker(tmp_path, monkeypatch):
    make(tmp_path, "a", {"status": "pending", "worker_pid": 123})
    monkeypatch.setattr(sessions.psutil, "Process", lambda pid: S(cmdline=lambda: ["python", "-m", "escriba.worker"]))
    assert names(tmp_path) == []


def test_begin_processing_rebuilds_interrupted_recording(tmp_path):
    d = make(tmp_path, "20261218-103000", seconds=42)
    meta = sessions.begin_processing(d)
    assert (meta["start"], meta["duration"], meta["attempts"]) == ("2026-12-18T10:30:00", 42.0, 1)
    assert sessions.begin_processing(d)["attempts"] == 2


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg = {**config.load(), "notes_dir": str(tmp_path / "notas"), "keep_audio": False}
    monkeypatch.setattr(worker.config, "load", lambda: cfg)
    monkeypatch.setattr(worker, "write_notes", lambda *a: ({**worker.llm.empty_notes(), "title": "Prueba"}, {}))
    monkeypatch.setattr(worker, "transcribe", lambda *a, **k: ([{"start": 0, "end": 1, "who": "me", "text": "Hola"}], "es", {}))
    root = tmp_path / "sessions"
    root.mkdir()
    return S(cfg=cfg, root=root, session=make(root, "20261218-103000", {"status": "recording", "app": "Teams"}))


def test_failed_session_is_kept_then_recovered(env, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(worker, "transcribe", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            worker.process(env.session)
    assert sessions.pending(env.root, False) == [env.session]
    assert worker.process(env.session)["ok"]
    assert not env.session.exists()


def test_short_meeting_says_the_minimum(env):
    env.cfg["min_meeting_seconds"] = 45
    r = worker.process(env.session)
    assert r["discarded"] and r["reason"] == "Muy corta: mínimo 45 s"


def test_keep_audio_session_is_not_processed_twice(env):
    env.cfg["keep_audio"] = True
    assert worker.process(env.session)["ok"]
    assert (env.session / "mic.pcm").exists() and sessions.pending(env.root, True) == []


def test_notes_default_avoids_cloud(monkeypatch, tmp_path):
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(var, raising=False)
    assert config.is_cloud_path(r"C:\Users\ana\OneDrive - Empresa\Documentos")
    assert config.is_cloud_path("/home/ana/Dropbox/notas")
    assert not config.is_cloud_path(r"C:\Users\ana\Documents\Reuniones")
    monkeypatch.setenv("OneDrive", r"D:\Nube")
    assert config.is_cloud_path(r"D:\Nube\Documentos") and not config.is_cloud_path(r"D:\Nube2\x")
    monkeypatch.setattr(config, "documents_dir", lambda: tmp_path / "OneDrive" / "Documentos")
    assert config.default_notes_dir() == config.Path.home() / "Reuniones"


def test_pill_warns_when_one_track_fails():
    pytest.importorskip("tkinter")
    from escriba.ui import recording_label

    assert recording_label(set(), False) == "Grabando"
    assert recording_label(set(), True) == "En pausa"
    assert recording_label({"me"}, False) == "⚠ Sin tu voz"
    assert recording_label({"others"}, False) == "⚠ Solo tu voz"


def test_unreadable_typed_notes_never_delete_the_session(env, monkeypatch):
    sessions.write_user_notes(env.session, "acordar precio")
    real = Path.read_text

    def locked(self, *a, **k):
        if self.name == "notes.txt":
            raise PermissionError("en uso")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", locked)
    with pytest.raises(PermissionError):
        worker.process(env.session)
    assert (env.session / "notes.txt").exists() and sessions.pending(env.root, False) is not None


def test_metrics_failure_does_not_duplicate_the_note(env, monkeypatch, tmp_path):
    sessions.write_user_notes(env.session, "x")
    monkeypatch.setattr(worker, "DATA_DIR", tmp_path / "no-existe")
    assert worker.process(env.session)["ok"]
    assert not env.session.exists() and len(list((tmp_path / "notas").iterdir())) == 1

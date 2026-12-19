"""Compara modelos LLM generando las notas de las reuniones de prueba.
Uso: python scripts/bench_llm.py [--cpu] [--threads N] [--fixtures a,b] modelo1 modelo2 ...
Luego: python scripts/score_notes.py <carpeta --out>"""
import argparse, json, re, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from escriba import ollama_install as oi
from escriba.llm import Ollama, make_notes

ap = argparse.ArgumentParser()
ap.add_argument("models", nargs="+"); ap.add_argument("--cpu", action="store_true")
ap.add_argument("--threads", type=int, default=0); ap.add_argument("--ctx", type=int, default=8192)
ap.add_argument("--fixtures", default="reunion_es,client_call_en"); ap.add_argument("--out", default="bench_out")
ap.add_argument("--url", default=""); a = ap.parse_args()
opts = ({"num_gpu": 0} if a.cpu else {}) | ({"num_thread": a.threads} if a.threads else {})
out = Path(a.out); out.mkdir(exist_ok=True)
server = None
if not a.url:
    server = Ollama({"mode": "portable", "url": oi.PORTABLE_URL, "binary": str(oi.binary_path()),
                     "models_dir": str(oi.OLLAMA_MODELS_DIR), "model": ""}); server.start()
url = a.url or oi.PORTABLE_URL
for fx in a.fixtures.split(","):
    lines = (ROOT / "tests/fixtures" / f"{fx}.txt").read_text(encoding="utf-8").splitlines()
    lang = json.loads((ROOT / "tests/fixtures" / f"{fx}.expected.json").read_text(encoding="utf-8"))["lang"]
    mm, ss = map(int, re.match(r"\[(\d+):(\d+)\]", lines[-1]).groups())
    for m in a.models:
        cli = Ollama({"url": url, "model": m, "options": opts})
        if not cli.has_model(m):
            print(f"descargando {m}…", flush=True); cli.pull(m)
        t = time.time()
        notes, st = make_notes(cli, lines, lang, "", "2026-12-18", mm * 60 + ss, a.ctx)
        row = {"model": m, "fixture": fx, "total_s": round(time.time() - t, 1),
               "prompt_tok_s": round(st["prompt_eval_count"] / max(st["prompt_eval_duration"] / 1e9, 1e-9), 1),
               "gen_tok_s": round(st["eval_count"] / max(st["eval_duration"] / 1e9, 1e-9), 1)}
        print(json.dumps(row), flush=True)
        (out / f"{fx}__{m.replace(':', '_')}.json").write_text(json.dumps({"metrics": row, "notes": notes}, ensure_ascii=False, indent=1), encoding="utf-8")
if server: server.stop()

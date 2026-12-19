"""Puntúa notas generadas contra los hechos esperados de cada reunión de prueba
(tests/fixtures/<reunion>.expected.json). Uso: python scripts/score_notes.py <carpeta_resultados>"""
import json, sys, unicodedata
from pathlib import Path

FIX = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
norm = lambda s: unicodedata.normalize("NFKD", str(s).lower()).encode("ascii", "ignore").decode()  # noqa: E731


def score(n: dict, exp: dict) -> tuple[int, int, list[str]]:
    dec = norm(" ".join(n.get("decisions", [])))
    acts = [{k: norm(v) for k, v in a.items()} for a in n.get("action_items", [])]
    allt = norm(json.dumps(n, ensure_ascii=False))
    checks = {}
    for i, group in enumerate(exp.get("decisions_any", [])):
        checks[f"decision_{group[0]}"] = any(k in dec for k in group)
    if exp.get("forbid_decision"):
        f = exp["forbid_decision"]
        checks[f"sin_decision_falsa_{f}"] = not any(f in norm(d) and not any(w in norm(d) for w in ("evalu", "si no", "meses", "months"))
                                                  for d in n.get("decisions", []))
    for a in exp["actions"]:
        match = [x for x in acts if any(k in x["task"] for k in a["task"])]
        checks[f"owner_{a['owner']}_{a['task'][0]}"] = any(a["owner"] in x["owner"] for x in match)
        checks[f"due_{a['due']}_{a['task'][0]}"] = any(a["due"] in x["due"] for x in match)
    checks["pregunta_abierta"] = any(any(k in norm(q) for k in exp["questions_any"]) for q in n.get("open_questions", []))
    checks["participantes"] = all(p in norm(" ".join(n.get("participants", []))) for p in exp["participants"])
    checks["dato_clave"] = any(k in allt for k in exp["text_any"])
    return sum(checks.values()), len(checks), [k for k, v in checks.items() if not v]


if __name__ == "__main__":
    rows = []
    for f in sorted(Path(sys.argv[1]).glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        fixture = d["metrics"].get("fixture", "reunion_es")
        exp = json.loads((FIX / f"{fixture}.expected.json").read_text(encoding="utf-8"))
        ok, tot, fails = score(d["notes"], exp)
        m = d["metrics"]
        rows.append((m["model"], fixture, ok, tot, m["total_s"], fails))
    for r in sorted(rows, key=lambda r: (r[1], -r[2] / r[3])):
        print(f"{r[0]:14} {r[1]:16} {r[2]:2}/{r[3]}  {r[4]:6.1f}s  fallos: {', '.join(r[5])}")

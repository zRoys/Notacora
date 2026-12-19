"""Velocidad y precisión de Whisper con voz real (TTS de Windows leyendo la reunión de prueba).
Uso (Windows): python scripts/bench_whisper.py --device cpu --threads 6 base small large-v3-turbo"""
import argparse, difflib, json, re, subprocess, sys, tempfile, time, unicodedata, wave
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from escriba.benchmark import whisper_rtf
from escriba.transcribe import load_model

ap = argparse.ArgumentParser(); ap.add_argument("models", nargs="+")
ap.add_argument("--device", default="cpu"); ap.add_argument("--threads", type=int, default=0)
ap.add_argument("--beam", type=int, default=1); a = ap.parse_args()
text = " ".join(re.sub(r"^\[\S+\] \w+: ", "", ln) for ln in (ROOT / "tests/fixtures/reunion_es.txt").read_text(encoding="utf-8").splitlines())
wav = Path(tempfile.gettempdir()) / "escriba_bench_es.wav"
if not wav.exists():
    txt = Path(tempfile.gettempdir()) / "escriba_bench_es.txt"; txt.write_text(text, encoding="utf-8")
    ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'es*'}|select -First 1; if($v){$s.SelectVoice($v.VoiceInfo.Name)}; "
          f"$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono); "
          f"$s.SetOutputToWaveFile('{wav}',$f); $s.Speak([IO.File]::ReadAllText('{txt}')); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
with wave.open(str(wav)) as w:
    audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
dur = audio.size / 16000
norm = lambda s: re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()).split()
ref = norm(text)
for m in a.models:
    cfg = {"model": m, "device": a.device, "compute_type": "int8" if a.device == "cpu" else "float16",
           "beam_size": a.beam, "cpu_threads": a.threads}
    est = whisper_rtf(cfg)
    model = load_model(cfg); t = time.time()
    segs, _ = model.transcribe(audio, language="es", vad_filter=True, beam_size=a.beam, condition_on_previous_text=False)
    hyp = norm(" ".join(s.text for s in segs)); secs = time.time() - t; del model
    sm = difflib.SequenceMatcher(None, ref, hyp)
    wer = 1 - sum(b.size for b in sm.get_matching_blocks()) / len(ref)
    print(json.dumps({"model": m, "device": a.device, "audio_s": round(dur), "real_rtf": round(secs / dur, 3),
                      "bench_rtf": round(est, 3), "error_palabras": f"{wer*100:.1f}%", "min_por_hora": round(secs / dur * 60, 1)}), flush=True)

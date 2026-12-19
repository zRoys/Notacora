# Escriba

**Notas de reuniones automáticas y 100 % locales.** Escriba detecta cuándo entras a
una reunión (Teams, Zoom, Webex, Slack, Discord…), muestra una píldora flotante
mientras graba y, al colgar, deja una nota en Markdown con **título automático,
resumen por temas, decisiones, pendientes y la transcripción**. El audio y el
texto nunca salen de tu computadora.

Está pensado para **equipos de oficina normales**, sin GPU dedicada (por ejemplo un
Core i5 de 11.ª a 13.ª generación con 8-16 GB de RAM). Si tienes una GPU NVIDIA, la usa.

```
●  Grabando · 12:34     ⏸  ⏹        ← píldora flotante (se puede arrastrar)
```

## Instalación

El instalador **analiza tu equipo**, elige los modelos más rápidos que den buenas
notas en él, mide su velocidad real y deja todo funcionando.

**Windows** (PowerShell):
```powershell
git clone https://github.com/zRoys/NotesMeeting.git
cd NotesMeeting
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

**Linux**:
```bash
git clone https://github.com/zRoys/NotesMeeting.git
cd NotesMeeting
./install.sh
```

Requisitos: Python 3.10-3.13 (el instalador de Windows ofrece instalarlo) y unos
3-6 GB de disco para los modelos. macOS todavía no está soportado.

## Qué hace el instalador

1. **Analiza el equipo**: CPU, núcleos, AVX2/AVX-512, RAM, GPU (NVIDIA/AMD/Intel) y disco.
2. **Elige un perfil** (ver tabla). Puedes forzar otro con `--profile`.
3. Instala las dependencias; las librerías CUDA (~1 GB) solo si hay GPU NVIDIA.
4. **Ollama**: reutiliza el que tengas instalado o descarga una **copia portátil**
   dentro de la carpeta de Escriba: sin instalador, sin administrador y sin
   servicio en segundo plano. Solo se enciende mientras procesa una reunión.
5. Descarga Whisper y el LLM del perfil (y un modelo de respaldo más pequeño).
6. **Mide la velocidad real** y, si procesar 1 h de reunión tardaría más de 30 min,
   baja sola a un perfil más ligero.
7. Activa el arranque automático y deja Escriba corriendo.

```
python -m escriba analyze       # solo ver el diagnóstico y el perfil recomendado
```

## Perfiles

| Perfil | Para | Whisper | LLM (respaldo) | 1 h de reunión* |
|---|---|---|---|---|
| `cpu-minimo` | <7 GB de RAM o CPU sin AVX2 | base | qwen3.5:0.8b | ~5 min |
| `cpu-ligero` | 8 GB de RAM | small | qwen3.5:2b (0.8b) | ~9 min |
| `cpu-equilibrado` | 12-16 GB, 6+ núcleos | large-v3-turbo** | gemma3:4b (qwen3.5:2b) | ~18 min |
| `gpu-basico` | NVIDIA 4-6 GB | large-v3-turbo (GPU) | gemma3:4b (qwen3.5:2b) | ~3 min |
| `gpu` | NVIDIA 8 GB+ | large-v3-turbo (GPU) | gemma3:4b (qwen3.5:2b) | ~1 min |

\* `cpu-equilibrado` medido de punta a punta en un Core i5-11400F (6 núcleos) sin GPU;
los demás, estimados con las velocidades medidas de cada modelo en ese mismo equipo y en
una RTX 4070. El instalador mide tu equipo y ajusta el perfil. ** Con menos de ~6 núcleos se usa `small`.

**Cómo se eligieron los modelos.** Se compararon 11 modelos de Ollama generando las notas
de dos reuniones de prueba (`tests/fixtures/`, una en español y otra en inglés) y se
puntuaron contra 19 hechos clave: decisión correcta, responsables y fechas de cada
pendiente, preguntas abiertas, participantes… (`scripts/bench_llm.py` + `scripts/score_notes.py`).

| Modelo | Puntaje | Tiempo en CPU (reunión de 4 min) |
|---|---|---|
| gemma3:4b | **19/19** | 84 s |
| qwen3.5:4b | 18/19 | 76 s |
| qwen3:4b | 17/19 | 77 s |
| qwen3.5:2b | 16/19 | 62 s |
| llama3.2:3b · granite4:3b | 15/19 | 54-68 s |
| qwen3.5:0.8b | 12/19 | 24 s |
| qwen2.5:3b · qwen2.5:1.5b · llama3.2:1b | ≤ 9/19 (prompt anterior) | — |

En GPU, `qwen3.5:9b` (14/19) y `gemma3:12b` (13/19) no superaron a `gemma3:4b`.
Whisper en CPU (voz real): base 11.4 % de palabras erradas, small 9.2 %, large-v3-turbo 4.5 %.


## Cómo funciona

| Fase | Qué corre | Memoria |
|---|---|---|
| Vigilando | Cada 1.5 s revisa qué apps usan el micrófono | ~50 MB |
| En reunión | + graba tu micrófono ("Yo") y el audio del sistema ("Otros") | ~70 MB |
| Al colgar | Proceso aparte: Whisper transcribe → Ollama escribe la nota | modelos, unos minutos |
| Después | El proceso termina y Ollama se apaga (`keep_alive: 0`) | vuelve a ~50 MB |

- **Detección**: en Windows combina las sesiones de captura activas del motor de audio
  (`IAudioSessionManager2`) y el registro de privacidad del micrófono (cubre el Teams nuevo).
  En Linux lee los flujos de captura activos de PulseAudio/PipeWire (`pactl`).
- **Dos pistas**: micrófono = tú, audio del sistema = los demás. Así la transcripción
  sabe quién habló sin modelos extra. Si no usas audífonos, se eliminan los ecos duplicados.
- **Notas**: el LLM recibe un prompt de "asistente experto en actas" y un **esquema JSON**
  que Ollama obliga a respetar (clave con modelos pequeños). Las reuniones largas se
  resumen por partes y luego se unen.
- **Limpieza**: se descartan las frases que Whisper inventa en los silencios
  ("¡Suscríbete!", "Gracias por ver el video"…).

### Ejemplo de nota

```markdown
# Migración del data warehouse a Athena

- **Fecha:** 2026-12-18 10:30
- **Duración:** 25:20
- **App:** Teams
- **Participantes:** Laura, Martín

## Resumen
Se revisó el avance de la migración a AWS y se eligió Athena con límites de escaneo…

### Avance de la migración
- Ventas e inventario ya están en S3 (Parquet); los jobs de Glue no han fallado.
…

## Decisiones
- Usar Athena con workgroups y límites de escaneo; reevaluar Redshift en 3 meses.

## Pendientes
- [ ] **Martín**: Cotizar cursos y exámenes para 5 personas (fecha: viernes)
- [ ] **Yo**: Quitar el acceso público a dos buckets y documentar IAM (fecha: viernes)

## Preguntas abiertas
- ¿Hará falta más gente para migrar la tabla de clientes?

<details><summary>Transcripción</summary> … </details>
```

## Uso diario

- No tienes que hacer nada: entra a la reunión y Escriba empieza a grabar a los ~3 s.
- **⏸** pausa / **▶** reanuda · **⏹** detiene (no vuelve a grabar hasta que acabe esa reunión).
- Al terminar, la píldora muestra el progreso y luego **"✓ título"**: haz clic para abrir la nota.
- Las notas quedan en `Documentos/Reuniones` (la carpeta Documentos real, también si está en OneDrive).

```
python -m escriba test        # diagnóstico: audio, detección, modelos
python -m escriba uninstall   # quitar el arranque automático (y opcionalmente los datos)
```
(Usa el Python del entorno: `.venv\Scripts\python.exe` en Windows, `.venv/bin/python` en Linux.)

## Configuración

`config.json` en la carpeta de datos (`%LOCALAPPDATA%\Escriba` en Windows,
`~/.local/share/escriba` en Linux):

| Clave | Para qué |
|---|---|
| `user_name` | tu nombre en las notas en lugar de "Yo" |
| `notes_dir`, `format` | dónde y en qué formato (`md` / `txt`) se guardan las notas |
| `apps`, `detect_browsers` | qué apps cuentan como reunión; el navegador (Meet/Teams web) es opcional |
| `start_after_seconds`, `stop_after_seconds` | cuánto esperar para empezar / terminar |
| `whisper.model`, `whisper.language` | modelo de Whisper; `null` = detectar idioma, `"es"` = fijar español |
| `llm.model`, `llm.fallback_model`, `llm.num_ctx` | modelo de Ollama, respaldo si falta RAM, tamaño de contexto |
| `keep_audio` | conservar el audio de cada reunión |

## Privacidad y aviso legal

Todo se procesa en tu equipo. Aun así, **grabar una reunión puede requerir el
consentimiento de los participantes** según tu país y tu empresa: avisa antes de grabar.

## Desarrollo

```
pip install pytest && python -m pytest tests
python scripts/bench_llm.py --cpu qwen3:4b qwen3.5:2b   # comparar modelos con la reunión de ejemplo
```

Licencia MIT.

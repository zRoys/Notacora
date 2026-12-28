<p align="center">
  <img src="assets/banner.svg" alt="Notacora — notas de reuniones automáticas y 100 % locales" width="100%">
</p>

<p align="center">
  <a href="https://github.com/zRoys/NotesMeeting/actions/workflows/tests.yml"><img src="https://github.com/zRoys/NotesMeeting/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%20%E2%80%93%203.13-3776AB?logo=python&logoColor=white" alt="Python 3.10-3.13">
  <img src="https://img.shields.io/badge/Windows%20%7C%20Linux-soportado-0078D6" alt="Windows | Linux">
  <img src="https://img.shields.io/badge/100%25-local-34c759" alt="100% local">
  <img src="https://img.shields.io/badge/LLM-Ollama-000000?logo=ollama&logoColor=white" alt="Ollama">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-yellow" alt="MIT"></a>
</p>

<p align="center">
  <b>Entras a la reunión → Notacora graba solo → al colgar tienes la nota con título, resumen, decisiones y pendientes.</b><br>
  Sin nube, sin cuentas, sin suscripciones. Pensado para <b>computadoras de oficina normales, sin GPU</b>.
</p>

<p align="center">
  <a href="https://github.com/zRoys/NotesMeeting/releases/latest/download/NotacoraSetup.exe"><img src="https://img.shields.io/badge/Descargar%20para%20Windows-NotacoraSetup.exe-1b7a4b?style=for-the-badge" alt="Descargar el instalador para Windows"></a>
</p>

<p align="center">
  <img src="assets/ventana.png" alt="Ventana de Notacora: reuniones por fecha y una nota con resumen, tareas y decisiones" width="860">
</p>

<p align="center">
  <img src="assets/pill.svg" alt="Píldora flotante: botón Grabar, grabando, transcribiendo y nota lista" width="932">
</p>

<p align="center">
  <a href="#-instalación">Instalación</a> ·
  <a href="#-cómo-funciona">Cómo funciona</a> ·
  <a href="#-perfiles-según-tu-equipo">Perfiles</a> ·
  <a href="#-ejemplo-de-nota">Ejemplo</a> ·
  <a href="#%EF%B8%8F-configuración">Configuración</a> ·
  <a href="#-autor">Autor</a>
</p>

---

## ✨ Por qué Notacora

| | |
|---|---|
| 🎙️ **Arranca solo… o cuando tú digas** | **Automático:** detecta cuándo Teams, Zoom, Webex, Slack o Discord abren el micrófono y graba a los ~3 s. **Manual:** no vigila nada y graba solo cuando pulsas **● Grabar**. |
| 🔒 **100 % local** | El audio y el texto no salen de tu equipo: Whisper transcribe y Ollama redacta, ambos en tu PC. |
| 🔀 **Tú eliges el modelo** | El recomendado, cualquier otro de Ollama o, si quieres, uno por internet con tu clave: OpenRouter, OpenAI, Claude, Gemini, Groq, Mistral, DeepSeek u otro compatible. |
| 🧠 **Notas que sirven** | Título automático, resumen por temas, **decisiones**, **pendientes con responsable y fecha**, preguntas abiertas y participantes. |
| 💻 **Hecho para equipos modestos** | El instalador analiza tu hardware y **elige los modelos según tus especificaciones**. Funciona sin GPU (p. ej. un i5 con 8-16 GB). |
| 🪶 **No estorba** | Esperando ocupa ~50 MB de RAM. Los modelos solo se cargan al procesar y se liberan al terminar. |
| 🗂️ **Todo a mano** | Tus reuniones por fecha, con búsqueda y filtros. Cada nota tiene pestañas de resumen, tareas, decisiones y transcripción, y los pendientes se marcan con un clic. |
| 📝 **Se escribe encima** | Haz clic en la nota y escribe, como en Word o Notion: se ve con formato y se guarda sola. |
| ✍️ **Tus apuntes mandan** | Escribe lo importante durante la reunión (**✎**) y el resumen lo tendrá en cuenta. Tu texto se guarda tal cual. |
| 👥 **Sabe quién habló** | Graba tu micrófono ("Yo") y el audio del sistema ("Otros") por separado, y elimina el eco si no usas audífonos. |

## 🚀 Instalación

### Windows: con el instalador (recomendado)

1. Descarga **[NotacoraSetup.exe](https://github.com/zRoys/NotesMeeting/releases/latest/download/NotacoraSetup.exe)** (unos 80 MB).
2. Ábrelo. Todavía no está firmado, así que Windows mostrará un aviso azul: pulsa **Más información → Ejecutar de todas formas**.
3. Al terminar, deja marcada la opción de descargar los modelos (3-8 GB, puede tardar).

No necesita Python ni permisos de administrador. Para actualizar, abre el instalador nuevo encima: conserva tus notas, ajustes y modelos. Las versiones anteriores y la suma SHA-256 están en [Releases](https://github.com/zRoys/NotesMeeting/releases).

### Windows: desde el código (PowerShell)

```powershell
git clone https://github.com/zRoys/NotesMeeting.git
cd NotesMeeting
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### Linux

```bash
git clone https://github.com/zRoys/NotesMeeting.git
cd NotesMeeting
./install.sh
```

Desde el código, un solo comando se encarga de las dependencias, Ollama y los modelos.

> Requisitos: Windows 10/11 de 64 bits o Linux, y 3-8 GB libres para los modelos. Desde el código, también Python 3.10-3.13 (`install.ps1` ofrece instalarlo).
> macOS aún no está soportado.

<details>
<summary><b>¿Qué hace el instalador, paso a paso?</b></summary>

```
[1/6] Analizando el equipo…
  CPU     : Intel Core i5-11400F · 6 núcleos / 12 hilos · AVX2: sí
  RAM     : 15.9 GB
  GPU     : ninguna dedicada
Perfil recomendado: cpu-equilibrado — CPU · 12-16 GB de RAM
  Transcripción : Whisper large-v3-turbo en CPU (int8)
  Notas (LLM)   : gemma3:4b  (respaldo: qwen3.5:2b)
[2/6] Preferencias            → tu nombre y carpeta de notas
[3/6] Dependencias de Python  → CUDA solo si hay GPU NVIDIA
[4/6] Motor del LLM (Ollama)  → reutiliza el tuyo o instala uno portátil
[5/6] Descargando modelos
[6/6] Arranque automático
```

1. **Analiza** CPU, núcleos, AVX2/AVX-512, RAM, GPU (NVIDIA/AMD/Intel, dedicada o integrada) y disco.
2. **Elige un perfil**; puedes forzar otro con `--profile` o no usar la GPU con `--cpu-only`.
3. Instala las librerías CUDA (~1 GB) **solo** si hay GPU NVIDIA.
4. **Ollama portátil**: si no tienes Ollama, descarga una copia dentro de la carpeta de Notacora. No necesita instalador ni permisos de administrador, y no deja servicios corriendo: solo se enciende al procesar.
5. Descarga Whisper, el LLM y un modelo de respaldo más pequeño para cuando falte RAM.
6. Activa el arranque automático y deja Notacora corriendo.

Opcional: con `--benchmark` también **mide** la velocidad real y, si 1 h de reunión tardaría más de 30 min, baja a un perfil más ligero. Cierra antes otras apps: con poca RAM libre la medida no es fiable.

```
python -m escriba analyze      # solo ver el diagnóstico y el perfil recomendado
```
</details>

## 🔍 Cómo funciona

```mermaid
flowchart LR
    A["👀 Vigilando<br/>~50 MB de RAM"] -->|"Teams abre el micrófono"| B["🔴 Grabando<br/>mic = Yo · sistema = Otros"]
    B -->|"cuelgas"| C["📝 Whisper<br/>transcribe"]
    C --> D["🧠 Ollama<br/>redacta la nota"]
    D --> E["✅ .md guardado<br/>modelos liberados"]
    E --> A
```

| Fase | Qué corre | Memoria |
|---|---|---|
| Vigilando | Cada 1.5 s revisa qué apps usan el micrófono | ~50 MB |
| En reunión | + graba dos pistas: tu micrófono y el audio del sistema | ~70 MB |
| Al colgar | Proceso aparte: Whisper transcribe y Ollama escribe la nota | los modelos, unos minutos |
| Después | El proceso termina y Ollama se apaga (`keep_alive: 0`) | vuelve a ~50 MB |

- **Detección.** En Windows combina las sesiones de captura activas del motor de audio (`IAudioSessionManager2`) con el registro de privacidad del micrófono, que cubre al Teams nuevo. En Linux lee los flujos de captura de PulseAudio/PipeWire (`pactl`).
- **Notas.** El LLM recibe un prompt de "asistente experto en actas" y un **esquema JSON** que Ollama obliga a respetar, algo clave con modelos pequeños. Las reuniones largas se resumen por partes y luego se unen.
- **Poca memoria.** El audio se transcribe por partes de 10 minutos y con prioridad baja, para no trabar el equipo. Si el modelo de notas no cabe en la memoria libre se usa el de respaldo, y si tampoco cabe se espera hasta 1 minuto. Si Whisper va muy lento en la CPU, la transcripción sigue con un modelo más ligero. Puedes rehacer el resumen después, con más memoria libre.
- **Limpieza.** Se descartan las frases que Whisper inventa en los silencios ("¡Suscríbete!", "Gracias por ver el video"…).

## 📊 Perfiles según tu equipo

| Perfil | Para | Whisper | LLM (respaldo) | 1 h de reunión* |
|---|---|---|---|---|
| `cpu-minimo` | <7 GB de RAM o CPU sin AVX2 | base | qwen3.5:0.8b | ~5 min |
| `cpu-ligero` | 8 GB de RAM | small | qwen3.5:2b (0.8b) | ~9 min |
| `cpu-equilibrado` | 12-16 GB, 6+ núcleos | large-v3-turbo** | gemma3:4b (qwen3.5:2b) | ~18 min |
| `gpu-basico` | NVIDIA 4-6 GB | large-v3-turbo (GPU) | gemma3:4b (qwen3.5:2b) | ~3 min |
| `gpu` | NVIDIA 8 GB+ | large-v3-turbo (GPU) | gemma3:4b (qwen3.5:2b) | ~1 min |

<sub>* `cpu-equilibrado` está medido de punta a punta en un Core i5-11400F (6 núcleos) sin GPU. Los demás se estimaron con las velocidades medidas de cada modelo en ese equipo y en una RTX 4070. Con `--benchmark` el instalador mide tu equipo y ajusta el perfil. ** En portátiles, o con menos de ~6 núcleos, se usa `small`.</sub>

<details>
<summary><b>🏆 Cómo se eligieron los modelos (benchmark)</b></summary>

Se compararon **11 modelos** de Ollama generando las notas de dos reuniones de prueba (`tests/fixtures/`, una en español y otra en inglés). Cada nota se puntuó contra **19 hechos clave**: la decisión correcta, el responsable y la fecha de cada pendiente, las preguntas abiertas y los participantes (`scripts/bench_llm.py` + `scripts/score_notes.py`).

| Modelo | Puntaje | Tiempo en CPU (reunión de 4 min) |
|---|---|---|
| 🥇 gemma3:4b | **19/19** | 84 s |
| 🥈 qwen3.5:4b | 18/19 | 76 s |
| 🥉 qwen3:4b | 17/19 | 77 s |
| qwen3.5:2b | 16/19 | 62 s |
| llama3.2:3b · granite4:3b | 15/19 | 54-68 s |
| qwen3.5:0.8b | 12/19 | 24 s |
| qwen2.5:3b · qwen2.5:1.5b · llama3.2:1b | ≤ 9/19 (versión anterior del prompt) | — |

En GPU, `qwen3.5:9b` (14/19) y `gemma3:12b` (13/19) **no superaron** a `gemma3:4b`: más grande no siempre es mejor.

Whisper en CPU, con voz real: base comete un **11.4 %** de errores en las palabras, small un **9.2 %** y large-v3-turbo un **4.5 %**.
</details>

## 📄 Ejemplo de nota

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

## Decisiones
- Usar Athena con workgroups y límites de escaneo; reevaluar Redshift en 3 meses.

## Pendientes
- [ ] **Martín**: Cotizar cursos y exámenes para 5 personas (fecha: viernes)
- [ ] **Yo**: Quitar el acceso público a dos buckets y documentar IAM (fecha: viernes)

## Preguntas abiertas
- ¿Hará falta más gente para migrar la tabla de clientes?

<details><summary>Transcripción</summary> … </details>
```

## 🖱️ Uso diario

- **Modo automático** (por defecto): no tienes que hacer nada; entra a la reunión y aparece la píldora.
- **Modo manual**: Notacora no vigila el micrófono. Pulsa **● Grabar** en la ventana o en el menú del icono, y **⏹** para terminar.
- **Icono junto al reloj** (Windows): un clic abre la ventana; con el botón derecho puedes grabar, cambiar de modo o salir. Se pone rojo al grabar y ámbar al crear la nota. Si no lo ves, está tras la flecha **^**: arrástralo a la barra para dejarlo fijo. En Linux, el modo manual muestra en su lugar un botón flotante.
- **Abrir Notacora**: acceso directo **Notacora** en el menú Inicio (o de aplicaciones). Muestra tus notas; si ya estaba abierta, trae su ventana al frente.
- **✎ Mis apuntes**: escribe durante la reunión; se guarda solo. **Tipo de reunión** (General, Seguimiento, Cliente, Entrevista…): cambia en qué se fija el resumen.
- **Corregir o añadir**: haz clic en el título, el resumen, las tareas, las decisiones o la transcripción y escribe. Se guarda solo; Ctrl+Z deshace. Si después rehaces el resumen, usa la transcripción corregida.
  - Al empezar una línea, `- ` crea una lista, `[] ` una tarea, `## ` un título y `### ` un subtítulo. `**texto**` o Ctrl+B lo pone en negrita.
  - Intro continúa la lista y, en un elemento vacío, sale de ella. Retroceso al principio quita el formato. Ctrl+Intro marca la tarea.
  - **Ctrl+E** abre la nota entera en Markdown, para cambiar también los datos de la cabecera (p. ej. los participantes).
- **Rehacer resumen…**: vuelve a resumir una nota guardada con otro tipo de reunión. Crea una nota nueva; la original no se toca.
- **⋯** en la píldora (o clic derecho): ver las notas, tipo de reunión, descartar la grabación, *detección automática*, ajustes o salir. La píldora solo aparece al grabar, procesar o avisar de algo.
- **⏸** pausa / **▶** reanuda · **⏹** detiene (no vuelve a grabar hasta que acabe esa reunión). La píldora se puede arrastrar y recuerda su sitio.
- Las dos barras bajo el tiempo son el volumen de **tu micrófono** (verde) y de **los demás** (azul).
- Al colgar muestra el progreso y luego **"✓ título"**: haz clic para leer la nota. Si algo falla, el aviso se queda hasta que pulses **Reintentar**; el audio sigue guardado.
- **Tus reuniones**: agrupadas por fecha, con búsqueda y un filtro (con tareas pendientes, últimos 7 o 30 días). Cada nota tiene pestañas para el resumen, las tareas, las decisiones y la transcripción.
- **Con teclado**: flechas para recorrer las notas, Ctrl+F para buscar, Tab y Espacio para marcar pendientes.
- Las notas quedan en `Documentos/Reuniones`. Si Documentos se sincroniza con la nube (p. ej. OneDrive), se usa `Reuniones` en tu carpeta de usuario para que no salgan de tu equipo.
- Si falla una pista de audio, la píldora avisa: **⚠ Sin tu voz** (micrófono) o **⚠ Solo tu voz** (audio del sistema). **⚠ Mic mudo** significa que el micrófono no ha dado señal en 15 s.
- Si Notacora se cierra de golpe o falla el procesamiento, la reunión se recupera al volver a abrirla (hasta 3 intentos).

```
python -m escriba modo        # ver el modo actual · `modo manual` / `modo auto` para cambiarlo
python -m escriba test        # diagnóstico: audio, detección y modelos
python -m escriba acceso      # crea el acceso directo del menú Inicio / de aplicaciones
python -m escriba uninstall   # quita el arranque automático (y, si quieres, los datos)
```
<sub>Usa el Python del entorno: `.venv\Scripts\python.exe` en Windows, `.venv/bin/python` en Linux.</sub>

## ⚙️ Configuración

Lo habitual (nombre, carpeta, idioma, detección, arranque) se cambia en **Ajustes**. El resto, en `config.json`, que está en la carpeta de datos: `%LOCALAPPDATA%\Escriba` en Windows, `~/.local/share/escriba` en Linux.

| Clave | Para qué |
|---|---|
| `user_name` | tu nombre en las notas, en lugar de "Yo" |
| `theme` | Colores: blanco con `verde` (por defecto), `cielo` (azul), `lavanda` (morado), `durazno` (terracota) o `claro` (gris), u `oscuro`. También en Ajustes |
| `auto_detect` | `true` = detectar reuniones solo · `false` = modo manual, solo con el botón **● Grabar** (se aplica sin reiniciar) |
| `notes_dir`, `format` | dónde y en qué formato (`md` / `txt`) se guardan las notas |
| `apps`, `detect_browsers` | qué apps cuentan como reunión; el navegador (Meet/Teams web) es opcional |
| `start_after_seconds`, `stop_after_seconds` | cuánto esperar para empezar y para terminar |
| `whisper.model`, `whisper.language` | modelo de Whisper; `null` = detectar el idioma, `"es"` = fijar español |
| `llm.model`, `llm.fallback_model`, `llm.num_ctx` | modelo de Ollama, respaldo si falta RAM, tamaño de contexto |
| `cloud` | modelo por internet para los resúmenes; se elige en Ajustes. La clave no está aquí, sino en `keys.json` |
| `template` | tipo de reunión por defecto; ver más abajo |
| `keep_audio` | conservar el audio de cada reunión |

## 📋 Tipos de reunión

Elige el tipo antes, durante o después de la reunión (**Rehacer resumen…** crea otra nota sin tocar la original). Vienen incluidos: general, seguimiento, planificación de tareas, inicio de proyecto, uno a uno, recursos humanos, entrevista, cliente, lluvia de ideas, retrospectiva, soporte, dirección y clase.

Con **Editar…** cambias cualquiera o creas los tuyos:

- **Con apartados:** decides los títulos, la extensión, si quieres decisiones, pendientes y preguntas, y qué instrucciones recibe el modelo.
- **Formato libre:** escribes el prompt completo y la nota sale como tú digas.

Se guardan en la carpeta `templates` de los datos de Notacora, un JSON por tipo, así que puedes copiarlos a otro equipo:

```json
{"name": "Reunión de obra", "sections": ["Avance", "Material", "Seguridad"], "focus": "Anota siempre las cantidades."}
```

## 🔐 Privacidad y aviso legal

Por defecto todo se procesa en tu equipo y nada se envía a internet (si eliges una carpeta de notas sincronizada, como OneDrive, ese servicio sí las subirá). Solo se descargan los modelos.

**Si eliges un modelo por internet** (Ajustes → Modelo de resumen → Cambiar…), la transcripción, tus apuntes y tu nombre se envían a ese servicio, con sus condiciones y sus precios. El audio nunca sale de tu equipo. Si el servicio falla, el resumen se hace con el modelo local y Notacora te avisa. La clave se guarda aparte de la configuración: cifrada para tu usuario en Windows y, en Linux, en un archivo que solo tú puedes leer.

**Grabar una reunión puede requerir el consentimiento de los participantes** según tu país y tu empresa: avisa antes de grabar.

## 🛠️ Desarrollo

```bash
pip install pytest && python -m pytest tests          # pruebas (corren en CI en Windows y Linux)
python scripts/bench_llm.py --cpu gemma3:4b qwen3.5:2b # comparar modelos con las reuniones de prueba
python scripts/score_notes.py bench_out               # puntuar los resultados
```

El instalador de Windows se crea con `installer/build.ps1` (requiere Inno Setup 6). Para publicar una versión, cambia `__version__` en `escriba/__init__.py` y sube la etiqueta `vX.Y.Z`: GitHub lo compila, lo prueba y lo publica en Releases.

Por dentro, el paquete y la carpeta de datos se siguen llamando `escriba`, el primer nombre de la app.

¿Ideas o errores? Abre un [issue](https://github.com/zRoys/NotesMeeting/issues). Los pull requests son bienvenidos.

## 👤 Autor

<table>
  <tr>
    <td align="center">
      <a href="https://github.com/zRoys">
        <img src="https://github.com/zRoys.png?size=120" width="96" alt="zRoys"><br>
        <b>@zRoys</b>
      </a>
    </td>
    <td>
      Creado por <a href="https://github.com/zRoys"><b>zRoys</b></a>.<br>
      Si te sirve, deja una ⭐ en el repo: ayuda a que más gente lo encuentre.
    </td>
  </tr>
</table>

<sub>Licencia <a href="LICENSE">MIT</a> · Notacora no está afiliada a Microsoft, Zoom, Notion ni a ninguna de las apps mencionadas.</sub>

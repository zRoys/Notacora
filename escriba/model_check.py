"""Comprueba que un modelo sirve para escribir notas antes de guardarlo como elegido."""
from __future__ import annotations

import json
import shutil

import psutil

from . import llm, ollama_install
from .cloud import SMALL_CTX, Cloud, CloudError
from .config import DATA_DIR
from .profiles import LLM_CATALOG

# Conversación inventada: en la prueba no se usa ninguna reunión del usuario.
SAMPLE = ["[00:01] Yo: Revisamos el calendario del proyecto.", "[00:05] Otros: Decidimos entregar el viernes.",
          "[00:09] Yo: Yo preparo el informe para el jueves."]


class Cancelled(Exception):
    pass


def _try(client, num_ctx: int) -> None:
    data, _ = llm.make_notes(client, SAMPLE, "es", "", "2026-01-15 10:00", 60, num_ctx)
    if not llm.has_content(data):
        raise CloudError("El modelo respondió, pero no sabe seguir el formato de las notas. Prueba otro")


def check_cloud(ccfg: dict, key: str) -> None:
    if not ccfg.get("model"):
        raise CloudError("Elige un modelo")
    _try(Cloud(ccfg, key), SMALL_CTX)


def local_config(lcfg: dict) -> dict:
    """La conexión con Ollama; si en la instalación se eligió no usarlo, busca uno disponible."""
    if lcfg.get("mode") != "none":
        return lcfg
    if ollama_install.is_installed():
        return {**lcfg, "mode": "portable", "url": ollama_install.PORTABLE_URL,
                "binary": str(ollama_install.binary_path()), "models_dir": str(ollama_install.OLLAMA_MODELS_DIR)}
    if llm.find_binary({}):
        return {**lcfg, "mode": "native", "url": "http://127.0.0.1:11434", "binary": llm.find_binary({}), "models_dir": ""}
    raise CloudError("Ollama no está instalado. Abre «Configurar Notacora» o ejecuta: python -m escriba setup")


def local_names(server: llm.Ollama) -> list[str]:
    """Instalados primero; después, los recomendados."""
    names = [m for m in server.installed() if not is_remote(m)]
    return names + [m for m in LLM_CATALOG if m not in names]


def is_remote(model: str) -> bool:
    """Ollama también ofrece modelos que corren en sus servidores («…-cloud»)."""
    return model.lower().endswith(("-cloud", ":cloud"))


def check_local(server: llm.Ollama, model: str, on_cpu: bool, progress, cancelled) -> dict:
    """Descarga el modelo si falta y lo prueba. Devuelve lo que hay que guardar en config["llm"]."""
    if not model:
        raise CloudError("Elige un modelo")
    if is_remote(model):
        raise CloudError("Ese modelo de Ollama no corre en tu equipo, sino en sus servidores. Elige otro")
    ram = psutil.virtual_memory().total / 1024**3

    def fits(size: float) -> None:
        if on_cpu and size / 1024**3 > ram * 0.8:
            raise CloudError(f"Ese modelo ocupa {size / 1e9:.1f} GB y tu equipo tiene {ram:.0f} GB de memoria. Elige uno más pequeño")

    def step(ev: dict) -> None:
        if cancelled():
            raise Cancelled
        total, done = ev.get("total") or 0, ev.get("completed") or 0
        fits(total)
        if total - done > shutil.disk_usage(DATA_DIR).free - 1e9:
            raise CloudError("No hay espacio en el disco para ese modelo")
        if total:
            progress(f"Descargando {model}: {done / 1e9:.1f} de {total / 1e9:.1f} GB")

    if not server.has_model(model):
        progress(f"Descargando {model}…")
        try:
            server.pull(model, step)
        except (CloudError, Cancelled):
            raise
        except Exception as e:  # noqa: BLE001
            if isinstance(e, OSError) and not hasattr(e, "code"):
                raise CloudError("Se cortó la descarga. Revisa tu conexión y vuelve a intentarlo") from e
            raise CloudError(f"Ollama no pudo descargar «{model}». Revisa el nombre en ollama.com/library") from e
    size = server.installed().get(model) or server.installed().get(f"{model}:latest") or 0
    fits(size)
    if cancelled():
        raise Cancelled
    progress("Probando el modelo…")
    thinks = server.can_think(model)
    _try(llm.Ollama({**server.cfg, "model": model, "thinks": {model: thinks}}), 4096)
    return {**{k: server.cfg[k] for k in ("mode", "url", "binary", "models_dir") if k in server.cfg},
            "model": model, "custom": True, "thinks": {model: thinks}, "ram": {model: round(size / 1024**3 + 0.6, 1)}}


def explain(e: Exception) -> str:
    if isinstance(e, CloudError):
        return str(e)
    detail = ""
    if hasattr(e, "read"):
        try:
            detail = json.loads(e.read()).get("error", "")
        except Exception:  # noqa: BLE001
            pass
    if "memory" in f"{e} {detail}".lower():
        return "No hay memoria libre para ese modelo. Cierra programas o elige uno más pequeño"
    return f"No funcionó: {detail or e}"[:200]

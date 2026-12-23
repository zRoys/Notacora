"""Modelos por internet, opcionales: cualquier servicio compatible con la API de chat de OpenAI.

Solo se les envía el texto de la reunión; el audio se transcribe siempre en el equipo.
"""
from __future__ import annotations

import copy
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import get_logger

log = get_logger("cloud")

PROVIDERS = {  # clave: nombre, dirección de la API y dónde se consigue la clave
    "openrouter": ("OpenRouter (cientos de modelos)", "https://openrouter.ai/api/v1", "https://openrouter.ai/keys"),
    "openai": ("OpenAI (ChatGPT)", "https://api.openai.com/v1", "https://platform.openai.com/api-keys"),
    "anthropic": ("Anthropic (Claude)", "https://api.anthropic.com/v1", "https://platform.claude.com/keys/api-keys"),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "https://aistudio.google.com/apikey"),
    "groq": ("Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    "mistral": ("Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys"),
    "custom": ("Otro compatible con OpenAI", "", ""),
}
NUM_CTX = 48000  # tokens por petición: una reunión de 2-3 horas cabe entera
SMALL_CTX = 8192  # para servidores propios y modelos con menos contexto: se resume por partes
MAX_TOKENS, MAX_TOKENS_RETRY = 8000, 32000  # los modelos que razonan gastan parte antes de escribir
TIMEOUT = 300
_NOT_CHAT = re.compile(r"embed|whisper|tts|image|dall-e|moderation|transcri|realtime|audio|speech|sora|veo|imagen|ocr", re.I)


class CloudError(RuntimeError):
    """Mensaje listo para enseñar al usuario. `rejected`: el servicio no aceptó la petición; quizá era muy larga."""

    rejected = False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # seguirla podría entregar la clave a otro servidor
        return None


def is_loopback(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")


def normalize_url(url: str) -> str:
    url = url.strip().rstrip("/").removesuffix("/chat/completions").rstrip("/")
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
    if not host or parts.scheme not in ("http", "https"):
        raise CloudError("Escribe la dirección completa, por ejemplo https://servidor.com/v1")
    if parts.scheme == "http" and not is_loopback(url):
        raise CloudError("La dirección debe empezar por https: con http tu clave y el texto viajarían sin cifrar")
    return url if parts.path else url + "/v1"


def label(ccfg: dict) -> str:
    """Nombre corto del servicio elegido, para la interfaz."""
    if ccfg.get("provider") == "custom":
        return urllib.parse.urlsplit(ccfg.get("url", "")).hostname or "otro servicio"
    return PROVIDERS[ccfg["provider"]][0].split(" (")[0]


def _strict(schema: dict) -> dict:
    """El modo estricto exige que cada objeto prohíba propiedades de más."""
    schema = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)

    walk(schema)
    return schema


def extract_json(text: str) -> str:
    """Sin esquema obligatorio, algunos modelos rodean el JSON con explicaciones o ```."""
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if 0 <= start < end else text


class Cloud:
    """La misma interfaz que llm.Ollama en lo que usa make_notes."""

    def __init__(self, ccfg: dict, key: str):
        self.provider, self.model, self.key = ccfg["provider"], ccfg.get("model", ""), key.strip()
        if self.provider not in PROVIDERS:
            raise CloudError(f"Servicio desconocido: {self.provider}")
        self.url = PROVIDERS[self.provider][1] or normalize_url(ccfg.get("url", ""))
        self.name = label(ccfg)
        if not self.key and not is_loopback(self.url):
            raise CloudError(f"Falta la clave de {self.name}")
        if not (self.key.isascii() and self.key.isprintable()):
            raise CloudError("La clave tiene caracteres extraños: cópiala de nuevo")
        handlers = [_NoRedirect()] + ([urllib.request.ProxyHandler({})] if is_loopback(self.url) else [])
        self._open = urllib.request.build_opener(*handlers).open

    def _request(self, path: str, body: dict | None = None, timeout: int = TIMEOUT) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "Escriba"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        if self.provider == "anthropic" and body is None:  # su lista de modelos solo existe en la API propia
            headers.pop("Authorization")
            headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body else None, headers=headers)
        with self._open(req, timeout=timeout) as r:
            data = json.loads(r.read())
        if not isinstance(data, dict):
            raise ValueError("respuesta inesperada")
        return data

    def _explain(self, e: Exception) -> CloudError:
        if isinstance(e, CloudError):
            return e
        if isinstance(e, urllib.error.HTTPError):
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")
                err = json.loads(detail)
                err = (err[0] if isinstance(err, list) else err).get("error", {})
                detail = err.get("message", "") if isinstance(err, dict) else str(err)
            except Exception:  # noqa: BLE001  (no era JSON: queda el texto)
                pass
            if self.key:
                detail = detail.replace(self.key, "***")
            log.error("%s respondió %s: %s", self.name, e.code, detail[:300])
            text = {401: "la clave no es válida", 402: "no queda saldo en tu cuenta",
                    403: "la clave no tiene permiso para usar este modelo", 404: f"no existe el modelo «{self.model}»",
                    413: "la reunión es demasiado larga para este modelo",
                    429: "has llegado al límite de uso o no queda saldo"}.get(e.code)
            if text is None:
                text = "el servicio tiene problemas ahora" if e.code >= 500 else f"error {e.code}. {detail[:160]}"
            error = CloudError(f"{self.name}: {text}")
            error.rejected = e.code in (400, 413, 422)
            return error
        log.error("%s: %s", self.name, e)
        if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
            return CloudError(f"{self.name} tardó demasiado en responder")
        if isinstance(e, OSError):
            return CloudError(f"No se pudo conectar con {self.name}. Revisa tu conexión")
        return CloudError(f"{self.name} dio una respuesta que no se entiende")

    def _post(self, body: dict) -> dict:
        for wait in (3, 10, None):  # saturado o caído un momento: insistir un poco
            try:
                return self._request("/chat/completions", body)
            except urllib.error.HTTPError as e:
                if wait is None or e.code not in (429, 500, 502, 503, 504, 529):
                    raise
                after = e.headers.get("Retry-After", "")
                time.sleep(min(int(after), 60) if after.isdigit() else wait)
        raise AssertionError

    def models(self) -> list[str]:
        try:
            data = self._request("/models" + ("?limit=1000" if self.provider == "anthropic" else ""), timeout=20)
            ids = {str(m["id"]).removeprefix("models/") for m in data["data"]}
        except Exception as e:  # noqa: BLE001
            raise self._explain(e) from None
        return sorted(i for i in ids if not _NOT_CHAT.search(i))

    def chat(self, system: str, user: str, schema: dict | None, num_ctx: int,
             num_predict: int, options: dict | None = None, **_) -> tuple[str, dict]:
        cap = "max_completion_tokens" if self.provider == "openai" else "max_tokens"
        in_prompt = system if schema is None else (
            f"{system}\n\nReply with only one JSON object, no other text, matching this JSON Schema:\n{json.dumps(schema)}")

        def body(strict: bool, tokens: int | None) -> dict:
            out = {"model": self.model, "messages": [{"role": "system", "content": system if strict else in_prompt},
                                                     {"role": "user", "content": user}]}
            if tokens:
                out[cap] = tokens
            if strict:
                out["response_format"] = {"type": "json_schema", "json_schema": {
                    "name": "meeting_notes", "strict": True, "schema": _strict(schema)}}
            return out

        # De lo más fiable a lo más compatible: no todos los modelos admiten esquema o ese límite.
        attempts = ([(True, MAX_TOKENS)] if schema is not None else []) + [(False, MAX_TOKENS), (False, None)]
        try:
            for i, (strict, tokens) in enumerate(attempts):
                try:
                    r = self._post(body(strict, tokens))
                    if r["choices"][0].get("finish_reason") == "length" and tokens:
                        r = self._post(body(strict, MAX_TOKENS_RETRY))
                    break
                except urllib.error.HTTPError as e:
                    if e.code not in (400, 422) or i + 1 == len(attempts):
                        raise
                    log.info("%s no acepta la petición %d (%s); se prueba otra más simple", self.name, i + 1, e.code)
            choice = r["choices"][0]
            text = choice["message"].get("content")
        except Exception as e:  # noqa: BLE001
            raise self._explain(e) from None
        if not text or choice.get("finish_reason") == "length":
            raise CloudError(f"{self.name}: «{self.model}» no terminó la respuesta. Prueba otro modelo")
        usage = r.get("usage") or {}
        stats = {"prompt_eval_count": usage.get("prompt_tokens", 0), "eval_count": usage.get("completion_tokens", 0)}
        return (extract_json(text) if schema is not None else text), stats

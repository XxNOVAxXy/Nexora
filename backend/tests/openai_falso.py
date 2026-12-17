"""Servidor HTTP que simula la API de OpenAI (``api.openai.com``) para las pruebas del proveedor «OpenAI».

Sigue la forma documentada (developers.openai.com, consultada el 2026-12-17: responses/create, models/list,
guides/error-codes, guides/reasoning). Lo que la documentación no fija al carácter (el texto exacto de los mensajes de
error) es una suposición del simulador. ``openai_ia`` se apunta aquí con ``OPENAI_BASE_URL``; nunca contacta a OpenAI.

- ``GET /v1/models``: ``{"object": "list", "data": modelos}``. ``estado_lista`` != 200 responde ese error.
- ``POST /v1/responses``: responde lo que diga ``guion[modelo]`` (lista que se consume en orden; el último paso se
  repite). Cada paso es ``200``, un estado de error (400, 401, 403, 404, 429, 500, 503…), ``(429, code)`` (429 con ese
  ``error.code``), ``("lento", s)``, ``("incompleta", razon)`` (200 con ``status: incomplete``) o ``("negativa",)`` (200
  con un bloque ``refusal``). Un modelo sin guion responde 404 ``model_not_found``.
- ``peticiones``: (método, ruta, Authorization) de cada petición; ``cuerpos``: los JSON recibidos. Las pruebas usan llaves
  de mentira; ninguna es real.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

# SUPUESTO: tipos y códigos tomados de guides/error-codes; los textos son del simulador.
ERRORES = {
    400: ("invalid_request_error", None, "Invalid value for 'text.format': parameter not supported."),
    401: ("invalid_request_error", "invalid_api_key", "Incorrect API key provided."),
    403: ("invalid_request_error", "unsupported_country_region_territory", "Country, region, or territory not supported"),
    404: ("invalid_request_error", "model_not_found", "The model {modelo} does not exist or you do not have access to it."),
    429: ("rate_limit_error", "rate_limit_exceeded", "Rate limit reached for requests"),
    500: ("server_error", None, "The server had an error while processing your request."),
    503: ("service_unavailable_error", "server_is_overloaded", "Model temporarily overloaded."),
}


def modelo(ident: str, owned_by: str = "openai", shutdown_date: str | None = None) -> dict[str, Any]:
    return {"id": ident, "object": "model", "created": 1765929600, "owned_by": owned_by, "shutdown_date": shutdown_date}


class ServidorOpenAIFalso:
    def __init__(self, modelos: list[dict[str, Any]] | None = None, respuesta: str = '{"ok": true}') -> None:
        self.modelos = modelos if modelos is not None else []
        self.guion: dict[str, list[Any]] = {}
        self.respuesta = respuesta
        self.peticiones: list[tuple[str, str, str]] = []
        self.cuerpos: list[dict[str, Any]] = []
        self.estado_lista = 200
        self._lock = threading.Lock()
        falso = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def _responder(self, estado: int, cuerpo: dict[str, Any]) -> None:
                datos = json.dumps(cuerpo).encode("utf-8")
                self.send_response(estado)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(datos)))
                self.send_header("x-request-id", "req_falso_0001")
                self.end_headers()
                self.wfile.write(datos)

            def _error(self, estado: int, nombre: str = "", codigo: str | None = None) -> None:
                tipo, codigo_base, mensaje = ERRORES.get(estado, ("server_error", None, "Error"))
                codigo = codigo or codigo_base
                if codigo in {"insufficient_quota", "credit_balance_exhausted"}:
                    tipo, mensaje = "insufficient_quota", "You exceeded your current quota, please check your plan and billing details."
                self._responder(estado, {"error": {"message": mensaje.format(modelo=nombre), "type": tipo, "param": None, "code": codigo}})

            def _anotar(self, metodo: str, ruta: str) -> None:
                with falso._lock:
                    falso.peticiones.append((metodo, ruta, self.headers.get("Authorization", "")))

            def do_GET(self) -> None:  # noqa: N802
                ruta = urlsplit(self.path).path
                self._anotar("GET", ruta)
                if ruta != "/v1/models":
                    self._error(404)
                    return
                if falso.estado_lista != 200:
                    self._error(falso.estado_lista)
                    return
                self._responder(200, {"object": "list", "data": falso.modelos})

            def do_POST(self) -> None:  # noqa: N802
                ruta = urlsplit(self.path).path
                self._anotar("POST", ruta)
                largo = int(self.headers.get("Content-Length") or 0)
                try:
                    cuerpo = json.loads(self.rfile.read(largo).decode("utf-8")) if largo else {}
                except ValueError:
                    cuerpo = {}
                with falso._lock:
                    falso.cuerpos.append(cuerpo)
                if ruta != "/v1/responses":
                    self._error(404)
                    return
                nombre = str(cuerpo.get("model") or "")
                with falso._lock:
                    pasos = falso.guion.get(nombre)
                    paso: Any = 404 if not pasos else (pasos.pop(0) if len(pasos) > 1 else pasos[0])
                estado, incompleta, contenido = "completed", None, [{"type": "output_text", "text": falso.respuesta, "annotations": []}]
                if isinstance(paso, tuple) and paso[0] == "lento":
                    time.sleep(paso[1])
                    paso = 200
                elif isinstance(paso, tuple) and paso[0] == "incompleta":
                    estado, incompleta, paso = "incomplete", {"reason": paso[1]}, 200
                    contenido = [{"type": "output_text", "text": falso.respuesta[: len(falso.respuesta) // 2], "annotations": []}]
                elif isinstance(paso, tuple) and paso[0] == "negativa":
                    contenido, paso = [{"type": "refusal", "refusal": "I can't help with that."}], 200
                elif isinstance(paso, tuple):
                    self._error(int(paso[0]), nombre, paso[1])
                    return
                if paso != 200:
                    self._error(int(paso), nombre)
                    return
                self._responder(200, {"id": "resp_falso", "object": "response", "status": estado, "incomplete_details": incompleta, "model": nombre,
                                      "output": [{"type": "reasoning", "id": "rs_falso", "summary": []},
                                                 {"type": "message", "id": "msg_falso", "role": "assistant", "status": "completed", "content": contenido}],
                                      "usage": {"input_tokens": 321, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 40,
                                                "output_tokens_details": {"reasoning_tokens": 28}, "total_tokens": 361}})

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._servidor.daemon_threads = True
        self._hilo = threading.Thread(target=self._servidor.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._servidor.server_address[1]}"

    def llamadas_respuestas(self) -> list[str]:
        """Modelos a los que se mandó ``POST /v1/responses``, en orden."""
        posts = [p for p in self.peticiones if p[0] == "POST"]
        return [str(c.get("model")) for p, c in zip(posts, self.cuerpos) if p[1] == "/v1/responses"]

    def __enter__(self) -> "ServidorOpenAIFalso":
        self._hilo.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

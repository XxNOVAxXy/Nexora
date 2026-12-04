"""Servidor HTTP que simula la API de Anthropic (``api.anthropic.com``) para las pruebas del proveedor «Claude».

Sigue la forma documentada (platform.claude.com/docs: api/models/list, api/messages, api/errors). Lo que la
documentación no fija al carácter (el texto exacto de algunos mensajes de error) es una suposición del simulador y se
marca como tal. ``anthropic_ia`` se apunta aquí con ``ANTHROPIC_BASE_URL``; nunca contacta a Anthropic.

- ``GET /v1/models``: ``modelos`` en páginas de ``por_pagina`` (respeta ``limit`` y ``after_id``; ``has_more``,
  ``first_id``, ``last_id``). ``estado_lista`` != 200 responde ese error.
- ``POST /v1/messages``: responde lo que diga ``guion[modelo]`` (lista que se consume en orden; el último paso se
  repite). Cada paso es ``200``, un estado de error (400, 401, 403, 404, 413, 429, 500, 503, 529…), ``("lento", s)`` o
  ``("stop", razon)`` (200 con ese ``stop_reason``). Un modelo sin guion responde 404 ``not_found_error``.
- Además, como la API real: una ``anthropic-version`` fuera de ``versiones`` → 400 (mensaje SUPUESTO que nombra la
  cabecera) y ``temperature`` con la versión ``2026-10-21`` → 400 (el 400 está documentado; el texto es SUPUESTO).
- ``peticiones``: (método, ruta, x-api-key, anthropic-version) de cada petición; ``cuerpos``: los JSON recibidos.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

TIPOS = {400: "invalid_request_error", 401: "authentication_error", 402: "billing_error", 403: "permission_error", 404: "not_found_error",
         413: "request_too_large", 429: "rate_limit_error", 500: "api_error", 503: "api_error", 504: "timeout_error", 529: "overloaded_error"}
MENSAJES = {
    400: "messages.0.content: invalid parameter",
    401: "invalid x-api-key",
    403: "Your API key does not have permission to use the specified resource.",
    404: "model: {modelo}",
    413: "Request exceeds the maximum allowed number of bytes.",
    429: "Number of request tokens has exceeded your per-minute rate limit.",
    500: "Internal server error",
    503: "Service unavailable",
    529: "Overloaded",
}


def capacidades(imagen: bool = True, pdf: bool = True, json_ok: bool = True) -> dict[str, Any]:
    return {"batch": {"supported": True}, "citations": {"supported": True}, "image_input": {"supported": imagen},
            "pdf_input": {"supported": pdf}, "structured_outputs": {"supported": json_ok}}


def modelo(ident: str, nombre: str | None = None, lifecycle: str = "active", **caps: bool) -> dict[str, Any]:
    return {"type": "model", "id": ident, "display_name": nombre or ident, "created_at": "2026-09-21T00:00:00Z", "lifecycle": lifecycle,
            "deprecated_at": None, "retires_at": None, "line": None, "max_input_tokens": 1000000, "max_tokens": 128000,
            "capabilities": capacidades(**caps)}


class ServidorAnthropicFalso:
    def __init__(self, modelos: list[dict[str, Any]] | None = None, respuesta: str = '{"ok": true}', por_pagina: int = 2) -> None:
        self.modelos = modelos if modelos is not None else []
        self.guion: dict[str, list[Any]] = {}
        self.respuesta = respuesta
        self.por_pagina = por_pagina
        self.versiones = {"2023-06-01", "2026-10-21"}
        self.mensaje_400 = MENSAJES[400]
        self.peticiones: list[tuple[str, str, str, str]] = []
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
                self.send_header("request-id", "req_falso_0001")
                self.end_headers()
                self.wfile.write(datos)

            def _error(self, estado: int, mensaje: str) -> None:
                self._responder(estado, {"type": "error", "error": {"type": TIPOS.get(estado, "api_error"), "message": mensaje}, "request_id": "req_falso_0001"})

            def _anotar(self, metodo: str, ruta: str) -> str:
                version = self.headers.get("anthropic-version", "")
                with falso._lock:
                    falso.peticiones.append((metodo, ruta, self.headers.get("x-api-key", ""), version))
                return version

            def _version_mala(self, version: str) -> bool:
                if version in falso.versiones:
                    return False
                # SUPUESTO: el texto exacto no está documentado; se asume que el 400 nombra la cabecera.
                self._error(400, f"anthropic-version: invalid version {version!r}")
                return True

            def do_GET(self) -> None:  # noqa: N802
                partes = urlsplit(self.path)
                version = self._anotar("GET", partes.path)
                if partes.path != "/v1/models":
                    self._error(404, "Not found")
                    return
                if self._version_mala(version):
                    return
                if falso.estado_lista != 200:
                    self._error(falso.estado_lista, MENSAJES.get(falso.estado_lista, "Error"))
                    return
                consulta = parse_qs(partes.query)
                limite = min(int((consulta.get("limit") or ["20"])[0]), falso.por_pagina)
                despues = (consulta.get("after_id") or [None])[0]
                ids = [m["id"] for m in falso.modelos]
                inicio = ids.index(despues) + 1 if despues in ids else 0
                pagina = falso.modelos[inicio:inicio + limite]
                self._responder(200, {"data": pagina, "has_more": inicio + limite < len(falso.modelos),
                                      "first_id": pagina[0]["id"] if pagina else None, "last_id": pagina[-1]["id"] if pagina else None})

            def do_POST(self) -> None:  # noqa: N802
                ruta = urlsplit(self.path).path
                version = self._anotar("POST", ruta)
                largo = int(self.headers.get("Content-Length") or 0)
                try:
                    cuerpo = json.loads(self.rfile.read(largo).decode("utf-8")) if largo else {}
                except ValueError:
                    cuerpo = {}
                with falso._lock:
                    falso.cuerpos.append(cuerpo)
                if ruta != "/v1/messages":
                    self._error(404, "Not found")
                    return
                if self._version_mala(version):
                    return
                if "temperature" in cuerpo and version == "2026-10-21":
                    # Documentado: en 2026-10-21 temperature da 400 en todos los modelos. El texto es SUPUESTO.
                    self._error(400, "temperature: This parameter is not supported in API version 2026-10-21.")
                    return
                nombre = str(cuerpo.get("model") or "")
                with falso._lock:
                    pasos = falso.guion.get(nombre)
                    paso: Any = 404 if not pasos else (pasos.pop(0) if len(pasos) > 1 else pasos[0])
                stop = "end_turn"
                if isinstance(paso, tuple) and paso[0] == "lento":
                    time.sleep(paso[1])
                    paso = 200
                elif isinstance(paso, tuple) and paso[0] == "stop":
                    stop, paso = paso[1], 200
                if paso != 200:
                    mensaje = falso.mensaje_400 if paso == 400 else MENSAJES.get(int(paso), "Error").format(modelo=nombre)
                    self._error(int(paso), mensaje)
                    return
                self._responder(200, {"id": "msg_falso", "type": "message", "role": "assistant", "model": nombre,
                                      "content": [{"type": "text", "text": falso.respuesta}], "stop_reason": stop, "stop_sequence": None,
                                      "usage": {"input_tokens": 321, "output_tokens": 12}})

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._servidor.daemon_threads = True
        self._hilo = threading.Thread(target=self._servidor.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._servidor.server_address[1]}"

    def llamadas_mensajes(self) -> list[str]:
        """Modelos a los que se mandó ``POST /v1/messages``, en orden."""
        return [str(c.get("model")) for (metodo, ruta, _, _), c in zip([p for p in self.peticiones if p[0] == "POST"], self.cuerpos) if ruta == "/v1/messages"]

    def __enter__(self) -> "ServidorAnthropicFalso":
        self._hilo.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

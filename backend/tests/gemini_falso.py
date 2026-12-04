"""Servidor HTTP que simula la API de Gemini (``generativelanguage.googleapis.com``) para las pruebas.

El SDK real (google-genai) se apunta aquí con ``GEMINI_BASE_URL``; así se prueba el camino completo: la petición HTTP,
la traducción de errores del SDK, los reintentos, los modelos de respaldo y el registro de llamadas. Nunca contacta a
Google.

- ``GET  /<version>/models``: la lista ``modelos`` ({id, nombre, acciones}).
- ``POST /<version>/models/<modelo>:generateContent``: responde lo que diga ``guion[modelo]`` (una lista que se consume en
  orden; el último paso se repite). Cada paso es ``200`` (texto JSON ``respuesta``), un estado de error (401, 403, 404,
  429, 503…) o ``("lento", segundos)``. Un modelo sin guion responde 404 «no longer available to new users».
- ``peticiones``: (método, ruta, llave) de cada petición, para revisar qué se llamó. ``cuerpos`` guarda los cuerpos.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ESTADOS = {400: "INVALID_ARGUMENT", 401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "NOT_FOUND", 429: "RESOURCE_EXHAUSTED", 500: "INTERNAL",
           503: "UNAVAILABLE"}
MENSAJES = {
    # Google responde 400 INVALID_ARGUMENT (razón API_KEY_INVALID) a una llave con formato válido pero que no existe.
    400: "API key not valid. Please pass a valid API key.",
    401: "API key not valid. Please pass a valid API key.",
    403: "Permission denied: API key not valid for this project.",
    404: "This model models/{modelo} is no longer available to new users. Please update your code to use a newer model.",
    429: "Resource has been exhausted (e.g. check quota).",
    500: "An internal error has occurred.",
    503: "The model is overloaded. Please try again later.",
}


class ServidorGeminiFalso:
    def __init__(self, modelos: list[dict[str, Any]] | None = None, respuesta: str = '{"codigo": "OK"}') -> None:
        self.modelos = modelos if modelos is not None else []
        self.guion: dict[str, list[Any]] = {}
        self.respuesta = respuesta
        self.peticiones: list[tuple[str, str, str]] = []
        self.cuerpos: list[str] = []
        self.estado_lista: int = 200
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
                self.end_headers()
                self.wfile.write(datos)

            def _error(self, estado: int, modelo: str = "") -> None:
                self._responder(estado, {"error": {"code": estado, "message": MENSAJES.get(estado, "Error").format(modelo=modelo),
                                                   "status": ESTADOS.get(estado, "UNKNOWN")}})

            def _llave(self) -> str:
                return self.headers.get("x-goog-api-key", "")

            def do_GET(self) -> None:  # noqa: N802
                ruta = self.path.split("?", 1)[0]
                with falso._lock:
                    falso.peticiones.append(("GET", ruta, self._llave()))
                if not ruta.endswith("/models"):
                    self._error(404)
                    return
                if falso.estado_lista != 200:
                    self._error(falso.estado_lista)
                    return
                self._responder(200, {"models": [{"name": f"models/{m['id']}", "displayName": m.get("nombre", m["id"]), "version": "001",
                                                  "inputTokenLimit": 1048576, "outputTokenLimit": 65536,
                                                  "supportedGenerationMethods": m.get("acciones", ["generateContent", "countTokens"])}
                                                 for m in falso.modelos]})

            def do_POST(self) -> None:  # noqa: N802
                ruta = self.path.split("?", 1)[0]
                largo = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(largo).decode("utf-8", "replace") if largo else ""
                modelo = ruta.rsplit("/", 1)[-1].split(":", 1)[0]
                with falso._lock:
                    falso.peticiones.append(("POST", ruta, self._llave()))
                    falso.cuerpos.append(cuerpo)
                    pasos = falso.guion.get(modelo)
                    paso: Any = 404 if not pasos else (pasos.pop(0) if len(pasos) > 1 else pasos[0])
                if isinstance(paso, tuple) and paso[0] == "lento":
                    time.sleep(paso[1])
                    paso = 200
                if paso != 200:
                    self._error(int(paso), modelo)
                    return
                self._responder(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": falso.respuesta}]}, "finishReason": "STOP"}],
                                      "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 8, "thoughtsTokenCount": 3, "totalTokenCount": 131},
                                      "modelVersion": modelo})

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._servidor.daemon_threads = True
        self._hilo = threading.Thread(target=self._servidor.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._servidor.server_address[1]}"

    def llamadas_generar(self) -> list[str]:
        """Modelos a los que se pidió generar contenido, en orden."""
        return [ruta.rsplit("/", 1)[-1].split(":", 1)[0] for metodo, ruta, _ in self.peticiones if metodo == "POST"]

    def __enter__(self) -> "ServidorGeminiFalso":
        self._hilo.start()
        return self

    def __exit__(self, *_args: Any) -> None:
        self._servidor.shutdown()
        self._servidor.server_close()

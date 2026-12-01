"""Usuarios y sesiones del login. Implementación JSON (``NEXORA_ALMACEN=json``); la de base de datos está en ``db.py``.

Usuario (mismo formato en las dos implementaciones; fechas ISO UTC)::

    id, usuario (minúsculas), nombre, correo (con él se inicia sesión: único, sin espacios, en minúsculas),
    rol (admin | operador), activo, hash_contrasena (argon2), ultimo_acceso, creado, actualizado, intentos_fallidos,
    bloqueado_hasta, totp_secreto (cifrado), totp_activo, totp_ultimo_paso, codigos_respaldo (sha256 de cada código),
    superadmin (el primer administrador), eliminado_en (borrado lógico: el renglón se queda para la bitácora)

Sesión::

    token_hash (sha256 del token de la cookie), usuario_id, estado (activa | falta_codigo | falta_configurar),
    creada, ultima_actividad, ip, agente

El usuario ``sistema`` no está aquí en modo JSON (en la base existe, inactivo): nunca puede iniciar sesión.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Protocol

from ..extracciones import escribir_atomico

logger = logging.getLogger("nexora.repos.usuarios")

CAMPOS_USUARIO = ("id", "usuario", "nombre", "correo", "rol", "activo", "hash_contrasena", "ultimo_acceso", "creado", "actualizado", "intentos_fallidos",
                  "bloqueado_hasta", "totp_secreto", "totp_activo", "totp_ultimo_paso", "codigos_respaldo", "superadmin", "eliminado_en")
CAMPOS_SESION = ("token_hash", "usuario_id", "estado", "creada", "ultima_actividad", "ip", "agente")


class UsuarioDuplicado(ValueError):
    """Ya existe un usuario con ese correo (``campo="correo"``) o con ese nombre de usuario (``campo="usuario"``)."""

    def __init__(self, campo: str = "usuario") -> None:
        self.campo = campo
        super().__init__("Ya existe un usuario con ese correo." if campo == "correo" else "Ya existe un usuario con ese nombre.")


def clave_correo(correo: Any) -> str:
    """El correo como se compara: sin espacios y en minúsculas ("" si no hay)."""
    return str(correo or "").strip().lower()


class RepoUsuarios(Protocol):
    """``listar``, ``obtener`` y ``por_usuario`` incluyen a los eliminados (el servicio decide qué hacer con ellos);
    ``por_correo`` no (su correo ya quedó libre)."""

    def listar(self) -> list[dict[str, Any]]: ...
    def obtener(self, usuario_id: str) -> dict[str, Any] | None: ...
    def por_usuario(self, usuario: str) -> dict[str, Any] | None: ...
    def por_correo(self, correo: str) -> dict[str, Any] | None: ...
    def buscar(self, texto: str, desplazamiento: int, limite: int) -> tuple[list[dict[str, Any]], int]: ...
    def crear(self, datos: dict[str, Any]) -> dict[str, Any]: ...
    def actualizar(self, usuario_id: str, cambios: dict[str, Any]) -> dict[str, Any] | None: ...


class RepoSesiones(Protocol):
    def crear(self, sesion: dict[str, Any]) -> None: ...
    def obtener(self, token_hash: str) -> dict[str, Any] | None: ...
    def actualizar(self, token_hash: str, cambios: dict[str, Any]) -> None: ...
    def borrar(self, token_hash: str) -> None: ...
    def borrar_de_usuario(self, usuario_id: str, excepto: str | None = None) -> int: ...
    def borrar_inactivas(self, antes_de: str) -> int: ...


def usuario_vacio() -> dict[str, Any]:
    return {"correo": None, "rol": "operador", "activo": True, "ultimo_acceso": None, "intentos_fallidos": 0, "bloqueado_hasta": None, "totp_secreto": None,
            "totp_activo": False, "totp_ultimo_paso": None, "codigos_respaldo": None, "superadmin": False, "eliminado_en": None}


class _ArchivoJson:
    def __init__(self, ruta: Path, clave: str) -> None:
        self.ruta = ruta
        self.clave = clave
        self._lock = threading.RLock()

    def _leer(self) -> list[dict[str, Any]]:
        if not self.ruta.exists():
            return []
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Un archivo dañado no se sobrescribe a ciegas: se avisa y no se usa.
            logger.error("El archivo %s esta danado; revisalo antes de seguir", self.ruta.name)
            raise
        return [item for item in datos.get(self.clave) or [] if isinstance(item, dict)]

    def _escribir(self, items: list[dict[str, Any]]) -> None:
        escribir_atomico(self.ruta, {"schema": 1, self.clave: items})


class UsuariosJson(_ArchivoJson):
    def __init__(self, ruta: Path) -> None:
        super().__init__(ruta, "usuarios")

    def listar(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._leer()]

    def obtener(self, usuario_id: str) -> dict[str, Any] | None:
        return next((item for item in self.listar() if str(item.get("id")) == str(usuario_id)), None)

    def por_usuario(self, usuario: str) -> dict[str, Any] | None:
        buscado = usuario.strip().lower()
        return next((item for item in self.listar() if str(item.get("usuario") or "").lower() == buscado), None)

    def por_correo(self, correo: str) -> dict[str, Any] | None:
        buscado = clave_correo(correo)
        if not buscado:
            return None
        return next((item for item in self.listar() if clave_correo(item.get("correo")) == buscado and not item.get("eliminado_en")), None)

    def buscar(self, texto: str, desplazamiento: int, limite: int) -> tuple[list[dict[str, Any]], int]:
        """Una página del tablero (sin eliminados, por id) y el total. ``texto`` se busca en el correo y el nombre."""
        buscado = (texto or "").strip().lower()
        vigentes = [u for u in self.listar() if not u.get("eliminado_en")]
        if buscado:
            vigentes = [u for u in vigentes if buscado in str(u.get("correo") or "").lower() or buscado in str(u.get("nombre") or "").lower()]
        vigentes.sort(key=lambda u: (int(u["id"]) if str(u.get("id")).isdigit() else 2**62, str(u.get("id"))))
        return vigentes[desplazamiento:desplazamiento + limite], len(vigentes)

    @staticmethod
    def _correo_ocupado(usuarios: list[dict[str, Any]], correo: Any, excepto: dict[str, Any] | None = None) -> bool:
        buscado = clave_correo(correo)
        return bool(buscado) and any(clave_correo(item.get("correo")) == buscado and item is not excepto for item in usuarios)

    def crear(self, datos: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            usuarios = self._leer()
            if any(str(item.get("usuario") or "").lower() == str(datos["usuario"]).lower() for item in usuarios):
                raise UsuarioDuplicado("usuario")
            if self._correo_ocupado(usuarios, datos.get("correo")):
                raise UsuarioDuplicado("correo")
            nuevo = {**usuario_vacio(), **{k: v for k, v in datos.items() if k in CAMPOS_USUARIO}}
            nuevo["id"] = str(max([int(item.get("id") or 0) for item in usuarios if str(item.get("id") or "").isdigit()] + [0]) + 1)
            usuarios.append(nuevo)
            self._escribir(usuarios)
            return dict(nuevo)

    def actualizar(self, usuario_id: str, cambios: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            usuarios = self._leer()
            encontrado = next((item for item in usuarios if str(item.get("id")) == str(usuario_id)), None)
            if encontrado is None:
                return None
            if "usuario" in cambios and any(str(item.get("usuario") or "").lower() == str(cambios["usuario"]).lower() and item is not encontrado for item in usuarios):
                raise UsuarioDuplicado("usuario")
            if "correo" in cambios and self._correo_ocupado(usuarios, cambios["correo"], excepto=encontrado):
                raise UsuarioDuplicado("correo")
            encontrado.update({k: v for k, v in cambios.items() if k in CAMPOS_USUARIO and k != "id"})
            self._escribir(usuarios)
            return dict(encontrado)


class SesionesJson(_ArchivoJson):
    def __init__(self, ruta: Path) -> None:
        super().__init__(ruta, "sesiones")

    def crear(self, sesion: dict[str, Any]) -> None:
        with self._lock:
            sesiones = self._leer()
            sesiones.append({k: sesion.get(k) for k in CAMPOS_SESION})
            self._escribir(sesiones)

    def obtener(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            return next((dict(item) for item in self._leer() if item.get("token_hash") == token_hash), None)

    def actualizar(self, token_hash: str, cambios: dict[str, Any]) -> None:
        with self._lock:
            sesiones = self._leer()
            for item in sesiones:
                if item.get("token_hash") == token_hash:
                    item.update({k: v for k, v in cambios.items() if k in CAMPOS_SESION and k != "token_hash"})
                    self._escribir(sesiones)
                    return

    def borrar(self, token_hash: str) -> None:
        with self._lock:
            sesiones = self._leer()
            restantes = [item for item in sesiones if item.get("token_hash") != token_hash]
            if len(restantes) != len(sesiones):
                self._escribir(restantes)

    def borrar_de_usuario(self, usuario_id: str, excepto: str | None = None) -> int:
        with self._lock:
            sesiones = self._leer()
            restantes = [item for item in sesiones if str(item.get("usuario_id")) != str(usuario_id) or (excepto is not None and item.get("token_hash") == excepto)]
            if len(restantes) != len(sesiones):
                self._escribir(restantes)
            return len(sesiones) - len(restantes)

    def borrar_inactivas(self, antes_de: str) -> int:
        with self._lock:
            sesiones = self._leer()
            restantes = [item for item in sesiones if str(item.get("ultima_actividad") or "") >= antes_de]
            if len(restantes) != len(sesiones):
                self._escribir(restantes)
            return len(sesiones) - len(restantes)


# --- Dueño de cada cuenta de correo ------------------------------------------------------------------

class RepoPropietarios(Protocol):
    def propietario(self, correo: str) -> str | None: ...
    def asignar(self, correo: str, usuario_id: str | None) -> None: ...
    def todos(self) -> dict[str, str]: ...


class PropietariosJson:
    """``propietarios.json``: correo → id del usuario. Sin entrada, la cuenta no es de nadie (solo la ven los admins)."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def _leer(self) -> dict[str, str]:
        if not self.ruta.exists():
            return {}
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        cuentas = datos.get("cuentas") if isinstance(datos, dict) else None
        return {str(k): str(v) for k, v in (cuentas or {}).items() if v}

    def propietario(self, correo: str) -> str | None:
        return self._leer().get(correo.strip().lower())

    def asignar(self, correo: str, usuario_id: str | None) -> None:
        with self._lock:
            cuentas = self._leer()
            clave = correo.strip().lower()
            if usuario_id:
                cuentas[clave] = str(usuario_id)
            else:
                cuentas.pop(clave, None)
            escribir_atomico(self.ruta, {"schema": 1, "cuentas": cuentas})

    def todos(self) -> dict[str, str]:
        return self._leer()


class RepoPestanas(Protocol):
    """Pestañas asignadas a cada operador (los administradores ven todas: no se guardan)."""

    def de(self, usuario_id: str) -> list[str]: ...
    def fijar(self, usuario_id: str, pestanas: list[str]) -> None: ...
    def todas(self) -> dict[str, list[str]]: ...
    def inicializado(self) -> bool: ...


class PestanasJson:
    """``pestanas.json``: id del usuario → lista de pestañas. Si el archivo no existe, aún no se migró (``inicializado``
    es False): el servicio lo crea dándole a cada operador las pestañas predeterminadas (igual que la migración 0005)."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._lock = threading.Lock()

    def _leer(self) -> dict[str, list[str]]:
        if not self.ruta.exists():
            return {}
        datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        usuarios = datos.get("usuarios") if isinstance(datos, dict) else None
        return {str(k): [str(p) for p in v] for k, v in (usuarios or {}).items() if isinstance(v, list)}

    def inicializado(self) -> bool:
        return self.ruta.exists()

    def inicializar(self, asignaciones: dict[str, list[str]]) -> None:
        """Crea el archivo de una vez (migración del modo json); si ya existe no hace nada."""
        with self._lock:
            if not self.ruta.exists():
                escribir_atomico(self.ruta, {"schema": 1, "usuarios": {str(k): list(v) for k, v in asignaciones.items()}})

    def de(self, usuario_id: str) -> list[str]:
        return self._leer().get(str(usuario_id), [])

    def fijar(self, usuario_id: str, pestanas: list[str]) -> None:
        with self._lock:
            todas = self._leer()
            todas[str(usuario_id)] = list(pestanas)
            escribir_atomico(self.ruta, {"schema": 1, "usuarios": todas})

    def todas(self) -> dict[str, list[str]]:
        return self._leer()


class PestanasMemoria:
    """Para un ``ServicioAcceso`` sin almacén de pestañas (pruebas sueltas)."""

    def __init__(self) -> None:
        self._datos: dict[str, list[str]] = {}

    def inicializado(self) -> bool:
        return True

    def de(self, usuario_id: str) -> list[str]:
        return list(self._datos.get(str(usuario_id), []))

    def fijar(self, usuario_id: str, pestanas: list[str]) -> None:
        self._datos[str(usuario_id)] = list(pestanas)

    def todas(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in self._datos.items()}

"""Fase 1: la sesión se cierra tras N minutos sin actividad (15 por defecto) y en todo caso al tope absoluto.

- Servicio (sin HTTP): renueva con acciones, no con consultas automáticas, vence a tiempo, respeta el tope absoluto y
  conserva el ``horas_inactividad`` de antes como tope.
- HTTP: la cabecera ``X-Nexora-Automatica: 1`` no renueva, cada respuesta trae ``X-Nexora-Vence-En``, el 401 por
  vencimiento lleva ``X-Nexora-Sesion: vencida`` y ``POST /api/acceso/seguir`` renueva.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app import main
from backend.app.acceso import (HORAS_MAXIMAS, MINUTOS_INACTIVIDAD, ConfigAcceso, ConfigAccesoRequest, LoginRequest, ServicioAcceso,
                                UsuarioNuevoRequest)
from backend.app.acceso_http import CABECERA_AUTOMATICA, CABECERA_SESION, CABECERA_VENCE, COOKIE, PERMISOS
from backend.app.repos.usuarios import SesionesJson, UsuariosJson

CONTRASENA = "clave-de-prueba-123"
ADMIN = {"id": None, "usuario": "sistema", "rol": "admin"}


class Reloj:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.ahora

    def avanzar(self, **delta: float) -> None:
        self.ahora += timedelta(**delta)


# --- Servicio ----------------------------------------------------------------------------------------

@pytest.fixture
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture
def servicio(tmp_path: Path, reloj: Reloj) -> ServicioAcceso:
    servicio = ServicioAcceso(UsuariosJson(tmp_path / "usuarios.json"), SesionesJson(tmp_path / "sesiones.json"), ConfigAcceso(tmp_path / "config.json"),
                              registrar_evento=lambda *args, **kwargs: None, reloj=reloj)
    servicio.crear_usuario(UsuarioNuevoRequest(usuario="ana", correo="ana@empresa.test", nombre="Ana", rol="operador", contrasena=CONTRASENA), ADMIN)
    return servicio


def _entrar(servicio: ServicioAcceso) -> str:
    token, _usuario, estado = servicio.iniciar_sesion(LoginRequest(correo="ana@empresa.test", contrasena=CONTRASENA))
    assert estado == "activa"
    return token


def test_valores_por_defecto() -> None:
    assert (MINUTOS_INACTIVIDAD, HORAS_MAXIMAS) == (15, 8)


def test_una_accion_renueva_y_una_consulta_automatica_no(servicio: ServicioAcceso, reloj: Reloj) -> None:
    token = _entrar(servicio)
    # Consultas automáticas cada minuto durante 14 minutos: no renuevan.
    for _ in range(14):
        reloj.avanzar(minutes=1)
        resultado, motivo = servicio.comprobar(token, renovar=False)
        assert resultado is not None and motivo is None
    assert resultado[1]["vence_en"] == 60
    reloj.avanzar(minutes=1)
    assert servicio.comprobar(token, renovar=False) == (None, "vencida")
    # La sesión vencida se borró: ya no sirve aunque sea una acción.
    assert servicio.comprobar(token, renovar=True) == (None, None)


def test_las_acciones_mantienen_viva_la_sesion(servicio: ServicioAcceso, reloj: Reloj) -> None:
    token = _entrar(servicio)
    for _ in range(10):
        reloj.avanzar(minutes=14)
        resultado, _ = servicio.comprobar(token)
        assert resultado is not None
        assert resultado[1]["vence_en"] == 15 * 60


def test_vence_a_los_15_minutos_exactos(servicio: ServicioAcceso, reloj: Reloj) -> None:
    token = _entrar(servicio)
    reloj.avanzar(minutes=14, seconds=59)
    assert servicio.comprobar(token, renovar=False)[0] is not None
    reloj.avanzar(seconds=1)
    assert servicio.comprobar(token, renovar=False) == (None, "vencida")


def test_tope_absoluto_aunque_haya_actividad(servicio: ServicioAcceso, reloj: Reloj) -> None:
    servicio.config.guardar({"horas_maximas": 1}, por="admin")
    token = _entrar(servicio)
    for _ in range(5):
        reloj.avanzar(minutes=10)
        assert servicio.comprobar(token)[0] is not None
    reloj.avanzar(minutes=9)
    # Quedan 60 s del tope aunque la inactividad diera 15 min: se informa el menor.
    assert servicio.comprobar(token)[0][1]["vence_en"] == 60
    reloj.avanzar(minutes=1)
    assert servicio.comprobar(token) == (None, "vencida")


def test_minutos_configurables(servicio: ServicioAcceso, reloj: Reloj) -> None:
    servicio.config.guardar({"minutos_inactividad": 30}, por="admin")
    token = _entrar(servicio)
    reloj.avanzar(minutes=29)
    assert servicio.comprobar(token, renovar=False)[0] is not None
    reloj.avanzar(minutes=1)
    assert servicio.comprobar(token, renovar=False) == (None, "vencida")


def test_rangos_de_la_configuracion() -> None:
    for campo, valido, invalidos in (("minutos_inactividad", (5, 240), (4, 241)), ("horas_maximas", (1, 72), (0, 73))):
        for valor in valido:
            assert getattr(ConfigAccesoRequest(**{campo: valor}), campo) == valor
        for valor in invalidos:
            with pytest.raises(ValidationError):
                ConfigAccesoRequest(**{campo: valor})


def test_las_horas_de_inactividad_de_antes_quedan_como_tope_absoluto(tmp_path: Path) -> None:
    ruta = tmp_path / "config.json"
    ruta.write_text(json.dumps({"schema": 1, "habilitado": True, "horas_inactividad": 4}), encoding="utf-8")
    config = ConfigAcceso(ruta).leer()
    assert (config["minutos_inactividad"], config["horas_maximas"]) == (15, 4)
    # Valores fuera de rango (o de otro tipo) vuelven al predeterminado.
    ruta.write_text(json.dumps({"minutos_inactividad": 1, "horas_maximas": True}), encoding="utf-8")
    config = ConfigAcceso(ruta).leer()
    assert (config["minutos_inactividad"], config["horas_maximas"]) == (15, 8)


def test_limpiar_borra_las_sesiones_inactivas(servicio: ServicioAcceso, reloj: Reloj) -> None:
    _entrar(servicio)
    reloj.avanzar(minutes=16)
    assert servicio.limpiar_sesiones() == 1


# --- HTTP ------------------------------------------------------------------------------------------

@pytest.fixture
def reloj_http(_acceso_temporal: ServicioAcceso) -> Reloj:
    reloj = Reloj()
    _acceso_temporal.reloj = reloj
    return reloj


@pytest.fixture
def cliente(reloj_http: Reloj) -> TestClient:
    cliente = TestClient(main.app)
    assert cliente.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "Admin", "rol": "admin", "contrasena": CONTRASENA}).status_code == 200
    assert cliente.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    assert cliente.post("/api/acceso/login", json={"correo": "admin@empresa.test", "contrasena": CONTRASENA}).status_code == 200
    assert cliente.cookies.get(COOKIE)
    return cliente


AUTOMATICA = {CABECERA_AUTOMATICA: "1"}


def test_seguir_esta_declarado_para_cualquier_sesion() -> None:
    assert PERMISOS[("POST", "/api/acceso/seguir")] == "sesion"


def test_cada_respuesta_con_sesion_dice_cuanto_queda(cliente: TestClient, reloj_http: Reloj) -> None:
    reloj_http.avanzar(minutes=5)
    respuesta = cliente.get("/api/automatico/estado", headers=AUTOMATICA)
    assert respuesta.headers[CABECERA_VENCE] == str(10 * 60)
    respuesta = cliente.get("/api/savedata/config")
    assert respuesta.status_code == 200 and respuesta.headers[CABECERA_VENCE] == str(15 * 60)


def test_el_polling_no_renueva_y_las_acciones_si(cliente: TestClient, reloj_http: Reloj) -> None:
    # 14 minutos de consultas automáticas: no renuevan. (Sin Gmail conectado la consulta puede dar otro 401, pero
    # nunca el de sesión: ese lleva la cabecera X-Nexora-Sesion.)
    for _ in range(14):
        reloj_http.avanzar(minutes=1)
        assert CABECERA_SESION not in cliente.get("/api/automatico/estado", headers=AUTOMATICA).headers
    reloj_http.avanzar(minutes=1)
    respuesta = cliente.get("/api/automatico/estado", headers=AUTOMATICA)
    assert respuesta.status_code == 401 and respuesta.headers[CABECERA_SESION] == "vencida"
    assert respuesta.json()["detail"]["code"] == "sesion_vencida"


def test_seguir_conectado_renueva(cliente: TestClient, reloj_http: Reloj) -> None:
    for _ in range(4):
        reloj_http.avanzar(minutes=14)
        respuesta = cliente.post("/api/acceso/seguir")
        assert respuesta.status_code == 200 and respuesta.json()["vence_en"] == 15 * 60
    reloj_http.avanzar(minutes=16)
    assert cliente.post("/api/acceso/seguir").status_code == 401


def test_el_estado_del_acceso_no_renueva_si_es_automatico(cliente: TestClient, reloj_http: Reloj) -> None:
    reloj_http.avanzar(minutes=14)
    assert cliente.get("/api/acceso/estado", headers=AUTOMATICA).json()["autenticado"] is True
    reloj_http.avanzar(minutes=1)
    assert cliente.get("/api/acceso/estado", headers=AUTOMATICA).json()["autenticado"] is False


def test_tope_absoluto_por_http(cliente: TestClient, reloj_http: Reloj) -> None:
    assert cliente.put("/api/acceso/config", json={"horas_maximas": 1}).status_code == 200
    for _ in range(4):
        reloj_http.avanzar(minutes=12)
        assert cliente.post("/api/acceso/seguir").status_code == 200
    # Minuto 60: aunque hubo actividad hace 12 min, se alcanzó el tope absoluto de 1 h.
    reloj_http.avanzar(minutes=12)
    respuesta = cliente.post("/api/acceso/seguir")
    assert respuesta.status_code == 401 and respuesta.headers[CABECERA_SESION] == "vencida"

"""Lector de códigos QR mínimo (solo para pruebas): lee el PNG que genera el backend, sin depender de ``segno``.

Lee una imagen limpia y derecha (la que se manda al navegador): mide el módulo con el patrón de la esquina superior
izquierda, muestrea cada módulo, lee el nivel de corrección y la máscara, recorre los módulos en zigzag, separa los
bloques, comprueba Reed-Solomon (síndromes en cero) y decodifica los segmentos numérico, alfanumérico y byte.
Versiones 1 a 10 (una URI otpauth cabe de sobra). Basado en ISO/IEC 18004.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image

# Nivel de corrección → bits del formato (L=01, M=00, Q=11, H=10) e índice en las tablas.
NIVELES = {"L": (1, 0), "M": (0, 1), "Q": (3, 2), "H": (2, 3)}
# Por versión (1..10), en el orden L, M, Q, H.
ECC_POR_BLOQUE = [
    None, (7, 10, 13, 17), (10, 16, 22, 28), (15, 26, 18, 22), (20, 18, 26, 16), (26, 24, 18, 22),
    (18, 16, 24, 28), (20, 18, 18, 26), (24, 22, 22, 26), (30, 22, 20, 24), (18, 26, 24, 28),
]
BLOQUES = [
    None, (1, 1, 1, 1), (1, 1, 1, 1), (1, 1, 2, 2), (1, 2, 2, 4), (1, 2, 4, 4),
    (2, 4, 4, 4), (2, 4, 6, 5), (2, 4, 6, 6), (2, 5, 8, 8), (4, 5, 8, 8),
]
ALINEACION = [None, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]]
ALFANUMERICO = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


@dataclass
class QrLeido:
    texto: str
    version: int
    nivel: str
    mascara: int
    modulo_px: int
    margen_modulos: int
    ancho_px: int


def _formato(nivel_bits: int, mascara: int) -> int:
    datos = nivel_bits << 3 | mascara
    resto = datos
    for _ in range(10):
        resto = (resto << 1) ^ ((resto >> 9) * 0x537)
    return (datos << 10 | resto) ^ 0x5412


def _mascara(numero: int, x: int, y: int) -> bool:
    return [
        (x + y) % 2 == 0, y % 2 == 0, x % 3 == 0, (x + y) % 3 == 0, (x // 3 + y // 2) % 2 == 0,
        x * y % 2 + x * y % 3 == 0, (x * y % 2 + x * y % 3) % 2 == 0, ((x + y) % 2 + x * y % 3) % 2 == 0,
    ][numero]


def _funcion(version: int, n: int) -> list[list[bool]]:
    """Módulos que no llevan datos: buscadores y separadores, sincronización, alineación, formato y versión."""
    f = [[False] * n for _ in range(n)]

    def rect(x0: int, y0: int, ancho: int, alto: int) -> None:
        for y in range(max(0, y0), min(n, y0 + alto)):
            for x in range(max(0, x0), min(n, x0 + ancho)):
                f[y][x] = True

    rect(0, 0, 9, 9)          # buscador + separador + formato (arriba a la izquierda)
    rect(n - 8, 0, 8, 9)      # arriba a la derecha + formato
    rect(0, n - 8, 9, 8)      # abajo a la izquierda + formato y módulo oscuro
    rect(6, 0, 1, n)          # sincronización vertical
    rect(0, 6, n, 1)          # sincronización horizontal
    posiciones = ALINEACION[version]
    for cy in posiciones:
        for cx in posiciones:
            if (cx, cy) in ((6, 6), (6, n - 7), (n - 7, 6)):
                continue
            rect(cx - 2, cy - 2, 5, 5)
    if version >= 7:
        rect(n - 11, 0, 3, 6)
        rect(0, n - 11, 6, 3)
    return f


def _gf_mul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return r


def _sindromes_en_cero(bloque: list[int], ecc: int) -> bool:
    raiz = 1
    for _ in range(ecc):
        s = 0
        for byte in bloque:
            s = _gf_mul(s, raiz) ^ byte
        if s:
            return False
        raiz = _gf_mul(raiz, 2)
    return True


def _codewords_crudos(version: int) -> int:
    total = (16 * version + 128) * version + 64
    if version >= 2:
        alineaciones = version // 7 + 2
        total -= (25 * alineaciones - 10) * alineaciones - 55
        if version >= 7:
            total -= 36
    return total // 8


def leer_png(png: bytes) -> QrLeido:
    imagen = Image.open(io.BytesIO(png)).convert("L")
    ancho, alto = imagen.size
    px = imagen.load()
    oscuro = lambda x, y: px[x, y] < 128  # noqa: E731

    filas = [y for y in range(alto) if any(oscuro(x, y) for x in range(ancho))]
    columnas = [x for x in range(ancho) if any(oscuro(x, y) for y in range(alto))]
    if not filas:
        raise ValueError("La imagen no tiene módulos oscuros.")
    x0, y0, x1 = columnas[0], filas[0], columnas[-1]
    racha = 0
    while oscuro(x0 + racha, y0):
        racha += 1
    if racha % 7:
        raise ValueError(f"El patrón de la esquina mide {racha} px: no es múltiplo de 7 (imagen escalada o borrosa).")
    modulo = racha // 7
    n = (x1 - x0 + 1) // modulo
    version = (n - 17) // 4
    if (n - 17) % 4 or not 1 <= version <= 10:
        raise ValueError(f"Tamaño de {n} módulos: no es una versión 1..10.")
    matriz = [[oscuro(x0 + x * modulo + modulo // 2, y0 + y * modulo + modulo // 2) for x in range(n)] for y in range(n)]

    # Formato (primera copia, junto al buscador de arriba a la izquierda): bits 0..14.
    posiciones = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
    leido = sum(int(matriz[y][x]) << i for i, (x, y) in enumerate(posiciones))
    nivel, mascara = min(((nv, m) for nv in NIVELES for m in range(8)), key=lambda c: bin(_formato(NIVELES[c[0]][0], c[1]) ^ leido).count("1"))
    if bin(_formato(NIVELES[nivel][0], mascara) ^ leido).count("1") > 3:
        raise ValueError("No se pudo leer el formato del QR.")

    # Zigzag: de derecha a izquierda en pares de columnas, subiendo y bajando, saltando la columna 6.
    funcion = _funcion(version, n)
    bits: list[int] = []
    derecha = n - 1
    while derecha >= 1:
        if derecha == 6:
            derecha = 5
        for vertical in range(n):
            for j in range(2):
                x = derecha - j
                y = n - 1 - vertical if ((derecha + 1) & 2) == 0 else vertical
                if not funcion[y][x]:
                    bits.append(int(matriz[y][x] ^ _mascara(mascara, x, y)))
        derecha -= 2
    crudos = _codewords_crudos(version)
    codewords = [int("".join(map(str, bits[i * 8:i * 8 + 8])), 2) for i in range(crudos)]

    # Separar los bloques (los datos van intercalados primero y luego la corrección).
    indice = NIVELES[nivel][1]
    ecc, num_bloques = ECC_POR_BLOQUE[version][indice], BLOQUES[version][indice]
    cortos = num_bloques - crudos % num_bloques
    largo_corto = crudos // num_bloques
    datos_por_bloque = [largo_corto - ecc + (0 if b < cortos else 1) for b in range(num_bloques)]
    bloques: list[list[int]] = [[] for _ in range(num_bloques)]
    k = 0
    for i in range(max(datos_por_bloque)):
        for b in range(num_bloques):
            if i < datos_por_bloque[b]:
                bloques[b].append(codewords[k])
                k += 1
    for _ in range(ecc):
        for b in range(num_bloques):
            bloques[b].append(codewords[k])
            k += 1
    for bloque in bloques:
        if not _sindromes_en_cero(bloque, ecc):
            raise ValueError("Reed-Solomon no cuadra: el QR está dañado o mal leído.")
    datos = [byte for b, bloque in enumerate(bloques) for byte in bloque[:datos_por_bloque[b]]]

    # Segmentos.
    flujo = "".join(f"{byte:08b}" for byte in datos)
    pos = 0

    def tomar(cuantos: int) -> int:
        nonlocal pos
        valor = int(flujo[pos:pos + cuantos] or "0", 2)
        pos += cuantos
        return valor

    salida = bytearray()
    while pos + 4 <= len(flujo):
        modo = tomar(4)
        if modo == 0:
            break
        if modo == 0b0100:
            for _ in range(tomar(8 if version <= 9 else 16)):
                salida.append(tomar(8))
        elif modo == 0b0010:
            cuenta = tomar(9 if version <= 9 else 11)
            for _ in range(cuenta // 2):
                par = tomar(11)
                salida += (ALFANUMERICO[par // 45] + ALFANUMERICO[par % 45]).encode()
            if cuenta % 2:
                salida += ALFANUMERICO[tomar(6)].encode()
        elif modo == 0b0001:
            cuenta = tomar(10 if version <= 9 else 12)
            while cuenta >= 3:
                salida += f"{tomar(10):03d}".encode()
                cuenta -= 3
            if cuenta:
                salida += f"{tomar(4 if cuenta == 1 else 7):0{cuenta}d}".encode()
        elif modo == 0b0111:  # ECI: se ignora (UTF-8 / Latin-1 dan lo mismo para texto ASCII)
            tomar(8)
        else:
            raise ValueError(f"Modo de segmento no soportado: {modo:04b}")
    return QrLeido(texto=salida.decode("utf-8"), version=version, nivel=nivel, mascara=mascara, modulo_px=modulo,
                   margen_modulos=min(x0, y0) // modulo, ancho_px=ancho)

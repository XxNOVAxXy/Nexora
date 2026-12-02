"""Qué partes de un correo se ofrecen como documento y cómo se lee el cuerpo HTML. Correos SINTÉTICOS (sin datos reales).

Casos tomados de correos reales de aseguradoras: imágenes incrustadas marcadas como "attachment" (Outlook), firma
S/MIME, PDF como application/octet-stream, image/x-png, iso-8859-1, reenvíos «RV» con <head>/<title>/<xml> y cuerpos
con muchas tablas anidadas cuyo código fuente corta las líneas a media frase.
"""

from __future__ import annotations

import base64
import contextlib
import io
import tempfile
import unittest
from email import policy
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.parser import BytesParser
from pathlib import Path

from PIL import Image

from backend.app import cuerpo_html
from backend.app.filtro_estados import es_documento_extraible
from backend.app.imap import ClienteImap, _texto_plano, tipo_de

PDF = b"%PDF-1.4\n%ficticio\n" + b"0" * 400 + b"\n%%EOF"


def png(lado: int = 120) -> bytes:
    salida = io.BytesIO()
    Image.effect_noise((lado, lado), 80).convert("RGB").save(salida, "PNG")
    return salida.getvalue()


def leer(mensaje: MIMEMultipart):
    return BytesParser(policy=policy.default).parsebytes(mensaje.as_bytes())


def resumen(mensaje: MIMEMultipart) -> dict:
    return ClienteImap.__new__(ClienteImap)._resumen_de("prueba", leer(mensaje))


def documento(mensaje: MIMEMultipart) -> bytes | None:
    return ClienteImap.__new__(ClienteImap)._documento_cuerpo(leer(mensaje))


HTML_RV = """<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">
<title>TITULO-QUE-NO-VA</title>
<style>p.MsoNormal{mso-style-priority:99;font-family:"Calibri",sans-serif}</style>
<xml><o:OfficeDocumentSettings><o:AllowPNG/>XML-QUE-NO-VA</o:OfficeDocumentSettings></xml>
<!--[if gte mso 9]><xml><o:shapedefaults v:ext="edit" spidmax="1026"/></xml><![endif]-->
</head><body><p class="MsoNormal">Aviso de siniestro reenviado: la póliza del señor Núñez tiene un reporte con daños
en la parte trasera del vehículo.</p><img src="cid:logo001@01D9"><img src="https://rastreador.example/pixel.gif"></body></html>"""


class PartesQueSeOfrecen(unittest.TestCase):
    def test_imagen_incrustada_marcada_como_attachment_es_del_cuerpo(self) -> None:
        mensaje = MIMEMultipart("related")
        mensaje["Subject"] = "Notificación"
        mensaje.attach(MIMEText(HTML_RV, "html", "iso-8859-1"))
        imagen = MIMEImage(png(), "png")
        imagen.add_header("Content-ID", "<logo001@01D9>")
        imagen.add_header("Content-Disposition", "attachment", filename="image001.png")
        mensaje.attach(imagen)
        adjuntos = resumen(mensaje)["attachments"]
        self.assertEqual([a.get("cuerpo") for a in adjuntos], [True])  # solo «Cuerpo del correo»
        self.assertIn(b"data:image/png;base64,", documento(mensaje))

    def test_firma_smime_no_se_lista(self) -> None:
        mensaje = MIMEMultipart("signed")
        mensaje.attach(MIMEText("Texto del correo firmado.", "plain", "utf-8"))
        firma = MIMEApplication(b"0" * 300, "x-pkcs7-signature")
        firma.add_header("Content-Disposition", "attachment", filename="smime.p7s")
        mensaje.attach(firma)
        self.assertEqual(resumen(mensaje)["attachments"], [])

    def test_pdf_como_octet_stream_se_reconoce_por_la_extension(self) -> None:
        mensaje = MIMEMultipart()
        mensaje.attach(MIMEText("Adjunto la póliza.", "plain", "utf-8"))
        adjunto = MIMEApplication(PDF, "octet-stream")
        adjunto.add_header("Content-Disposition", "attachment", filename="poliza.pdf")
        mensaje.attach(adjunto)
        (unico,) = resumen(mensaje)["attachments"]
        self.assertEqual(unico["mimeType"], "application/pdf")
        self.assertTrue(es_documento_extraible(unico))

    def test_image_x_png_es_una_imagen(self) -> None:
        self.assertEqual(tipo_de("captura.png", "image/x-png"), "image/png")
        self.assertEqual(tipo_de("foto.jpg", "image/pjpeg"), "image/jpeg")
        mensaje = MIMEMultipart()
        mensaje.attach(MIMEText("Va la captura.", "plain", "utf-8"))
        imagen = MIMEImage(png(), "x-png")
        imagen.add_header("Content-Disposition", "attachment", filename="captura.png")
        mensaje.attach(imagen)
        (unico,) = resumen(mensaje)["attachments"]
        self.assertEqual(unico["mimeType"], "image/png")
        self.assertTrue(es_documento_extraible(unico))


class TextoDelCuerpo(unittest.TestCase):
    def mensaje_rv(self) -> MIMEMultipart:
        mensaje = MIMEMultipart("alternative")
        mensaje["Subject"] = "RV: Aviso de siniestro"
        mensaje.attach(MIMEText(HTML_RV, "html", "iso-8859-1"))
        return mensaje

    def test_rv_sin_head_title_style_ni_xml_y_con_acentos(self) -> None:
        texto = cuerpo_html.texto_y_tablas(documento(self.mensaje_rv()))["paginas"][0]
        detalle = _texto_plano(leer(self.mensaje_rv()))
        for salida in (texto, detalle):
            with self.subTest(salida=salida[:30]):
                for basura in ("TITULO-QUE-NO-VA", "XML-QUE-NO-VA", "mso-", "font-family", "shapedefaults"):
                    self.assertNotIn(basura, salida)
                self.assertIn("póliza del señor Núñez", salida)
                self.assertNotIn("Ã", salida)

    def test_no_se_descargan_imagenes_remotas(self) -> None:
        def prohibido(*_args, **_kwargs):
            raise AssertionError("intentó conectarse")

        import socket
        with unittest.mock.patch.object(socket.socket, "connect", prohibido), unittest.mock.patch.object(socket, "create_connection", prohibido):
            salida = documento(self.mensaje_rv()).decode("utf-8")
        self.assertNotIn("rastreador.example", salida)

    def test_saltos_del_codigo_fuente_no_parten_renglones_y_tablas_anidadas_quedan_legibles(self) -> None:
        celda = lambda etiqueta, valor: f"<table><tr><td><b>{etiqueta}</b></td></tr></table><table><tr><td>{valor}</td></tr></table>"  # noqa: E731
        anidado = "".join(f"<table><tr><td>{celda('Lugar\ndel Siniestro', 'CALLE 10\nCENTRO')}</td></tr></table>" for _ in range(20))
        html = f"<html><body><table><tr><td><table><tr><td>Datos\ndel Siniestro</td></tr></table>{anidado}</td></tr></table><pre>uno\ndos</pre></body></html>"
        texto = cuerpo_html.texto_util(cuerpo_html._limpiar(html, {"data"}))
        lineas = texto.split("\n")
        self.assertIn("Datos del Siniestro", lineas)
        self.assertIn("Lugar del Siniestro", lineas)
        self.assertEqual(lineas[lineas.index("Lugar del Siniestro") + 1], "CALLE 10 CENTRO")
        self.assertEqual(lineas[-2:], ["uno", "dos"])  # <pre> conserva sus saltos


class ScriptDiagnostico(unittest.TestCase):
    def test_anonimo_no_muestra_nombres_ni_asunto(self) -> None:
        from scripts import diagnosticar_eml

        mensaje = MIMEMultipart("alternative")
        mensaje["Subject"] = "RV: Asunto-Secreto"
        mensaje["From"] = "Persona Secreta <persona@ejemplo.test>"
        mensaje.attach(MIMEText(HTML_RV, "html", "iso-8859-1"))
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "Nombre-Secreto.eml"
            ruta.write_bytes(mensaje.as_bytes())
            salida = io.StringIO()
            with contextlib.redirect_stdout(salida):
                self.assertEqual(diagnosticar_eml.main([carpeta, "--anonimo"]), 0)
        texto = salida.getvalue()
        for secreto in ("Asunto-Secreto", "Persona Secreta", "persona@ejemplo", "Nombre-Secreto", "Núñez"):
            self.assertNotIn(secreto, texto)
        self.assertIn("cid_no_ofrecidas=True", texto)
        self.assertIn("conexiones=0", texto)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()

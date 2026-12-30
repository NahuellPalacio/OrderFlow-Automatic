"""Transporte HTTPS mínimo: un host, TLS verificado, sin redirecciones ni proxies.

El cliente decide a qué host hablar. Este módulo solo abre la conexión a ese
host exacto por el puerto 443, verifica el certificado y devuelve la respuesta
tal cual. Una redirección no se sigue: el cliente la trata como destino no permitido.
"""
from dataclasses import dataclass
import http.client
import socket
import ssl

from .errores import ErrorIncierto, ErrorSinEnvio

MAX_RESPUESTA = 4 << 20


@dataclass(frozen=True)
class Respuesta:
    estado: int
    cabeceras: dict      # nombres en minúscula
    cuerpo: bytes


class TransporteHTTPS:
    """Único transporte real. Las pruebas usan un doble con la misma interfaz."""

    def __init__(self, puerto=443):
        self._puerto = puerto           # siempre 443; las pruebas locales usan otro puerto
        self._tls = ssl.create_default_context()
        self._tls.minimum_version = ssl.TLSVersion.TLSv1_2
        # create_default_context ya exige certificado válido y nombre de host coincidente.

    def enviar(self, metodo, host, ruta, cabeceras, cuerpo=None, timeout=15):
        conexion = http.client.HTTPSConnection(host, self._puerto, timeout=timeout, context=self._tls)
        try:
            try:
                conexion.connect()
            except (OSError, ssl.SSLError) as error:
                # Sin conexión establecida, nada salió hacia la plataforma.
                raise ErrorSinEnvio(f"Sin conexión con {host} ({type(error).__name__})") from None
            try:
                conexion.request(metodo, ruta, body=cuerpo, headers=cabeceras)
                r = conexion.getresponse()
                datos = r.read(MAX_RESPUESTA + 1)
            except (OSError, ssl.SSLError, socket.timeout, http.client.HTTPException) as error:
                raise ErrorIncierto(f"Sin respuesta de {host} ({type(error).__name__})") from None
            if len(datos) > MAX_RESPUESTA:
                raise ErrorIncierto("Respuesta demasiado grande")
            return Respuesta(r.status, {k.lower(): v for k, v in r.getheaders()}, datos)
        finally:
            conexion.close()

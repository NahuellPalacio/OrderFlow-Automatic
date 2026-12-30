"""Claves de la plataforma. Solo en memoria, con entrada oculta, nunca en texto.

Las claves no se leen de variables de entorno ni de archivos, no se guardan y
no viajan a Codex, al navegador, al diario ni a los mensajes de error.
"""
import getpass
import hmac
import re
import sys
import warnings

from .errores import ConfiguracionInvalida

_CLAVE = re.compile(r"(fp_(?:test|live)_|mfp_partner_)[A-Za-z0-9_.\-]+")
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_.\-=+/]+")
OCULTO = "[oculto]"


def redactar(texto):
    """Quita cualquier clave o cabecera de autorización de un texto."""
    if not isinstance(texto, str):
        texto = str(texto)
    texto = _BEARER.sub(lambda m: m.group(1) + OCULTO, texto)
    return _CLAVE.sub(lambda m: m.group(1) + OCULTO, texto)


def contiene_clave(texto):
    return isinstance(texto, str) and bool(_CLAVE.search(texto))


def enmascarar(cuenta):
    """Identificador de cuenta para pantalla y diario: solo los últimos cuatro caracteres."""
    cuenta = str(cuenta or "")
    return "····" + cuenta[-4:] if len(cuenta) > 4 else "····"


class Secreto:
    """Envoltorio de una clave. No se imprime, no se serializa y no se copia a JSON."""

    __slots__ = ("_valor",)

    def __init__(self, valor):
        if not isinstance(valor, str) or not valor:
            raise ConfiguracionInvalida("Clave vacía")
        object.__setattr__(self, "_valor", valor)

    def revelar(self):
        """Único punto de salida. Solo lo usa el cliente al armar la cabecera."""
        return self._valor

    @property
    def prefijo(self):
        m = _CLAVE.match(self._valor)
        return m.group(1) if m else ""

    def __setattr__(self, nombre, valor):
        raise AttributeError("Secreto es inmutable")

    def __repr__(self):
        return f"Secreto({self.prefijo}{OCULTO})"

    __str__ = __repr__

    def __eq__(self, otro):
        return isinstance(otro, Secreto) and hmac.compare_digest(self._valor, otro._valor)

    def __hash__(self):
        return id(self)

    def __reduce__(self):
        raise TypeError("Un secreto no se serializa")


def validar_clave(texto, entorno):
    """Devuelve un Secreto si la clave corresponde al entorno. No demuestra permisos."""
    texto = (texto or "").strip() if isinstance(texto, str) else ""
    if (not texto.startswith(entorno.prefijo) or len(texto) < len(entorno.prefijo) + 8
            or not texto.isascii() or any(c.isspace() or not c.isprintable() for c in texto)):
        raise ConfiguracionInvalida(
            f"Se requiere una clave {entorno.prefijo}… del entorno {entorno.nombre}. "
            "No se aceptan claves de otro entorno ni claves de socio.")
    return Secreto(texto)


def pedir_clave(etiqueta, entorno, leer=None):
    """Pide la clave por consola con entrada oculta. Exige una terminal interactiva."""
    if leer is None:
        if not sys.stdin.isatty():
            raise ConfiguracionInvalida("La clave se ingresa en una consola interactiva, con entrada oculta.")

        def leer(texto):
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                return getpass.getpass(texto)
    return validar_clave(leer(f"{etiqueta} ({entorno.prefijo}…, entrada oculta) > "), entorno)

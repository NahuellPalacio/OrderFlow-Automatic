"""JSON canónico con Decimal, fechas UTC e identificadores. Sin floats."""
from datetime import datetime, timezone
from decimal import Decimal as D
import hashlib
import json
import secrets
import uuid


def canonico(dato):
    """Texto JSON estable: claves ordenadas, sin espacios, Decimal como número exacto."""
    if dato is None:
        return "null"
    if dato is True:
        return "true"
    if dato is False:
        return "false"
    if isinstance(dato, str):
        return json.dumps(dato, ensure_ascii=False)
    if isinstance(dato, int):
        return str(dato)
    if isinstance(dato, D):
        if not dato.is_finite():
            raise ValueError("Número no finito")
        texto = format(dato, "f")
        if "." in texto:
            texto = texto.rstrip("0").rstrip(".")
        return "0" if texto in ("", "-0") else texto
    if isinstance(dato, float):
        raise TypeError("Los importes se manejan con Decimal, no con float")
    if isinstance(dato, dict):
        return "{" + ",".join(json.dumps(str(k), ensure_ascii=False) + ":" + canonico(v)
                              for k, v in sorted(dato.items())) + "}"
    if isinstance(dato, (list, tuple)):
        return "[" + ",".join(canonico(v) for v in dato) + "]"
    raise TypeError(f"Tipo no serializable: {type(dato).__name__}")


def leer_json(texto):
    """Interpreta JSON conservando los decimales exactos."""
    if isinstance(texto, (bytes, bytearray)):
        texto = bytes(texto).decode("utf-8")
    return json.loads(texto, parse_float=D)


def dec(valor):
    """Decimal exacto de un número o texto de la API. None si falta o no es numérico."""
    if valor is None or isinstance(valor, bool):
        return None
    try:
        d = valor if isinstance(valor, D) else D(str(valor))
    except Exception:
        return None
    return d if d.is_finite() else None


def huella(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def utc(segundos):
    return datetime.fromtimestamp(segundos, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_ms(milisegundos):
    return utc(milisegundos / 1000) if isinstance(milisegundos, (int, float, D)) else None


def nuevo_id(prefijo):
    """Identificador local corto, ASCII imprimible y sin espacios."""
    return f"{prefijo}-{secrets.token_hex(10)}"


def nueva_clave_idempotencia():
    """UUID v4: alta entropía, hasta 128 caracteres ASCII, como pide la plataforma."""
    return str(uuid.uuid4())

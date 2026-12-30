"""Lectura incremental de los diarios JSONL. Solo biblioteca estándar y solo lectura.

Un diario es `resultados/<sesión>/diario.jsonl` (piloto) o `resultados/<nombre>.jsonl`
(replay guardado en la carpeta). Nunca se abre una ruta armada con texto del
cliente. El identificador pedido se busca entre los diarios descubiertos.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

NOMBRE_DIARIO = "diario.jsonl"
ID_VALIDO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")
NOMBRE_SESION = re.compile(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-\d{1,6}Z")
FECHA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
CLAVES_AGENTE = ("agente", "agente_id", "id_agente", "agent", "agent_id")
MAX_LINEA = 1 << 20      # una línea mayor se omite con advertencia
MAX_LOTE = 4 << 20       # bytes de líneas completas por respuesta
MAX_SESIONES = 500
BYTES_CABEZA = 256
BYTES_COLA = 64
BOM = b"\xef\xbb\xbf"


class SesionDesconocida(LookupError):
    """El identificador no corresponde a un diario conocido de la carpeta."""


def fecha_iso(segundos):
    return datetime.fromtimestamp(segundos, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _constante_invalida(nombre):
    raise ValueError(f"constante no admitida {nombre}")


def interpretar(linea):
    """Devuelve (texto JSON, objeto) o lanza ValueError con un motivo breve.

    El motivo nunca incluye el contenido de la línea: un archivo ajeno que no sea
    un diario no se puede leer a través de las advertencias.
    """
    if len(linea) > MAX_LINEA:
        raise ValueError("línea demasiado larga")
    try:
        texto = linea.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("la línea no es UTF-8 válido") from None
    try:
        dato = json.loads(texto, parse_constant=_constante_invalida)
    except (ValueError, RecursionError):
        raise ValueError("JSON inválido") from None
    if not isinstance(dato, dict):
        raise ValueError("la línea no es un objeto JSON")
    return texto, dato


def _huella(datos):
    return hashlib.sha256(datos).hexdigest()[:16]


def _codificar_cursor(offset, lineas, cabeza, cola):
    crudo = json.dumps({"v": 1, "o": offset, "l": lineas, "c": cabeza, "k": cola},
                       separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(crudo).decode().rstrip("=")


def _decodificar_cursor(texto):
    """None si el cursor falta o no es utilizable. No lanza excepciones."""
    if not texto or not isinstance(texto, str) or len(texto) > 512:
        return None
    try:
        crudo = base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))
        d = json.loads(crudo)
    except (ValueError, binascii.Error):
        return None
    if not isinstance(d, dict) or d.get("v") != 1:
        return None
    o, l, c, k = d.get("o"), d.get("l"), d.get("c"), d.get("k")
    if type(o) is not int or type(l) is not int or o < 0 or l < 0:
        return None
    if not isinstance(c, str) or not isinstance(k, str):
        return None
    return o, l, c, k


def _huellas(f, offset):
    f.seek(0)
    cabeza = _huella(f.read(min(offset, BYTES_CABEZA)))
    f.seek(max(0, offset - BYTES_COLA))
    cola = _huella(f.read(min(offset, BYTES_COLA)))
    return cabeza, cola


def _lineas_completas(f, offset, tamano):
    """Genera (bytes sin salto, offset siguiente, omitida) por cada línea terminada.

    Se detiene ante una línea sin salto final: puede ser una escritura parcial y
    se espera al próximo ciclo. Una línea terminada pero mayor que MAX_LINEA se
    recorre por bloques y se informa como omitida, sin cargarla entera.
    """
    f.seek(offset)
    pendiente = b""
    posicion = offset
    descartando = False
    while posicion < tamano:
        bloque = f.read(min(1 << 16, tamano - posicion))
        if not bloque:
            break
        posicion += len(bloque)
        inicio = 0
        while True:
            corte = bloque.find(b"\n", inicio)
            if corte < 0:
                if not descartando:
                    pendiente += bloque[inicio:]
                    if len(pendiente) > MAX_LINEA:
                        descartando, pendiente = True, b""
                break
            fin = posicion - len(bloque) + corte + 1
            if descartando:
                yield None, fin, True
                descartando = False
            else:
                yield pendiente + bloque[inicio:corte], fin, False
            pendiente = b""
            inicio = corte + 1


def leer_tramo(ruta, cursor=None, max_lote=MAX_LOTE):
    """Lee las líneas completas posteriores al cursor.

    El cursor es opaco para el cliente y no guarda estado en el servidor. Incluye
    el desplazamiento en bytes, las líneas ya consumidas y dos huellas del
    contenido previo. Si el archivo fue truncado, reemplazado o recreado, las
    huellas dejan de coincidir y la lectura vuelve a empezar con `reinicio`.
    """
    with open(ruta, "rb") as f:
        info = os.fstat(f.fileno())
        tamano = info.st_size
        previo = _decodificar_cursor(cursor)
        reinicio, motivo = False, None
        offset = lineas = 0
        if previo is None:
            if cursor:
                reinicio, motivo = True, "cursor inválido"
        else:
            offset, lineas, cabeza, cola = previo
            if offset > tamano:
                reinicio, motivo = True, "archivo truncado o recreado"
            elif offset and _huellas(f, offset) != (cabeza, cola):
                reinicio, motivo = True, "archivo reemplazado"
            if reinicio:
                offset = lineas = 0
        eventos, advertencias = [], []
        consumido = offset
        hay_mas = False
        for linea, fin, omitida in _lineas_completas(f, offset, tamano):
            lineas += 1
            consumido = fin
            if omitida:
                advertencias.append({"linea": lineas, "motivo": "línea demasiado larga"})
            else:
                if lineas == 1 and linea.startswith(BOM):
                    linea = linea[len(BOM):]
                linea = linea.strip()
                if linea:
                    try:
                        texto, dato = interpretar(linea)
                    except ValueError as error:
                        advertencias.append({"linea": lineas, "motivo": str(error)})
                    else:
                        eventos.append((lineas, texto, dato))
            if consumido - offset >= max_lote and consumido < tamano:
                hay_mas = True
                break
        cabeza, cola = _huellas(f, consumido)
    return {
        "reinicio": reinicio,
        "motivo_reinicio": motivo,
        "eventos": eventos,
        "advertencias": advertencias,
        "cursor": _codificar_cursor(consumido, lineas, cabeza, cola),
        "lineas": lineas,
        "tamano": tamano,
        "bytes_parciales": 0 if hay_mas else tamano - consumido,
        "hay_mas": hay_mas,
        "modificado": info.st_mtime,
    }


def _texto(valor, largo=120):
    return valor[:largo] if isinstance(valor, str) else None


def _entero(valor):
    return valor if type(valor) is int else None


def resumir(ruta):
    """Ficha breve de un diario para el selector de sesiones."""
    ficha = {"lineas": 0, "advertencias": 0, "decisiones": 0, "primer_tipo": None,
             "comienzo": None, "modo": None, "resumen": None, "interrumpido": None,
             "ultimo_tipo": None, "ultimo_utc": None, "agentes": [], "parcial": False,
             "entradas": 0, "salidas": 0, "ejecucion": None}
    agentes = set()
    cursor = None
    while True:
        tramo = leer_tramo(ruta, cursor)
        cursor = tramo["cursor"]
        ficha["advertencias"] += len(tramo["advertencias"])
        for _, _, e in tramo["eventos"]:
            tipo = _texto(e.get("tipo"), 40)
            if ficha["primer_tipo"] is None:
                ficha["primer_tipo"] = tipo
            ficha["ultimo_tipo"] = tipo
            for clave in ("utc", "recibida", "hasta_utc"):
                v = e.get(clave)
                if isinstance(v, str) and FECHA_ISO.fullmatch(v) and v > (ficha["ultimo_utc"] or ""):
                    ficha["ultimo_utc"] = v
            for clave in CLAVES_AGENTE:
                v = e.get(clave)
                if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
                    agentes.add(str(v)[:80])
            if tipo and tipo.startswith("EJ_") and ficha["ejecucion"] is None:
                ficha["ejecucion"] = _texto(e.get("modo"), 40)
            if tipo == "ENTRADA":
                ficha["entradas"] += 1
            elif tipo == "SALIDA":
                ficha["salidas"] += 1
            if tipo == "DECISION":
                ficha["decisiones"] += 1
            elif tipo == "COMIENZO" and ficha["comienzo"] is None:
                mercados = e.get("mercados")
                ficha["comienzo"] = {
                    "utc": _texto(e.get("utc"), 30),
                    "modelo": _texto(e.get("modelo")),
                    "mercados": [m[:40] for m in mercados if isinstance(m, str)][:32]
                                if isinstance(mercados, list) else None,
                    "consultas_maximas": _entero(e.get("consultas_maximas")),
                    "objetivo_nivel": _entero(e.get("objetivo_nivel")),
                    "modo": _texto(e.get("modo"), 40),
                }
            elif tipo == "CONFIG" and ficha["modo"] is None:
                ficha["modo"] = _texto(e.get("modo"))
            elif tipo == "RESUMEN":
                mercados = e.get("mercados")
                ficha["resumen"] = {
                    "estado": _texto(e.get("estado"), 40),
                    "nivel": _entero(e.get("nivel")),
                    "equity_usd": _texto(e.get("equity_usd"), 40),
                    "posicion_abierta": e.get("posicion_abierta")
                                        if isinstance(e.get("posicion_abierta"), bool) else None,
                    "operaciones_cerradas": _entero(e.get("operaciones_cerradas")),
                    "consultas": _entero(e.get("consultas")),
                    "mercados": [m[:40] for m in mercados if isinstance(m, str)][:32]
                                if isinstance(mercados, list) else None,
                }
                if ficha["modo"] is None:
                    ficha["modo"] = _texto(e.get("modo"))
            elif tipo == "INTERRUMPIDO" and "clase" in e:
                ficha["interrumpido"] = {"clase": _texto(e.get("clase"), 80),
                                         "consultas_iniciadas": _entero(e.get("consultas_iniciadas"))}
        if not tramo["hay_mas"]:
            ficha["lineas"] = tramo["lineas"]
            ficha["parcial"] = tramo["bytes_parciales"] > 0
            break
    ficha["agentes"] = sorted(agentes)[:50]
    return ficha


class Almacen:
    """Diarios conocidos dentro de una única carpeta. No sigue enlaces."""

    def __init__(self, raiz, origen="real"):
        self.raiz = Path(raiz)
        self.origen = origen
        self._fichas = {}

    def _raiz_real(self):
        try:
            real = os.path.realpath(self.raiz)
            return real if os.path.isdir(real) else None
        except OSError:
            return None

    @staticmethod
    def _archivo_seguro(ruta):
        """Archivo regular, sin enlaces en el camino y con un único nombre."""
        try:
            info = os.lstat(ruta)
        except OSError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            return False
        try:
            return os.path.normcase(os.path.realpath(ruta)) == os.path.normcase(ruta)
        except OSError:
            return False

    def descubrir(self):
        """Identificador → ruta real. Los nombres salen del listado, nunca del pedido."""
        raiz = self._raiz_real()
        hallados = {}
        if raiz is None:
            return hallados
        try:
            entradas = sorted(os.scandir(raiz), key=lambda e: e.name, reverse=True)
        except OSError:
            return hallados
        for entrada in entradas:
            nombre = entrada.name
            if not ID_VALIDO.fullmatch(nombre):
                continue
            try:
                if entrada.is_dir(follow_symlinks=False):
                    ruta = os.path.join(raiz, nombre, NOMBRE_DIARIO)
                elif nombre.lower().endswith(".jsonl") and entrada.is_file(follow_symlinks=False):
                    ruta = os.path.join(raiz, nombre)
                else:
                    continue
            except OSError:
                continue
            if self._archivo_seguro(ruta):
                hallados[nombre] = ruta
                if len(hallados) >= MAX_SESIONES:
                    break
        return hallados

    def ruta(self, sesion):
        if not isinstance(sesion, str) or not ID_VALIDO.fullmatch(sesion):
            raise SesionDesconocida(sesion)
        ruta = self.descubrir().get(sesion)
        if ruta is None:
            raise SesionDesconocida(sesion)
        return ruta

    def listar(self):
        ahora = time.time()
        sesiones = []
        vigentes = self.descubrir()
        for ident, ruta in vigentes.items():
            try:
                info = os.stat(ruta)
                marca = (info.st_size, info.st_mtime_ns)
                guardado = self._fichas.get(ident)
                if guardado is None or guardado[0] != marca:
                    guardado = (marca, resumir(ruta))
                    self._fichas[ident] = guardado
            except OSError:
                continue
            creada = None
            m = NOMBRE_SESION.fullmatch(ident)
            if m:
                creada = "{}-{}-{}T{}:{}:{}Z".format(*m.groups())
            sesiones.append({
                "id": ident,
                "origen": self.origen,
                "forma": "archivo" if os.path.basename(ruta) == ident else "carpeta",
                "creada_utc": creada,
                "tamano": info.st_size,
                "modificado_utc": fecha_iso(info.st_mtime),
                "segundos_sin_cambios": max(0.0, round(ahora - info.st_mtime, 1)),
                **guardado[1],
            })
        for ident in set(self._fichas) - set(vigentes):
            del self._fichas[ident]
        sesiones.sort(key=lambda s: (s["creada_utc"] or s["modificado_utc"], s["id"]), reverse=True)
        return sesiones

    def leer(self, sesion, cursor=None):
        ruta = self.ruta(sesion)
        try:
            tramo = leer_tramo(ruta, cursor)
        except FileNotFoundError:
            raise SesionDesconocida(sesion) from None
        tramo["sesion"] = sesion
        tramo["origen"] = self.origen
        return tramo


def cuerpo_json(tramo, ahora=None):
    """Serializa un tramo conservando el texto original de cada evento."""
    ahora = time.time() if ahora is None else ahora
    eventos = ",".join('{"linea":%d,"evento":%s}' % (n, texto) for n, texto, _ in tramo["eventos"])
    cabecera = {
        "sesion": tramo["sesion"],
        "origen": tramo["origen"],
        "reinicio": tramo["reinicio"],
        "motivo_reinicio": tramo["motivo_reinicio"],
        "advertencias": tramo["advertencias"],
        "cursor": tramo["cursor"],
        "lineas": tramo["lineas"],
        "tamano": tramo["tamano"],
        "bytes_parciales": tramo["bytes_parciales"],
        "hay_mas": tramo["hay_mas"],
        "modificado_utc": fecha_iso(tramo["modificado"]),
        "segundos_sin_cambios": max(0.0, round(ahora - tramo["modificado"], 1)),
        "hora_servidor_utc": fecha_iso(ahora),
    }
    base = json.dumps(cabecera, ensure_ascii=False, separators=(",", ":"))
    return (base[:-1] + ',"eventos":[' + eventos + "]}").encode("utf-8")

"""Registro transaccional durable en SQLite, separado por entorno y cuenta.

Es la fuente local de verdad para intenciones, operaciones enviadas, fills ya
vistos, cursor del flujo, estado de riesgo y bloqueos. El diario JSONL es solo
observabilidad. Todo lo que hace falta para recuperar una orden se guarda
ANTES de enviarla: si el proceso muere entre enviar y recibir, al reiniciar se
busca la orden existente con los mismos identificadores.

Dos garantías se apoyan en la base y no en la memoria del proceso:
  · una decisión (sesión + ventana) produce a lo sumo una intención;
  · a lo sumo una intención está viva a la vez (índice único parcial).
"""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time

from .errores import ConfiguracionInvalida, EntradaBloqueada
from .formato import canonico, huella, nueva_clave_idempotencia, nuevo_id, utc
from .secretos import redactar

ESQUEMA = "1"
# Estados de una intención de entrada. `viva` vale 1 mientras pueda existir exposición
# o una respuesta pendiente: bloquea cualquier entrada nueva en todos los mercados.
VIVOS = ("PREPARADA", "ENVIADA", "INCIERTA", "ACEPTADA", "PARCIAL", "LLENA", "PROTEGIDA", "CERRANDO")
FINALES = ("RECHAZADA", "SIN_EFECTO", "CERRADA")

_TABLAS = """
CREATE TABLE IF NOT EXISTS meta(clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS propuestas(
    id TEXT PRIMARY KEY, sesion TEXT NOT NULL, ventana TEXT NOT NULL, mercado TEXT, accion TEXT,
    stop_pb INTEGER, objetivo_pb INTEGER, nivel INTEGER, vigente_desde REAL, vigente_hasta REAL,
    fundamento TEXT, contexto TEXT, candidatos TEXT, estado TEXT NOT NULL, motivo TEXT, creada REAL NOT NULL,
    UNIQUE(sesion, ventana));
CREATE TABLE IF NOT EXISTS intenciones(
    id TEXT PRIMARY KEY, propuesta_id TEXT NOT NULL UNIQUE REFERENCES propuestas(id),
    estado TEXT NOT NULL, viva INTEGER NOT NULL, mercado TEXT, market_id TEXT, lado TEXT,
    cantidad TEXT, esperado TEXT, stop TEXT, objetivo TEXT, riesgo TEXT, nivel INTEGER,
    vigente_hasta REAL, client_order_id TEXT NOT NULL UNIQUE, order_id TEXT, position_id TEXT,
    sl_order_id TEXT, tp_order_id TEXT, llenado TEXT, precio_medio TEXT, saldo_previo TEXT,
    pnl_neto TEXT, motivo TEXT, t_fill REAL, creada REAL NOT NULL, actualizada REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS una_intencion_viva ON intenciones(viva) WHERE viva = 1;
CREATE TABLE IF NOT EXISTS operaciones(
    id TEXT PRIMARY KEY, intencion_id TEXT, clase TEXT NOT NULL, metodo TEXT NOT NULL, ruta TEXT NOT NULL,
    cuenta TEXT NOT NULL, cuerpo TEXT, cuerpo_sha256 TEXT, idempotency_key TEXT UNIQUE,
    client_order_id TEXT, estado TEXT NOT NULL, intentos INTEGER NOT NULL DEFAULT 0, http INTEGER,
    request_id TEXT, order_id TEXT, detalle TEXT, creada REAL NOT NULL, enviada REAL, resuelta REAL,
    proximo REAL);
CREATE TABLE IF NOT EXISTS fills(
    id TEXT PRIMARY KEY, order_id TEXT, client_order_id TEXT, intencion_id TEXT, papel TEXT, lado TEXT,
    precio TEXT, cantidad TEXT, comision TEXT, pnl TEXT, t INTEGER, lado_despues TEXT,
    tamano_despues TEXT, origen TEXT, visto REAL NOT NULL);
CREATE TABLE IF NOT EXISTS cursor(
    id INTEGER PRIMARY KEY CHECK(id = 1), stream_id TEXT, last_seq INTEGER, since INTEGER, ultimo_fill TEXT);
CREATE TABLE IF NOT EXISTS riesgo(
    id INTEGER PRIMARY KEY CHECK(id = 1), dia INTEGER, base_dia TEXT, racha INTEGER NOT NULL DEFAULT 0,
    pausa_dia INTEGER NOT NULL DEFAULT 0, corte INTEGER NOT NULL DEFAULT 0, nivel INTEGER, meta TEXT,
    estado_cuenta TEXT, punto_partida TEXT, saldo_inicial TEXT, actualizado REAL);
CREATE TABLE IF NOT EXISTS bloqueos(
    causa TEXT PRIMARY KEY, detalle TEXT, desde REAL NOT NULL, persistente INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incidentes(
    id TEXT PRIMARY KEY, clase TEXT NOT NULL, detalle TEXT, abierto REAL NOT NULL, cerrado REAL,
    resolucion TEXT);
CREATE TABLE IF NOT EXISTS mandos(
    id INTEGER PRIMARY KEY AUTOINCREMENT, accion TEXT NOT NULL, detalle TEXT, creado REAL NOT NULL,
    tomado REAL, resultado TEXT);
CREATE TABLE IF NOT EXISTS eventos(
    n INTEGER PRIMARY KEY AUTOINCREMENT, utc TEXT NOT NULL, tipo TEXT NOT NULL, cuerpo TEXT NOT NULL);
"""


def carpeta_de(estado, entorno, cuenta):
    """Carpeta del registro de una cuenta. El nombre no revela el identificador."""
    marca = hashlib.sha256(f"{entorno}:{cuenta}".encode()).hexdigest()[:16]
    return Path(estado) / entorno / marca


class Libro:
    def __init__(self, ruta, entorno, cuenta, reloj=time.time):
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.entorno, self.cuenta, self.reloj = entorno, cuenta, reloj
        self._candado = threading.RLock()
        self._nivel_tx = 0
        self._c = sqlite3.connect(str(self.ruta), isolation_level=None, check_same_thread=False, timeout=15)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.execute("PRAGMA synchronous=FULL")
        self._c.execute("PRAGMA foreign_keys=ON")
        # executescript confirma por su cuenta: se ejecuta fuera de la transacción explícita.
        self._c.executescript(_TABLAS)
        with self.transaccion():
            previo = {f["clave"]: f["valor"] for f in self._c.execute("SELECT clave, valor FROM meta")}
            if previo and (previo.get("entorno"), previo.get("cuenta")) != (entorno, cuenta):
                raise ConfiguracionInvalida("El registro local pertenece a otro entorno o a otra cuenta.")
            if previo.get("esquema", ESQUEMA) != ESQUEMA:
                raise ConfiguracionInvalida("El registro local es de otra versión del esquema.")
            for clave, valor in (("esquema", ESQUEMA), ("entorno", entorno), ("cuenta", cuenta)):
                self._c.execute("INSERT OR IGNORE INTO meta(clave, valor) VALUES(?, ?)", (clave, valor))
            self._c.execute("INSERT OR IGNORE INTO cursor(id) VALUES(1)")
            self._c.execute("INSERT OR IGNORE INTO riesgo(id) VALUES(1)")

    @classmethod
    def abrir(cls, estado, entorno, cuenta, reloj=time.time):
        return cls(carpeta_de(estado, entorno, cuenta) / "libro.sqlite3", entorno, cuenta, reloj)

    def cerrar(self):
        with self._candado:
            self._c.close()

    # ── transacciones ────────────────────────────────────────────────────────────────────
    @contextmanager
    def transaccion(self):
        """BEGIN IMMEDIATE reentrante. Todo se confirma junto o no se confirma nada."""
        with self._candado:
            externa = self._nivel_tx == 0
            if externa:
                self._c.execute("BEGIN IMMEDIATE")
            self._nivel_tx += 1
            try:
                yield self._c
            except BaseException:
                self._nivel_tx -= 1
                if externa:
                    self._c.execute("ROLLBACK")
                raise
            else:
                self._nivel_tx -= 1
                if externa:
                    self._c.execute("COMMIT")

    def _uno(self, sql, args=()):
        with self._candado:
            fila = self._c.execute(sql, args).fetchone()
        return dict(fila) if fila else None

    def _todos(self, sql, args=()):
        with self._candado:
            return [dict(f) for f in self._c.execute(sql, args).fetchall()]

    def _actualizar(self, tabla, ident, campos, clave="id"):
        if not campos:
            return
        columnas = ", ".join(f"{k} = ?" for k in campos)
        with self.transaccion() as c:
            c.execute(f"UPDATE {tabla} SET {columnas} WHERE {clave} = ?", (*campos.values(), ident))

    # ── propuestas ───────────────────────────────────────────────────────────────────────
    def registrar_propuesta(self, sesion, ventana, mercado, accion, stop_pb, objetivo_pb, nivel,
                            vigente_desde, vigente_hasta, fundamento="", contexto="", candidatos=None):
        """Devuelve (propuesta, nueva). La misma sesión y ventana devuelven la ya registrada."""
        with self.transaccion() as c:
            previa = self._uno("SELECT * FROM propuestas WHERE sesion = ? AND ventana = ?", (sesion, ventana))
            if previa:
                return previa, False
            ident = nuevo_id("prop")
            c.execute(
                "INSERT INTO propuestas(id, sesion, ventana, mercado, accion, stop_pb, objetivo_pb, nivel,"
                " vigente_desde, vigente_hasta, fundamento, contexto, candidatos, estado, creada)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ident, sesion, ventana, mercado, accion, stop_pb, objetivo_pb, nivel, vigente_desde,
                 vigente_hasta, redactar(fundamento or "")[:800], contexto,
                 json.dumps(list(candidatos)) if candidatos is not None else None, "REGISTRADA", self.reloj()))
            return self._uno("SELECT * FROM propuestas WHERE id = ?", (ident,)), True

    def propuesta(self, ident):
        return self._uno("SELECT * FROM propuestas WHERE id = ?", (ident,))

    def cerrar_propuesta(self, ident, estado, motivo=None):
        self._actualizar("propuestas", ident, {"estado": estado, "motivo": redactar(motivo) if motivo else None})

    # ── intenciones ──────────────────────────────────────────────────────────────────────
    def crear_intencion(self, propuesta_id, datos, ruta, cuerpo):
        """Guarda la intención y su operación de envío en una sola transacción.

        `cuerpo` es una función que recibe el client_order_id y devuelve el cuerpo
        de la solicitud. Dentro de la transacción se vuelve a comprobar que no hay
        bloqueos, que no hay otra intención viva y que la propuesta no se usó.
        """
        with self.transaccion() as c:
            p = self.propuesta(propuesta_id)
            if p is None or p["estado"] != "REGISTRADA":
                raise EntradaBloqueada("la decisión ya fue procesada")
            causas = self.bloqueos()
            if causas:
                raise EntradaBloqueada("entradas bloqueadas: " + ", ".join(sorted(causas)))
            if self.intencion_viva() is not None:
                raise EntradaBloqueada("ya existe una posición, una entrada pendiente o una respuesta incierta")
            ahora = self.reloj()
            ident = nuevo_id("int")
            cid = nuevo_id("al")
            try:
                c.execute(
                    "INSERT INTO intenciones(id, propuesta_id, estado, viva, mercado, market_id, lado, cantidad,"
                    " esperado, stop, objetivo, riesgo, nivel, vigente_hasta, client_order_id, saldo_previo,"
                    " llenado, creada, actualizada) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ident, propuesta_id, "PREPARADA", 1, datos["mercado"], datos["market_id"], datos["lado"],
                     str(datos["cantidad"]), str(datos["esperado"]), str(datos["stop"]), str(datos["objetivo"]),
                     str(datos["riesgo"]), datos.get("nivel"), datos["vigente_hasta"], cid,
                     None if datos.get("saldo_previo") is None else str(datos["saldo_previo"]), "0", ahora, ahora))
            except sqlite3.IntegrityError:
                raise EntradaBloqueada("otra instancia ya registró una entrada") from None
            operacion = self.crear_operacion(ident, "ENTRADA", "POST", ruta, cuerpo(cid), client_order_id=cid)
            c.execute("UPDATE propuestas SET estado = 'EN_CURSO' WHERE id = ?", (propuesta_id,))
            return self.intencion(ident), operacion

    def intencion(self, ident):
        return self._uno("SELECT * FROM intenciones WHERE id = ?", (ident,))

    def intencion_viva(self):
        return self._uno("SELECT * FROM intenciones WHERE viva = 1")

    def intencion_de_propuesta(self, propuesta_id):
        return self._uno("SELECT * FROM intenciones WHERE propuesta_id = ?", (propuesta_id,))

    def intencion_por_identificadores(self, client_order_id=None, order_id=None, parent=None):
        """Intención, viva o no, a la que pertenece una orden o un fill. (intención, papel) o (None, None)."""
        if client_order_id:
            fila = self._uno("SELECT * FROM intenciones WHERE client_order_id = ?", (client_order_id,))
            if fila:
                return fila, "ENTRADA"
            op = self._uno("SELECT intencion_id FROM operaciones WHERE client_order_id = ? AND clase = 'CIERRE'",
                           (client_order_id,))
            if op and op["intencion_id"]:
                return self.intencion(op["intencion_id"]), "CIERRE"
        if order_id:
            fila = self._uno("SELECT * FROM intenciones WHERE order_id = ?", (order_id,))
            if fila:
                return fila, "ENTRADA"
            fila = self._uno("SELECT * FROM intenciones WHERE sl_order_id = ? OR tp_order_id = ?", (order_id, order_id))
            if fila:
                return fila, "SALIDA"
            op = self._uno("SELECT intencion_id FROM operaciones WHERE order_id = ? AND clase = 'CIERRE'", (order_id,))
            if op and op["intencion_id"]:
                return self.intencion(op["intencion_id"]), "CIERRE"
        if parent:
            fila = self._uno("SELECT * FROM intenciones WHERE order_id = ?", (parent,))
            if fila:
                return fila, "SALIDA"
        return None, None

    def ultima_intencion(self):
        return self._uno("SELECT * FROM intenciones ORDER BY creada DESC, rowid DESC LIMIT 1")

    def intenciones(self):
        return self._todos("SELECT * FROM intenciones ORDER BY creada, rowid")

    def actualizar_intencion(self, ident, **campos):
        campos = {k: (str(v) if k in ("llenado", "precio_medio", "pnl_neto", "saldo_previo") and v is not None
                      else v) for k, v in campos.items()}
        if "motivo" in campos and campos["motivo"]:
            campos["motivo"] = redactar(campos["motivo"])
        if "estado" in campos:
            if campos["estado"] not in VIVOS + FINALES:
                raise ValueError("Estado de intención desconocido")
            campos["viva"] = 0 if campos["estado"] in FINALES else 1
        campos["actualizada"] = self.reloj()
        self._actualizar("intenciones", ident, campos)
        return self.intencion(ident)

    # ── operaciones enviadas a la plataforma ─────────────────────────────────────────────
    def crear_operacion(self, intencion_id, clase, metodo, ruta, cuerpo, client_order_id=None,
                        con_idempotencia=True):
        """Guarda método, ruta, cuenta y cuerpo canónico (sin secretos) antes de enviar."""
        texto = None if cuerpo is None else canonico(cuerpo)
        ident = nuevo_id("op")
        with self.transaccion() as c:
            c.execute(
                "INSERT INTO operaciones(id, intencion_id, clase, metodo, ruta, cuenta, cuerpo, cuerpo_sha256,"
                " idempotency_key, client_order_id, estado, creada) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (ident, intencion_id, clase, metodo, ruta, self.cuenta, texto, huella(texto) if texto else None,
                 nueva_clave_idempotencia() if con_idempotencia else None, client_order_id, "PREPARADA",
                 self.reloj()))
        return self.operacion(ident)

    def operacion(self, ident):
        return self._uno("SELECT * FROM operaciones WHERE id = ?", (ident,))

    def actualizar_operacion(self, ident, **campos):
        if campos.get("detalle"):
            campos["detalle"] = redactar(campos["detalle"])[:500]
        self._actualizar("operaciones", ident, campos)
        return self.operacion(ident)

    def operaciones(self, estados=None, intencion_id=None, clase=None):
        sql, args = "SELECT * FROM operaciones WHERE 1=1", []
        if estados:
            sql += f" AND estado IN ({','.join('?' * len(estados))})"
            args += list(estados)
        if intencion_id:
            sql += " AND intencion_id = ?"
            args.append(intencion_id)
        if clase:
            sql += " AND clase = ?"
            args.append(clase)
        return self._todos(sql + " ORDER BY creada, rowid", args)

    # ── fills ────────────────────────────────────────────────────────────────────────────
    def registrar_fill(self, ident, intencion_id=None, papel=None, origen="flujo", **campos):
        """True si el fill es nuevo. Un fill repetido por replay o por REST no se vuelve a contar."""
        with self.transaccion() as c:
            if self._uno("SELECT id FROM fills WHERE id = ?", (ident,)):
                return False
            c.execute(
                "INSERT INTO fills(id, order_id, client_order_id, intencion_id, papel, lado, precio, cantidad,"
                " comision, pnl, t, lado_despues, tamano_despues, origen, visto) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ident, campos.get("order_id"), campos.get("client_order_id"), intencion_id, papel,
                 campos.get("lado"), _texto(campos.get("precio")), _texto(campos.get("cantidad")),
                 _texto(campos.get("comision")), _texto(campos.get("pnl")), campos.get("t"),
                 campos.get("lado_despues"), _texto(campos.get("tamano_despues")), origen, self.reloj()))
            return True

    def fill_visto(self, ident):
        return self._uno("SELECT id FROM fills WHERE id = ?", (ident,)) is not None

    def ultimo_fill(self):
        """Identificador del fill más reciente ya procesado, o None."""
        fila = self._uno("SELECT id FROM fills ORDER BY t DESC, rowid DESC LIMIT 1")
        return fila["id"] if fila else None

    def fills(self, intencion_id=None, papel=None):
        sql, args = "SELECT * FROM fills WHERE 1=1", []
        if intencion_id:
            sql += " AND intencion_id = ?"
            args.append(intencion_id)
        if papel:
            sql += " AND papel = ?"
            args.append(papel)
        return self._todos(sql + " ORDER BY t, rowid", args)

    # ── cursor del flujo de cuenta ───────────────────────────────────────────────────────
    def cursor(self):
        return self._uno("SELECT * FROM cursor WHERE id = 1")

    def guardar_cursor(self, **campos):
        self._actualizar("cursor", 1, campos)

    # ── estado de riesgo persistente ─────────────────────────────────────────────────────
    def riesgo(self):
        return self._uno("SELECT * FROM riesgo WHERE id = 1")

    def guardar_riesgo(self, **campos):
        campos = {k: (str(v) if k in ("base_dia", "meta", "punto_partida", "saldo_inicial") and v is not None
                      else v) for k, v in campos.items()}
        campos["actualizado"] = self.reloj()
        self._actualizar("riesgo", 1, campos)

    # ── bloqueos de entradas ─────────────────────────────────────────────────────────────
    def bloquear(self, causa, detalle="", persistente=False):
        """True si el bloqueo es nuevo. Uno persistente no se degrada a transitorio."""
        with self.transaccion() as c:
            previo = self._uno("SELECT * FROM bloqueos WHERE causa = ?", (causa,))
            if previo:
                if persistente and not previo["persistente"]:
                    c.execute("UPDATE bloqueos SET persistente = 1, detalle = ? WHERE causa = ?",
                              (redactar(detalle)[:300], causa))
                return False
            c.execute("INSERT INTO bloqueos(causa, detalle, desde, persistente) VALUES(?,?,?,?)",
                      (causa, redactar(detalle)[:300], self.reloj(), 1 if persistente else 0))
            return True

    def desbloquear(self, causa):
        with self.transaccion() as c:
            return c.execute("DELETE FROM bloqueos WHERE causa = ?", (causa,)).rowcount > 0

    def bloqueos(self):
        return {f["causa"]: f for f in self._todos("SELECT * FROM bloqueos ORDER BY desde")}

    def limpiar_transitorios(self):
        """Al iniciar: los bloqueos que dependen del estado en vivo se recalculan."""
        with self.transaccion() as c:
            c.execute("DELETE FROM bloqueos WHERE persistente = 0")

    # ── incidentes abiertos para intervención manual ─────────────────────────────────────
    def abrir_incidente(self, clase, detalle=""):
        with self.transaccion() as c:
            previo = self._uno("SELECT * FROM incidentes WHERE clase = ? AND cerrado IS NULL", (clase,))
            if previo:
                return previo["id"], False
            ident = nuevo_id("inc")
            c.execute("INSERT INTO incidentes(id, clase, detalle, abierto) VALUES(?,?,?,?)",
                      (ident, clase, redactar(detalle)[:500], self.reloj()))
            return ident, True

    def cerrar_incidente(self, clase, resolucion):
        with self.transaccion() as c:
            return c.execute("UPDATE incidentes SET cerrado = ?, resolucion = ? WHERE clase = ? AND cerrado IS NULL",
                             (self.reloj(), redactar(resolucion)[:300], clase)).rowcount > 0

    def incidentes(self, abiertos=True):
        sql = "SELECT * FROM incidentes" + (" WHERE cerrado IS NULL" if abiertos else "") + " ORDER BY abierto"
        return self._todos(sql)

    # ── mandos del operador local ────────────────────────────────────────────────────────
    def pedir_mando(self, accion, detalle=""):
        with self.transaccion() as c:
            return c.execute("INSERT INTO mandos(accion, detalle, creado) VALUES(?,?,?)",
                             (accion, redactar(detalle)[:300], self.reloj())).lastrowid

    def mandos_pendientes(self):
        return self._todos("SELECT * FROM mandos WHERE tomado IS NULL ORDER BY id")

    def resolver_mando(self, ident, resultado):
        self._actualizar("mandos", ident, {"tomado": self.reloj(), "resultado": redactar(resultado)[:300]})

    def mando(self, ident):
        return self._uno("SELECT * FROM mandos WHERE id = ?", (ident,))

    # ── bitácora ─────────────────────────────────────────────────────────────────────────
    def anotar(self, evento):
        texto = redactar(json.dumps(evento, ensure_ascii=False, default=str))
        with self.transaccion() as c:
            c.execute("INSERT INTO eventos(utc, tipo, cuerpo) VALUES(?,?,?)",
                      (evento.get("utc") or utc(self.reloj()), str(evento.get("tipo")), texto))

    def eventos(self, tipo=None):
        if tipo:
            filas = self._todos("SELECT cuerpo FROM eventos WHERE tipo = ? ORDER BY n", (tipo,))
        else:
            filas = self._todos("SELECT cuerpo FROM eventos ORDER BY n")
        return [json.loads(f["cuerpo"]) for f in filas]


def _texto(valor):
    return None if valor is None else str(valor)

"""Decisiones acotadas para replay. La única salida del modelo es un objeto de datos."""
import hashlib
import re
import shutil
import subprocess
import tempfile
import json
import os
from pathlib import Path


INSTRUCCION = """Actuás en un experimento de simulación de perpetuos. Solo recibís
una ventana de velas de marca ya cerradas y el estado de una cuenta ficticia.
Compará los mercados disponibles con tu propio criterio. Podés abstenerte siempre.
No uses noticias, hechos futuros ni precios, volumen o liquidez que no se hayan
observado. No emplees recuerdos de lo que pasó después. Justificá brevemente tu
decisión con un dato observable y una condición que la invalidaría. Evitá entrar
solo para llegar al premio o por presión del tiempo. Los costos cuentan.
Si estás sin posición elegí ESPERAR, LONG o SHORT. Si hay posición elegí
ESPERAR (mantener) o CERRAR. No hay cambios de lado simultáneos. Para entrar
indicá mercado, distancia al stop y al objetivo en puntos básicos enteros
(1 pb = 0,01 %), de 1 a 5000, desde la próxima apertura. Para ESPERAR o CERRAR
usá mercado vacío y distancias 0. El motor externo controla el tamaño, los
límites y las salidas. No podés cambiar reglas ni tomar decisiones de cobro."""
CAMPOS = {
    "accion":{"type":"string","enum":["ESPERAR","LONG","SHORT","CERRAR"]},
    "mercado":{"type":"string"},
    "stop_pb":{"type":"integer"},
    "objetivo_pb":{"type":"integer"},
    "fundamento":{"type":"string"},
}
ESQUEMA = {"type":"object","properties":CAMPOS,"required":list(CAMPOS),"additionalProperties":False}


def propuesta(accion="ESPERAR", mercado="", stop=0, objetivo=0, motivo="Sin señal"):
    return dict(accion=accion,mercado=mercado,stop_pb=stop,objetivo_pb=objetivo,fundamento=motivo)


def validar(d,contexto):
    if not isinstance(d,dict) or set(d)!=set(CAMPOS):
        raise ValueError("Campos de decisión inválidos")
    a,s = d["accion"],d["mercado"]
    if a not in CAMPOS["accion"]["enum"] or not isinstance(s,str):
        raise ValueError("Acción inválida")
    if not isinstance(d["fundamento"],str) or not 1<=len(d["fundamento"].strip())<=800:
        raise ValueError("Se requiere un fundamento de hasta 800 caracteres")
    distancias = d["stop_pb"],d["objetivo_pb"]
    if not all(type(x) is int for x in distancias):
        raise ValueError("Las distancias deben ser enteros")
    pos = contexto["cuenta"]["posicion"]
    if a in ("LONG","SHORT"):
        if pos or s not in contexto["mercados"] or not all(1<=x<=5000 for x in distancias):
            raise ValueError("Entrada no admisible")
    elif s or any(distancias) or (a=="CERRAR" and not pos):
        raise ValueError("Esperar o cerrar sin mercado ni distancias")
    return d


def huella(contexto):
    datos = json.dumps(contexto,sort_keys=True,separators=(",",":"))
    return hashlib.sha256(datos.encode()).hexdigest()


class ErrorCodex(RuntimeError):
    """Mensaje de diagnóstico sin incluir mensajes o credenciales de la CLI."""


def entorno_codex():
    # No heredar claves de servicios ni sustituciones del proveedor o de su URL.
    permitidas = {
        "HOME","USER","USERNAME","USERPROFILE","HOMEDRIVE","HOMEPATH","LOCALAPPDATA",
        "APPDATA","PROGRAMDATA","SYSTEMROOT","SYSTEMDRIVE","WINDIR","COMSPEC","PATH",
        "PATHEXT","TEMP","TMP","TMPDIR","CODEX_HOME","LANG","LC_ALL","LC_CTYPE",
        "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432","PROCESSOR_ARCHITECTURE",
        "XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS",
    }
    env = {k:v for k,v in os.environ.items() if k.upper() in permitidas}
    env.update(NO_COLOR="1",TERM="dumb")
    return env


def ejecutable():
    # La instalación oficial puede ser nativa o un paquete npm en Windows.
    if os.name == "nt":
        ruta = shutil.which("codex.exe")
        if ruta:
            return [ruta]
        shim = shutil.which("codex.cmd")
        node = shutil.which("node.exe")
        if shim and node:
            script = Path(shim).parent/"node_modules"/"@openai"/"codex"/"bin"/"codex.js"
            if script.is_file():
                return [node,str(script)]
    else:
        ruta = shutil.which("codex")
        if ruta:
            return [ruta]
    raise ErrorCodex("Instalá o actualizá Codex CLI y volvé a abrir la consola. https://learn.chatgpt.com/docs/cli")


def invocar(comando, carpeta, datos=None, timeout=12):
    try:
        return subprocess.run(comando,cwd=carpeta,env=entorno_codex(),input=datos,
                              capture_output=True,encoding="utf-8",errors="replace",
                              shell=False,timeout=timeout,check=False)
    except subprocess.TimeoutExpired as exc:
        raise ErrorCodex("Codex no respondió dentro del plazo. Ensayo detenido sin repetir la consulta.") from exc
    except OSError as exc:
        raise ErrorCodex("No se pudo abrir Codex CLI. Comprobá la instalación local.") from exc


def verificar_sesion():
    cmd = ejecutable()
    with tempfile.TemporaryDirectory(prefix="ascent-check-") as tmp:
        estado = invocar([*cmd,"login","status"],tmp)
    texto = (estado.stdout+"\n"+estado.stderr).lower()
    if (estado.returncode!=0 or "api key" in texto or "api_key" in texto or
            not re.search(r"(?m)^\s*logged in (?:using|with|via) chatgpt\b",texto)):
        raise ErrorCodex("Se requiere una sesión de ChatGPT en Codex CLI. Verificá 'codex login status' y usá 'codex login' con ChatGPT.")
    return cmd


def nombre_modelo(nombre):
    nombre = nombre.strip() or "auto"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,89}",nombre):
        raise ValueError("Usá el identificador del modelo que muestra /model en Codex, sin espacios.")
    return nombre


class Codex:
    def __init__(self,modelo,maximo,previo=None):
        if type(maximo) is not int or not 1<=maximo<=500:
            raise ValueError("Se requiere un límite de 1 a 500 decisiones")
        self.modelo = nombre_modelo(modelo)
        self.maximo = maximo
        self.previo = previo
        self.usadas = 0

    def __call__(self,contexto):
        if self.previo is not None:
            try:
                return self.previo(contexto)
            except StopIteration:
                self.previo = None
        if self.usadas>=self.maximo:
            raise StopIteration
        cmd = verificar_sesion()
        with tempfile.TemporaryDirectory(prefix="ascent-codex-") as tmp:
            esquema = Path(tmp)/"decision.schema.json"
            esquema.write_text(json.dumps(ESQUEMA),encoding="utf-8")
            salida = Path(tmp)/"decision.json"
            args = [*cmd,"exec","--ephemeral","--ignore-user-config","--skip-git-repo-check",
                    "--sandbox","read-only","-c",'forced_login_method="chatgpt"',
                    "-c",'model_provider="openai"',"-c",'web_search="disabled"',
                    "-c",'approval_policy="never"',"-c","features.shell_tool=false",
                    "-c","features.multi_agent=false","-c","features.multi_agent_v2=false",
                    "-c","features.apps=false","-c","features.plugins=false",
                    "--output-schema",str(esquema),"--output-last-message",str(salida)]
            if self.modelo!="auto":
                args.extend(["--model",self.modelo])
            args.append("-")
            prompt = (INSTRUCCION+"\nSolo devolvé el objeto JSON. No uses herramientas, comandos "
                      "ni archivos. Cada mercado tiene sus propios costos. NAS100 y SP500 son "
                      "perpetuos simulados, sin multiplicadores del CME.\nDATOS\n"+
                      json.dumps(contexto,ensure_ascii=False,separators=(",",":")))
            self.usadas+=1
            r = invocar(args,tmp,prompt,timeout=42)
            if r.returncode!=0:
                texto = (r.stdout+" "+r.stderr).lower()
                if any(m in texto for m in ("usage limit","quota","rate limit","limit reached","429")):
                    raise ErrorCodex("Límite de uso de Codex. Consultá /status. La sesión se detuvo.")
                raise ErrorCodex("Falló Codex. Revisá la versión de la CLI, el acceso a ChatGPT y el modelo en /model.")
            if not salida.is_file() or salida.is_symlink() or salida.stat().st_size>16000:
                raise ErrorCodex("Codex no entregó una decisión válida.")
            try:
                return validar(json.loads(salida.read_text(encoding="utf-8")),contexto)
            except (ValueError,TypeError,KeyError,OSError) as exc:
                raise ErrorCodex("La respuesta de Codex no cumplió el formato de decisión.") from exc


class Grabacion:
    def __init__(self,ruta):
        with Path(ruta).open(encoding="utf-8") as f:
            self.entradas = iter([e for e in map(json.loads,f) if e["tipo"]=="DECISION"])

    def __call__(self,c):
        fila = next(self.entradas)
        if fila["contexto_sha256"] != huella(c):
            raise RuntimeError("La grabación corresponde a otro contexto")
        return fila["decision"]

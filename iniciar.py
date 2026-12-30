"""Asistente local para AscentLab. No hay órdenes de compra o venta externas."""
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import warnings

import agente
import datos
import piloto
from instrumentos import seleccionar, ficha
from ascent import Guion, ejemplo, simular

RAIZ = Path(__file__).resolve().parent


def diagnostico():
    # Al arrancar se omiten las pruebas largas del escáner. La suite completa: python -m unittest
    os.environ["ASCENT_DIAGNOSTICO"] = "1"
    try:
        conjunto = unittest.defaultTestLoader.discover(str(RAIZ), pattern="test_*.py")
        resultado = unittest.TextTestRunner(verbosity=0).run(conjunto)
    finally:
        os.environ.pop("ASCENT_DIAGNOSTICO", None)
    if not resultado.wasSuccessful() or resultado.testsRun < 59:
        raise RuntimeError("Fallaron las verificaciones locales")
    r = simular(ejemplo(), Guion()).resumen()
    if r["equity_usd"]!="5029.47" or r["operaciones_cerradas"]!=4:
        raise RuntimeError("No coincide el ejemplo local")
    print(f"PRUEBA LOCAL OK | {resultado.testsRun} pruebas | Datos ficticios | Sin conexión")


def terminal_privada(nombre, etiqueta):
    guardada = os.environ.get(nombre)
    if guardada:
        print(f"Se usa {nombre} del entorno local.")
        return guardada.strip()
    if not sys.stdin.isatty():
        raise ValueError(f"Usá una consola interactiva o la variable {nombre}.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(etiqueta + " (entrada oculta) > ").strip()


def entorno(opcion):
    venv = RAIZ / ".venv"
    exe = venv / ("Scripts/python.exe" if os.name=="nt" else "bin/python")
    comprobar = "import websockets; assert websockets.__version__ == '16.0'"
    if not exe.is_file() or subprocess.run([str(exe),"-c",comprobar],
                                          stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL).returncode:
        print("La primera conexión necesita instalar websockets 16.0 en una carpeta .venv local.")
        if input("Para preparar el entorno escribí SI > ").strip().upper()!="SI":
            return 0
        ambiente = {k:v for k,v in os.environ.items() if k.upper() not in ("MFP_TEST_KEY","OPENAI_API_KEY","CODEX_API_KEY")}
        if not exe.is_file():
            subprocess.run([sys.executable,"-m","venv",str(venv)],env=ambiente,check=True)
        subprocess.run([str(exe),"-m","pip","--isolated","install","--only-binary=:all:",
                        "--disable-pip-version-check","--no-deps","-r","requirements-datos.txt"],
                        check=True,env=ambiente)
    return subprocess.run([str(exe),"-B",str(RAIZ/"iniciar.py"),"--opcion",opcion]).returncode


def conectar(opcion):
    from websockets.sync.client import connect
    if opcion not in ("1","2","3","4"):
        raise ValueError("Opción desconocida")
    print("Mercados predeterminados: NAS100, BTCUSDT y ETHUSDT.")
    print("Para usar solo Nasdaq escribí NAS100. Podés añadir SP500 o cripto USDT.")
    mercados = seleccionar(input("Símbolos separados por coma o Enter para los tres > "))
    for s in mercados:
        f = ficha(s)
        print(f"  {s}  |  {f.clase}  |  {f.proveedor} / {f.simbolo}")
    modelo = None
    if opcion != "1":
        agente.verificar_sesion()
        n = {"2":1,"3":6,"4":96}[opcion]
        print("Codex con ChatGPT. Elegí un modelo habilitado en /model.")
        nombre = agente.nombre_modelo(input("ID del modelo o Enter para el predeterminado de Codex CLI > "))
        print(f"Hasta {n} consultas a Codex con precios y estado simulado. Consumen el cupo de tu plan.")
        if input(f"Para iniciar esta prueba escribí {n} > ").strip()!=str(n):
            print("Cancelado antes de consultar mercados o modelos.")
            return
        modelo = agente.Codex(nombre,n)
    print("Se necesita la clave de prueba de MyFundedPerps solo para leer precios.")
    print("https://myfundedperpetuals.com/settings?section=api-keys")
    clave = datos.clave_prueba(terminal_privada("MFP_TEST_KEY","Clave Test (Sandbox), fp_test_…"))
    reg = piloto.Registro(RAIZ/"resultados")
    print(f"Registro local en {reg.ruta}")
    try:
        with connect(datos.URL,additional_headers={"Authorization":"Bearer "+clave},
                     compression="deflate",open_timeout=12,close_timeout=5,proxy=None) as ws:
            if modelo is None:
                t,h = piloto.preparar(ws,mercados=mercados)
                for s,velas in h.items():
                    print(f"{s} | {len(velas)} velas de marca | Último cierre {velas[-1][-1]}")
                reg(dict(tipo="RESUMEN",estado="DATOS_OK",hasta_utc=piloto.fecha(t),
                         mercados=list(h),consultas=0))
            else:
                if n > 1:
                    print("Dejá la PC despierta y la consola abierta. Ctrl+C detiene el piloto.")
                piloto.observar(ws,modelo,reg,n,mercados=mercados)
    except BaseException as exc:
        reg(dict(tipo="INTERRUMPIDO",clase=type(exc).__name__,
                 consultas_iniciadas=modelo.usadas if modelo else 0))
        raise


def modo_de_ejecucion():
    """Solo informa. Si el paquete de ejecución fallara, el simulador LOCAL sigue igual."""
    try:
        from ejecucion import config as configuracion
        config, aviso = configuracion.cargar_segura(RAIZ)
        if aviso:
            return "LOCAL (ejecucion.json inválido)"
        return config.modo if config.modo == "LOCAL" else f"{config.modo} en ejecucion.json"
    except Exception:
        return "LOCAL"


def consola_de_ejecucion():
    """Abre la consola de operador de 0.4 en esta misma ventana. Usa .venv si ya existe."""
    exe = RAIZ / ".venv" / ("Scripts/python.exe" if os.name=="nt" else "bin/python")
    comando = [str(exe) if exe.is_file() else sys.executable, "-B", "-m", "ejecucion.consola"]
    return subprocess.run(comando, cwd=str(RAIZ)).returncode


def main():
    os.chdir(RAIZ)
    if len(sys.argv)==3 and sys.argv[1]=="--opcion":
        if sys.argv[2]=="6":
            import iniciar_escaner
            iniciar_escaner.conectar(terminal_privada)
        else:
            conectar(sys.argv[2])
        return 0
    print("\nASCENTLAB 0.4   |   SIMULACIÓN LOCAL   |   OBJETIVO NIVEL 4")
    print("Cuenta virtual USD 5.000   |   Piso USD 4.750   |   Premio simulado USD 1.350")
    print("Las opciones 1 a 6 no mandan órdenes. Las sesiones son independientes.")
    print(f"Ejecución externa: modo {modo_de_ejecucion()}. LIVE desactivado por defecto.\n")
    diagnostico()
    if "--verificar" in sys.argv:
        return 0
    while True:
        print("\n1  Comprobar mercados con la clave de prueba. Sin IA.")
        print("2  Verificar Codex con una consulta. Sin abrir posiciones.")
        print("3  Simular en adelante durante unos 91 minutos. Hasta 6 consultas.")
        print("4  Simular en adelante durante unas 24 horas. Hasta 96 consultas.")
        print("5  Comprobar sesión de Codex con ChatGPT. Sin consultar el modelo.")
        print("6  Escáner automático. Descubre mercados, los ordena y Codex elige entre los cinco mejores.")
        print("7  Consola de ejecución 0.4: Sandbox, observación del desafío, pausar y cerrar.")
        print("0  Salir")
        eleccion = input("\nElegí una opción > ").strip()
        if eleccion=="0":
            return 0
        if eleccion=="7":
            consola_de_ejecucion()
        if eleccion=="5":
            try:
                agente.verificar_sesion()
                print("CHATGPT_OK | Codex CLI indica inicio de sesión con ChatGPT.")
            except agente.ErrorCodex as e:
                print(str(e))
        if eleccion in ("1","2","3","4","6"):
            codigo = entorno(eleccion)
            if codigo:
                print("La opción no se completó. Revisá el aviso anterior antes de repetirla.")


if __name__=="__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt,EOFError):
        sys.exit("Prueba detenida. Este menú no envía órdenes externas.")
    except Exception as exc:
        codigo = getattr(getattr(exc,"response",None),"status_code",None)
        if codigo in (401,403):
            mensaje = "Revisá tu clave de prueba y el acceso vigente a Sandbox."
        elif codigo==429:
            mensaje = "Límite de conexiones alcanzado. Esperá antes de reintentar."
        elif isinstance(exc,subprocess.CalledProcessError):
            mensaje = "Falló la instalación local. Comprobá Python, internet y permisos de la carpeta."
        elif type(exc) in (ValueError,RuntimeError,agente.ErrorCodex) and not isinstance(exc,json.JSONDecodeError):
            mensaje = str(exc)
        else:
            mensaje = "Revisá la conexión y el entorno local."
        sys.exit(f"Prueba detenida ({type(exc).__name__}). {mensaje}")

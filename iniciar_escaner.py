"""Lanzador del escáner automático. Simulación local y solo lectura de mercado.

No hay órdenes externas, retiros ni claves Live. Codex se usa con la sesión de ChatGPT
de la CLI, igual que en el modo manual. El catálogo es público y se lee sin credenciales.
"""
from pathlib import Path

import agente
import catalogo
import datos
import escaner
import flujo
import piloto
import piloto_escaner

RAIZ = Path(__file__).resolve().parent
MODOS = {"A": 0, "B": 1, "C": 6, "D": 96}
MINUTOS_RECONOCIMIENTO = 5


def preparar(entrada=input, descargar=catalogo.descargar, decir=print, raiz=RAIZ):
    """Catálogo, cobertura y modo. No abre conexiones de datos ni consulta al modelo.

    Devuelve el plan de la sesión, o None si no hay con qué armar el escáner o se cancela.
    """
    decir("\nESCÁNER AUTOMÁTICO   |   SIMULACIÓN LOCAL   |   SIN ÓRDENES EXTERNAS")
    decir("El escáner ordena los mercados por movimiento, liquidez y costo.")
    decir("Codex decide si entra, en cuál y en qué dirección, o si espera. El puntaje no es una probabilidad.\n")
    ruta = entrada("Enter para el catálogo oficial de sandbox, o la ruta de un catálogo local de prueba > ")
    ruta = ruta.strip().strip('"')
    try:
        info = catalogo.cargar_local(ruta) if ruta else descargar()
    except catalogo.CatalogoNoDisponible as error:
        decir(str(error))
        decir("Cobertura real del escáner: 0 mercados. No se usa una lista fija en su lugar.")
        decir("El modo manual sigue disponible en las opciones 1 a 4.")
        return None
    archivo = Path(raiz) / "escaner.json"
    ajustes = escaner.cargar_ajustes(archivo) if archivo.is_file() else escaner.Ajustes()
    mercados, descartes = catalogo.normalizar(info["mercados"], ajustes.clases, ajustes.friccion_pb,
                                              ajustes.clases_por_mercado)
    c = catalogo.cobertura(mercados, descartes)
    if info["origen"] == "prueba_local":
        decir("CATÁLOGO LOCAL DE PRUEBA. No es el universo disponible de la plataforma.")
    else:
        decir("Catálogo oficial de sandbox, leído sin credenciales.")
    for aviso in info["avisos"]:
        decir("Aviso: " + aviso)
    decir(f"Publicados {c['publicados']}  |  Aptos para simular entradas {c['aptos_catalogo']}  |  "
          f"Excluidos {c['legibles'] - c['aptos_catalogo']}  |  Ilegibles {c['ilegibles']}")
    for motivo, n in c["excluidos_por_motivo"].items():
        decir(f"  Excluidos por {motivo}: {n}")
    decir("  " + "  ".join(f"{s}: {estado}" for s, estado in c["prioritarios"].items()))
    if c["excluidos_por_motivo"].get("clase sin verificar"):
        decir("El catálogo no publica la clase de cada mercado. Solo entran los de clase verificada.")
        decir("Para sumar otros, agregá su identificador y su clase en clases_por_mercado de escaner.json.")
    decir(f"Fórmula {escaner.VERSION}: movimiento {ajustes.peso_movimiento} %, liquidez "
          f"{ajustes.peso_liquidez} %, costo {ajustes.peso_costo} %. Clases habilitadas: {', '.join(ajustes.clases)}.")
    if c["aptos_catalogo"] > ajustes.cupo_libros:
        decir(f"Hay más aptos que lugares con libro ({ajustes.cupo_libros}). Se observan todos con datos "
              "livianos y los lugares con libro rotan cada "
              f"{ajustes.rotacion_min} minutos.")
    if not c["aptos_catalogo"]:
        decir("Ningún mercado del catálogo quedó apto. El modo manual sigue disponible en las opciones 1 a 4.")
        return None
    decir("\nA  Cobertura y ranking durante unos 5 minutos. Sin IA y sin cartera.")
    decir("B  Verificar Codex con una consulta sobre los cinco mejores. Sin abrir posiciones.")
    decir("C  Simular en adelante durante unos 91 minutos. Hasta 6 consultas.")
    decir("D  Simular en adelante durante unas 24 horas. Hasta 96 consultas.")
    modo = entrada("\nElegí A, B, C o D. Otra tecla cancela > ").strip().upper()
    if modo not in MODOS:
        decir("Cancelado antes de consultar mercados o modelos.")
        return None
    n = MODOS[modo]
    nombre = None
    if n:
        agente.verificar_sesion()
        decir("Codex con ChatGPT. Elegí un modelo habilitado en /model.")
        nombre = agente.nombre_modelo(entrada("ID del modelo o Enter para el predeterminado de Codex CLI > "))
        decir(f"Hasta {n} consultas a Codex, una por ciclo de 15 minutos. Consumen el cupo de tu plan.")
        if entrada(f"Para iniciar esta prueba escribí {n} > ").strip() != str(n):
            decir("Cancelado antes de consultar mercados o modelos.")
            return None
    return dict(mercados=mercados, descartes=descartes, ajustes=ajustes, consultas=n, modelo=nombre,
                origen=dict(origen=info["origen"], avisos=info["avisos"], cobertura=c, ilegibles=descartes))


def conectar(terminal_privada, entrada=input, decir=print):
    """Sesión completa del escáner. La única clave admitida es la de pruebas, para leer precios."""
    plan = preparar(entrada, decir=decir)
    if plan is None:
        return
    decir("Se necesita la clave de prueba de MyFundedPerps solo para leer precios.")
    decir("https://myfundedperpetuals.com/settings?section=api-keys")
    clave = datos.clave_prueba(terminal_privada("MFP_TEST_KEY", "Clave Test (Sandbox), fp_test_…"))
    from websockets.sync.client import connect
    ajustes, n = plan["ajustes"], plan["consultas"]
    catalogo.registrar_en_motor(plan["mercados"])
    modelo = agente.Codex(plan["modelo"], n) if n else None
    registro = piloto.Registro(RAIZ / "resultados")
    decir(f"Registro local en {registro.ruta}")
    decir("Podés mirar el ranking en la pestaña Escáner del panel con ABRIR-PANEL.cmd.")

    def abrir():
        return connect(datos.URL, additional_headers={"Authorization": "Bearer " + clave},
                       compression="deflate", open_timeout=12, close_timeout=5, proxy=None)
    cliente = flujo.ClienteFlujo(abrir, flujo.Almacen(), flujo.Cuota(ajustes.historial_por_minuto))
    try:
        cliente.conectar()
        cliente.iniciar_hilo()
        fuente = flujo.Fuente(cliente, plan["mercados"], ajustes)
        decir("Arranque en frío: se arman las ventanas iniciales. Tarda entre uno y cuatro minutos.")
        if modelo is None:
            piloto_escaner.reconocer(fuente, registro, MINUTOS_RECONOCIMIENTO, sesion=registro.ruta.name,
                                     origen_catalogo=plan["origen"], avisar=decir)
        else:
            if n > 1:
                decir("Dejá la PC despierta y la consola abierta. Ctrl+C detiene el piloto.")
            piloto_escaner.observar(fuente, modelo, registro, n, sesion=registro.ruta.name,
                                    origen_catalogo=plan["origen"], avisar=decir)
    except BaseException as exc:
        registro(dict(tipo="INTERRUMPIDO", clase=type(exc).__name__,
                      consultas_iniciadas=modelo.usadas if modelo else 0))
        if isinstance(exc, flujo.ErrorFlujo):
            raise RuntimeError(str(exc)) from None
        raise
    finally:
        cliente.cerrar()

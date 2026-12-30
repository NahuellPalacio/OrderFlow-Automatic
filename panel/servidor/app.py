"""API de solo lectura y frontend compilado, en un mismo origen local."""
from __future__ import annotations

from pathlib import Path
import time
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import VERSION
from .diarios import Almacen, SesionDesconocida, cuerpo_json, fecha_iso
from .reglas import leer_reglas

PANEL = Path(__file__).resolve().parent.parent
PROYECTO = PANEL.parent
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SIN_COMPILAR = """<!doctype html><html lang="es"><meta charset="utf-8">
<title>AscentLab · Panel</title><body style="font-family:system-ui;background:#101318;color:#e6ebf2;padding:2rem">
<h1>Falta el frontend compilado</h1>
<p>El monitor está activo, pero no existe <code>panel/web/dist</code>.</p>
<p>Con Node.js 20 o superior, ejecutá en <code>panel\\web</code>: <code>npm install</code> y luego <code>npm run build</code>.</p>
</body></html>"""


def crear_app(resultados=None, demo=None, web=None, proyecto=None):
    proyecto = Path(proyecto or PROYECTO)
    resultados = Path(resultados or proyecto / "resultados")
    demo = Path(demo or PANEL / "demo")
    web = Path(web or PANEL / "web" / "dist")
    almacenes = {"real": Almacen(resultados, "real"), "demo": Almacen(demo, "demo")}
    reglas = leer_reglas(proyecto)

    app = FastAPI(title="AscentLab · Panel", version=VERSION,
                  docs_url=None, redoc_url=None, openapi_url=None)
    # El nombre de host fijo evita que otra página apunte un dominio propio al monitor.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def cabeceras(request, call_next):
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"detalle": "El panel es de solo lectura."}, status_code=405)
        respuesta = await call_next(request)
        respuesta.headers["Content-Security-Policy"] = CSP
        respuesta.headers["X-Content-Type-Options"] = "nosniff"
        respuesta.headers["Referrer-Policy"] = "no-referrer"
        respuesta.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/") or request.url.path == "/":
            respuesta.headers["Cache-Control"] = "no-store"
        return respuesta

    @app.get("/api/salud")
    def salud():
        return {"app": "ascentlab-panel", "version": VERSION, "solo_lectura": True,
                "hora_servidor_utc": fecha_iso(time.time())}

    @app.get("/api/reglas")
    def ver_reglas():
        return {"reglas": reglas}

    @app.get("/api/sesiones")
    def sesiones(origen: Literal["real", "demo"] = "real"):
        almacen = almacenes[origen]
        return {"origen": origen,
                "carpeta": almacen.raiz.name,
                "existe_carpeta": almacen.raiz.is_dir(),
                "hora_servidor_utc": fecha_iso(time.time()),
                "sesiones": almacen.listar()}

    @app.get("/api/sesiones/{sesion}/eventos")
    def eventos(sesion: str, origen: Literal["real", "demo"] = "real",
                cursor: Optional[str] = Query(default=None, max_length=512)):
        try:
            tramo = almacenes[origen].leer(sesion, cursor)
        except SesionDesconocida:
            raise HTTPException(status_code=404, detail="Sesión desconocida") from None
        except OSError:
            raise HTTPException(status_code=503, detail="No se pudo leer el diario") from None
        return Response(content=cuerpo_json(tramo), media_type="application/json")

    @app.get("/api/{resto:path}")
    def api_desconocida(resto: str):
        raise HTTPException(status_code=404, detail="Recurso desconocido")

    indice = web / "index.html"
    if indice.is_file():
        if (web / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

        @app.get("/")
        def inicio():
            return FileResponse(indice, media_type="text/html")

        @app.get("/favicon.svg")
        def icono():
            archivo = web / "favicon.svg"
            if not archivo.is_file():
                raise HTTPException(status_code=404)
            return FileResponse(archivo, media_type="image/svg+xml")
    else:
        @app.get("/")
        def sin_compilar():
            return HTMLResponse(SIN_COMPILAR, status_code=503)

    return app

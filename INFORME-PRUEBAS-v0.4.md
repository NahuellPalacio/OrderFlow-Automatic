# AscentLab 0.4 · informe de pruebas

**24 de diciembre de 2026 · Windows 11 · Python 3.13.5**

## Resultado

| Suite | Pruebas | Resultado |
|---|---:|---|
| Referencia v0.3 (`test_ascent`, `test_codex_mercados`, `test_piloto`) | 59 | OK, antes y después |
| Escáner, agregado por otra sesión durante este trabajo | 82 | OK |
| Ejecución 0.4 (`ejecucion\pruebas`) | 174 | OK |
| **Total de `py -3 -B -m unittest`** | **315** | **OK** |
| Servidor del panel (`panel\tests`) | 34 | OK, 1 omitida |
| Frontend del panel (`npm test`) | 89 | OK. Eran 62 antes de la vista de ejecución |

El diagnóstico rápido de `INICIAR.cmd --verificar` corre 141 pruebas en menos de dos segundos y no incluye las de ejecución. El tipado del frontend (`tsc --noEmit`) y el build pasan sin errores.

Todas las pruebas de ejecución usan un doble de la API (`ejecucion\pruebas\plataforma_falsa.py`), reloj controlado y registros en carpetas temporales. Cada resultado se afirma sobre el estado y sobre las solicitudes que salieron del adaptador.

## Escenarios de aceptación

| Escenario | Resultado exigido | Dónde se prueba |
|---|---|---|
| Instalación limpia, reinicio o configuración incompleta | Live desarmado, cero escrituras | `test_modos_y_configuracion` (16) |
| Clave cruzada, cuenta equivocada, solo lectura, copia activa o nivel incierto | Entrada bloqueada antes del envío | `test_bloqueo_antes_del_envio`: `ClavesYCuentas`, `SoloLectura`, `RestriccionesDeLaCuenta`, `NivelIncierto` |
| Doble clic, dos procesos o misma decisión repetida | Una intención y como máximo una apertura | `test_idempotencia_y_recuperacion`: `UnaSolaApertura` |
| Timeout después de aceptar y reinicio antes del acuse | Se recupera la orden existente sin duplicarla | `test_idempotencia_y_recuperacion`: `RespuestaIncierta` |
| Parcial, protección faltante o stop rechazado | Se detecta el riesgo y se ejecuta la emergencia | `test_proteccion_y_emergencia`: `Proteccion` |
| Cancelación concurrente con fill o TP/SL | Sin posición inversa ni falsa confirmación de cierre | `test_proteccion_y_emergencia`: `CancelacionConcurrente` |
| Corte de red, secuencia perdida, stream silencioso o replay incompleto | Entradas bloqueadas hasta conciliar | `test_flujo_de_cuenta` (14) |
| Codex lento, sin cuota o panel cerrado | Continúa la vigilancia independiente | `test_vigilancia_sesion_y_nivel`: `VigilanciaIndependiente`, `SesionExterna` |
| Cambio de nivel con igual ID, pausa y reinicio diario | Sin rearme automático ni pérdida de restricciones | `test_vigilancia_sesion_y_nivel`: `NivelPausaYDia` |
| Prueba Sandbox con equity inicial de USD 100.000 | Riesgo interno de Ascent preservado y resultados separados | `test_bloqueo_antes_del_envio`: `TamanoYRiesgo` |
| Claves ficticias identificables | Sin filtraciones a diario, errores, frontend o proceso de Codex | `test_secretos` (13) |

Además: paridad del adaptador LOCAL con `piloto.observar`, evento por evento, para 1, 6 y 96 consultas; consola de operador (pausar, cerrar y bloquear directo y a través de un ejecutor en marcha, reanudar, volver a LOCAL); diagnóstico previo sin escritura; y la prueba de Sandbox recorrida completa contra el doble, incluido el informe de lo pendiente cuando un paso falla.

## Qué no se ejecutó

- **La prueba de integración de Sandbox contra la plataforma real.** Queda deshabilitada para que la inicie el titular.
- **Ninguna conexión a Live**, ni de lectura ni de ejecución.
- **Ninguna consulta a Codex.** Las sesiones se probaron con un modelo de guion.
- **El transporte HTTPS y el WebSocket reales.** Se probó toda la lógica por encima con dobles. El código que abre la conexión TLS y el canal de cuenta no tiene cobertura automática y se ejercita por primera vez en la prueba de Sandbox.
- **La consola interactiva completa.** Se probaron sus funciones con entradas simuladas. El menú, la entrada oculta de claves y los lanzadores `.cmd` no se abrieron a mano.

## Pendientes

1. Aceptación de Sandbox con `PRUEBA-SANDBOX.cmd`. Es el primer contacto con la API real: ahí se confirman los nombres de campos del contrato, los tiempos de las salidas nativas y el presupuesto de lecturas.
2. Verificación en `LIVE_READ_ONLY`: que el nivel se infiera bien de la meta informada y que la suma de saldo y ganancia restante se mantenga estable dentro de un nivel.
3. Conectar el escáner con los modos externos. Hoy la sesión de ejecución usa selección manual.
4. Estimación de equity por precio en vivo. Con posición abierta se usa la lectura de riesgo de la cuenta cada 3 minutos y la marca de cada minuto.
5. Almacenamiento seguro del sistema para las claves. Hoy se ingresan en cada sesión.
6. Bloqueo por ventanas de noticias en cuentas `funded`. Hoy se informan en el diagnóstico.

Live queda **DESACTIVADO**. Una prueba técnica satisfactoria no demuestra rentabilidad.

## Cómo repetir

```shell
py -3 -B -m unittest
py -3 -B iniciar.py --verificar
.venv-panel\Scripts\python.exe -B -m unittest discover -s panel\tests -t panel
cd panel\web && npm test
```

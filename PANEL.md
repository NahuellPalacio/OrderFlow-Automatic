# AscentLab · panel local 0.4

Panel de solo lectura para mirar en el navegador lo que escribe el piloto en `resultados\<sesión>\diario.jsonl`. Muestra qué mercados observa Codex, qué decidió y por qué, qué hizo el simulador y cuánto margen queda.

**Solo lee.** No inicia Codex, no genera consultas, no pide claves, no llama a OpenAI ni a MyFundedPerps, no envía órdenes y no modifica los diarios ni el piloto. Se puede abrir antes, durante o después de una sesión. Si se cierra el navegador o falla el panel, el simulador sigue igual.

## Abrir y cerrar

1. Abrí **ABRIR-PANEL.cmd**. Se inicia el monitor y se abre el navegador en `http://127.0.0.1:8765`.
2. Dejá esa ventana abierta mientras uses el panel. `INICIAR.cmd` se usa como siempre, en su propia ventana.
3. Para cerrar el monitor presioná **Ctrl+C** en su ventana, o cerrala. El piloto no se entera.

El panel elige solo la sesión más reciente y pasa a una nueva cuando aparece. Si elegís una sesión a mano, se queda en ella. No hace falta recargar la página.

## Requisitos y primera instalación

- Windows con Python 3.11 o superior, el mismo que pide el piloto. Un navegador actual.
- La primera vez, `ABRIR-PANEL.cmd` pide escribir `SI` para crear la carpeta `.venv-panel` e instalar FastAPI y Uvicorn. Necesita internet solo en ese momento. No toca `.venv`, que es el entorno del piloto.
- En esta copia la instalación ya está hecha y el frontend ya está compilado en `panel\web\dist`. Node.js solo hace falta para modificar la interfaz.

Si el puerto 8765 está ocupado, el monitor prueba los nueve siguientes y muestra la dirección. Si ya hay un panel abierto, lo reutiliza.

| Uso directo | Comando desde la carpeta de AscentLab |
|---|---|
| Revisar la instalación sin abrir nada | `ABRIR-PANEL.cmd --comprobar` |
| Otro puerto | `ABRIR-PANEL.cmd --puerto 8800` |
| Otra carpeta de diarios | `ABRIR-PANEL.cmd --resultados C:\ruta\a\otra\carpeta` |

## Cómo leer la pantalla

Las tres pestañas fijas son **Sesión**, **Escáner** y **Camino a Live**.

- **Cabecera.** Etiqueta permanente SIMULACIÓN, selector de sesión, modelo registrado, mercados, consultas y hora del último evento. Cuatro indicadores separados: conexión del panel, estado de los datos, actividad de la sesión y posición.
- **Resumen.** Equity más reciente con su hora y su origen, PnL realizado del nivel, margen al piso, nivel actual y progreso a la meta. El saldo realizado y la equity con flotante se muestran por separado.
- **Velas.** Un minuto, precios de marca, un mercado por vez. Las velas tenues son el contexto inicial, ubicado en los minutos anteriores al comienzo. El círculo violeta es una propuesta de Codex, la flecha es una entrada simulada y el cuadrado es una salida simulada.
- **Decisión y posición.** La última decisión con su fundamento, sus horas, stop y objetivo en puntos básicos y su estado de ejecución. Debajo, la posición simulada.
- **Parte inferior.** Cronología con filtros, operaciones cerradas con costos y curva de equity con los puntos observados. Al elegir una decisión el gráfico va a su vela y se abre el detalle con los eventos vinculados y el JSON original.

### Escena 3D

Aparece en Sesión (relieve) y en Escáner (torres), y se puede cambiar entre las dos con el selector de la escena. Dibuja solamente lo que está en el diario.

- **Relieve.** Una cinta por mercado con lo que cambió, en puntos básicos, contra su último precio antes del comienzo. Las varas marcan las consultas: «propone» es una propuesta de Codex; «Entrada» y «Salida» con figura sobre una línea son operaciones simuladas. Entran hasta siete mercados, primero los que tuvieron operaciones.
- **Torres.** La altura es el puntaje del escáner y cada color es el aporte de movimiento, liquidez y costo. Las losas grises son mercados fuera del ranking, con su motivo. Tocar una torre abre su detalle. El puntaje ordena mercados: no es una probabilidad de ganar.
- **Controles.** Arrastrar para girar, Ctrl + rueda para acercar (la rueda sola desplaza la página) y botones para girar, acercar, ver en planta, centrar y mover en vaivén. Los chips de abajo ocultan mercados. «Ocultar 3D» queda recordado en ese navegador.

La escena necesita WebGL 2. Sin él se muestra un aviso y el resto del panel funciona igual; los mismos datos están en la tabla de velas y en la tabla del ranking. Si Windows tiene desactivadas las animaciones, la escena aparece quieta.

### Pestaña Camino a Live

Resume, solo con las simulaciones reales de `resultados`, qué hay hecho y qué falta: escáner, decisiones de Codex, primera operación cerrada, muestra de operaciones, ensayo en Sandbox, cuenta real en solo lectura y Live. Cada sesión es una cartera aparte y sus resultados no se suman.

La meta de **100 operaciones cerradas** es un criterio sugerido por el panel, no una regla del motor ni de Ascent, y cumplirla no demuestra que la estrategia gane. La pestaña no habilita nada: el panel no puede activar Live.

### Pestaña Escáner

Las sesiones iniciadas con la opción 6 de `INICIAR.cmd` abren en la pestaña **Escáner**. Ver `ESCANER.md`.

- **Arriba.** Cobertura, aptos y excluidos, última actualización, próxima consulta estimada y posición.
- **Tabla.** Puesto, símbolo, clase, marca, movimiento, profundidad, spread, costo, puntaje y estado. Buscar, ordenar y filtrar cambia solo la vista: el puesto y la lista que recibe Codex los fija el escáner.
- **Marcas.** Top 5 actual, Enviado en la última consulta, Elegido por Codex y Posición simulada. Un aviso indica cuándo el Top 5 actual difiere de lo que vio Codex. La posición abierta queda fijada arriba.
- **Detalle.** Al elegir una fila se ven su gráfico, el desglose del puntaje o el motivo de exclusión y, si corresponde, lo que respondió Codex.
- **Consultas.** La lista exacta que recibió Codex en cada consulta y qué pasó con su propuesta.

Una sesión anterior al escáner muestra «Ranking no registrado». El panel no reconstruye rankings.

### Pestaña Ejecución

Aparece solo en las sesiones de ejecución externa de 0.4 (Sandbox, observación del desafío o Live) y es la vista con la que abren. Ver `EJECUCION.md`. En esas sesiones la etiqueta de la cabecera deja de decir SIMULACIÓN y muestra el modo: SANDBOX · CUENTA DE PRUEBA, LIVE · SOLO LECTURA o LIVE.

- **Arriba.** Estado de la ejecución (armado, bloqueado, desarmado u observando) con su causa y la última sincronización, referencia Ascent, margen al piso y PnL neto confirmado. En Sandbox, la cuenta de prueba va aparte de la referencia Ascent de USD 5.000.
- **Operaciones en la plataforma.** Cada propuesta con sus etapas, en orden y con nombre propio: propuesta, veto, envío, aceptación, fill parcial, fill total, protección confirmada y cierre confirmado. También respuesta incierta, orden recuperada, protección faltante o restablecida, emergencia y cierre sin confirmar. Se unen por `propuesta_id`, `intencion_id`, `client_order_id` y `order_id`.
- **Posición y cobertura.** Orden pendiente, posición conciliada con la plataforma y cobertura de stop y objetivo con sus órdenes.
- **Avisos.** Incidentes abiertos, «Cierre sin confirmar» y la meta del nivel 4. Ese último indica que la decisión de cobro se revisa en la plataforma.

**El panel no tiene botones de acción.** Para pausar entradas o cerrar y bloquear se usa `EJECUCION.cmd`, en esta PC. Aceptación no es ejecución y un cierre enviado no es un cierre confirmado. Las posiciones, los fills y el saldo de estas sesiones los informa la plataforma, no el simulador.

En la demostración hay dos sesiones ficticias de ejecución: una completa y una con incidente.

Todas las horas están en horario de Buenos Aires. La hora UTC original aparece al pasar el cursor y dentro de cada detalle.

### Propuesta no es operación

Una `DECISION` es una propuesta. Solo `ENTRADA` confirma una apertura y solo `SALIDA` confirma un cierre. El panel vincula cada decisión con su evento por el minuto exacto de aplicación y por su contenido, nunca por cercanía. En el piloto ese minuto es el siguiente a la hora de referencia. Si no hay evidencia, muestra «Sin ejecución confirmada». `solo_lectura` se muestra como «Solo lectura». Los vetos y los descartes conservan su motivo.

El PnL de cada `SALIDA` ya incluye comisiones, fricción y swap. Los costos del resumen son informativos y no se restan otra vez. Cada nivel empieza de nuevo y nada se suma entre niveles ni entre sesiones.

## Demostración y replay

- **Demostración.** En el selector de sesión, «Ver una demostración con datos ficticios». Mientras está activa se ve la etiqueta DEMOSTRACIÓN · DATOS FICTICIOS. Nunca se activa sola ni queda guardada.
- **Replay.** El panel lee diarios dentro de `resultados`. Para ver un replay, guardalo ahí: `--diario resultados\mi-replay.jsonl`. Los diarios de replay no traen velas.

## Seguridad

El monitor escucha solo en `127.0.0.1` y acepta solo lecturas. Lee únicamente diarios descubiertos dentro de la carpeta de resultados, sin seguir enlaces. Los textos del diario se muestran como datos y no se ejecutan. La página no carga recursos de internet.

## Pruebas

```shell
py -3 -B -m unittest
.venv-panel\Scripts\python.exe -B -m unittest discover -s panel\tests -t panel
cd panel\web
npm test
```

La primera es la suite original del proyecto y no cambia. No agregues `panel\__init__.py`: el diagnóstico de `INICIAR.cmd` descubriría las pruebas del panel con el Python del piloto, que no tiene FastAPI. La segunda prueba el monitor. La tercera prueba la interpretación del diario y la pantalla, y necesita Node.js 20 o superior con `npm install` hecho.

Para ver el panel actualizarse sin tocar los diarios reales ni consultar a Codex:

```shell
py -3 -B panel\herramientas\simular_escritura.py --carpeta %TEMP%\ascent-prueba --parcial
.venv-panel\Scripts\python.exe -B panel\monitor.py --resultados %TEMP%\ascent-prueba --puerto 8790 --abrir
```

Para cambiar la interfaz: `cd panel\web`, `npm install`, `npm run build`. El 3D usa `three` y la tipografía viene incluida en la compilación; la página sigue sin cargar nada de internet.

La interfaz anterior al rediseño quedó en `panel\respaldo-antes-del-rediseno\web`. Para volver a ella, reemplazá `panel\web\dist` por la carpeta `dist` de ese respaldo y recargá la página. Si cambia el contrato de eventos del motor, regenerá los escenarios con `py -3 -B panel\herramientas\generar_escenarios.py`.

## Limitaciones conocidas

- **Equity entre eventos.** El diario no registra la equity minuto a minuto. El panel muestra la última escrita en una `DECISION`, una `SALIDA` o el `RESUMEN`. Con una posición abierta agrega un flotante rotulado como estimación, calculado con el último cierre de marca. Un evento de equity por minuto sería telemetría nueva del piloto y quedó fuera para no tocar el motor.
- **Modelo.** Si el diario dice `auto`, se muestra «Automático». El modelo efectivo no está registrado.
- **Consultas.** Durante una sesión se cuentan las decisiones observadas. La cantidad de consultas aparece recién con el `RESUMEN` o con `INTERRUMPIDO`.
- **Eventos sin hora.** `RESUMEN` e `INTERRUMPIDO` no traen hora propia. Se ubican en la última hora del diario y así se indica.
- **Costos por operación.** El diario trae el swap de cada cargo y el total de comisión y fricción solo en el resumen.
- **Actividad.** «En curso» significa que el archivo se escribió en los últimos 150 segundos. Un diario quieto no indica si el agente está pensando. Cerrar la consola del piloto sin Ctrl+C deja la sesión como «Sin novedades».
- **Agentes.** Los diarios 0.3 no identifican agentes. El filtro por agente aparece solo si los eventos traen un campo explícito como `agente` o `agente_id`.
- **Actualización.** Sondeo cada 1,5 segundos. No usa SSE.
- **Verificación.** Probado en Windows 11 con Python 3.13 y Microsoft Edge. Sin probar en Firefox, Safari ni otros sistemas.

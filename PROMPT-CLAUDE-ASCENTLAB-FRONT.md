# Claude Code · Desarrollá el panel de AscentLab v0.3

Trabajá como desarrollador full stack senior en mi proyecto local AscentLab para Windows. Quiero abrir un panel en el navegador mientras corre el piloto y entender en pocos segundos qué mercados está observando Codex, qué decidió, por qué, qué hizo el simulador y cuánto margen queda. Implementá, probá y entregá una versión funcional. Avanzá hasta que corra con los archivos del proyecto.

## 1. Inspeccioná antes de editar

Leé las instrucciones del repositorio, `iniciar.py`, `piloto.py`, `motor.py`, `agente.py`, `instrumentos.py`, `ascent.py`, `ejemplo.jsonl` y los tests. Identificá el contrato de eventos y corré la suite de referencia. Preservá cambios locales y mantené el proyecto independiente de QHS.

La fuente de datos del piloto es `resultados/<sesión>/diario.jsonl`. Observá cómo escribe `Registro`. El archivo contiene un objeto JSON por línea. La consola muestra solo una parte de los eventos. Los diarios de replay pueden comenzar con `CONFIG` y escribirse al finalizar.

El panel es local y de solo lectura. No debe iniciar Codex, generar consultas, pedir credenciales, llamar a OpenAI o MyFundedPerps, enviar órdenes, cambiar límites o modificar el estado del piloto. Quiero poder abrirlo antes, durante o después de una sesión. El simulador debe seguir funcionando si cierro el navegador o si falla el panel.

## 2. Diseñá la pantalla principal

Diseño profesional de terminal de mercados, oscuro y legible, con fondo grafito, tipografía clara, cifras tabulares, acento cian y colores acompañados de texto para ganancias, pérdidas y alertas. Usá una jerarquía visual limpia. Priorizá 1440 × 900 y verificá también 390 × 844. Toda la interfaz en español, importes en USD y reloj en America/Argentina/Buenos_Aires con acceso a la hora UTC original.

- **Encabezado.** AscentLab, etiqueta permanente SIMULACIÓN, selector de sesión, modelo registrado, mercados, consultas realizadas o decisiones observadas sobre el máximo, hora del último evento y estado de los datos. Separá la conexión del panel, la actividad de la sesión y la posición.
- **Resumen superior.** Equity más reciente con su hora, PnL realizado, margen al piso, nivel actual y progreso hasta la meta del nivel. Tomá los valores de los eventos y del motor. Diferenciá el saldo realizado de la equity con flotante. Separá los niveles al reiniciarse la cuenta. Nunca sumes sesiones independientes. Identificá el nivel 4 y los USD 1.350 como objetivo de premio simulado.
- **Centro.** Gráfico de velas de un minuto con selector de mercado. Mostrá solo instrumentos presentes en esa sesión, incluidos NAS100, BTCUSDT, ETHUSDT o SP500 cuando corresponda. Usá `CONTEXTO_INICIAL.mercados` y `MARCAS.precios` en orden apertura, máximo, mínimo, cierre. Indicá que son precios de marca. Para el contexto inicial sin hora individual, reconstruí la secuencia anterior a `COMIENZO.utc` solo si es consistente. Mostrá propuestas y ejecuciones con símbolos distintos. Dibujá entrada, stop y objetivo de una operación únicamente con sus precios registrados.
- **Columna derecha.** Última decisión de Codex, destacada. Acción, mercado, fundamento textual, hora de referencia, hora de recepción, stop y objetivo en puntos básicos, estado de ejecución y motivo de veto o descarte. Debajo, posición simulada con cantidad, entrada, riesgo estimado y niveles de protección cuando existan. Si Codex decidió esperar, mostralo con la misma claridad que una entrada.
- **Parte inferior.** Cronología filtrable, operaciones cerradas y curva de equity con puntos observados. Al seleccionar una decisión, ubicá su vela y abrí el detalle de los eventos vinculados. Incluí precio de salida, motivo, PnL y costos disponibles. Evitá descontar dos veces la fricción o las comisiones.
- **Sesiones y agentes.** Mostrá sesiones simultáneas e históricas por separado. Si hay identificadores explícitos de agente, permití filtrar por ellos. En v0.3 una sesión puede contener muchas consultas al mismo modelo. No inventes agentes, votos, consenso, modelo efectivo o procesos internos.

## 3. Conservá la diferencia entre propuesta y operación

- `DECISION` contiene `decision.accion`, `mercado`, `stop_pb`, `objetivo_pb` y `fundamento` dentro del objeto anidado. `solo_lectura`, `recibida`, `utc`, `nivel` y `equity` pueden estar al nivel superior. Mostrá el fundamento registrado. No infieras razonamientos privados ni analices el texto para fabricar precios de ejecución.
- `solo_lectura=true` significa «Solo lectura». Una propuesta SHORT o LONG por sí sola jamás abre una posición. `ENTRADA` confirma la apertura y `SALIDA` confirma el cierre. Una instrucción CERRAR no demuestra un cierre. `VETO` y `DESCARTADA` deben conservar el motivo. Si falta evidencia de ejecución mostrá «Sin ejecución confirmada». No enlaces por mera proximidad una orden a una decisión distinta.
- En el piloto la aplicación puede corresponder al minuto siguiente. El orden de escritura y el de los tiempos de mercado pueden diferir. Conservá el número de línea. Mostrá `recibida - utc` como desfase respecto de la referencia, nunca como duración exacta de inferencia. Si `modelo` vale `auto`, mostrá «Automático».
- Soportá `SWAP`, `AMBIGUA`, `INICIO_NIVEL`, `NIVEL_SUPERADO`, finales del motor, `RESUMEN` e `INTERRUMPIDO`. Una sesión finalizada puede tener una posición simulada pendiente. Una comprobación `DATOS_OK` puede contener solo un resumen. Un archivo sin novedades no demuestra que el agente está pensando.
- No inventes precios, PnL, confianza, cantidad de consultas, estados o métricas ausentes. Mostrá «Sin dato», hora de la última observación o una etiqueta de estimación según corresponda. Si hace falta telemetría nueva, documentá la limitación y dejá esa mejora separada. No cambies la lógica de trading para completar el dashboard.

## 4. Implementación local

Preferí React, TypeScript, Vite y Lightweight Charts con un servicio Python FastAPI para leer el diario. Respetá el stack existente si ya hay una interfaz. Serví el frontend compilado y la API desde un mismo origen en `127.0.0.1`. Usá dependencias locales, sin recursos remotos en ejecución. Aislá las dependencias del monitor de las del piloto.

Cargá primero una instantánea y después las líneas nuevas por SSE o sondeo incremental cada 1–2 segundos. Usá un cursor por sesión que contemple archivo reemplazado, truncado o recreado. Tolerá escrituras parciales, reconexiones y eventos desconocidos. Una línea JSON incompleta al final espera al próximo ciclo. Una línea corrupta completa genera una advertencia y permite continuar. No dupliques eventos al reconectar ni mezcles la sesión anterior al cambiar de selector.

Limitá la lectura a diarios conocidos bajo la carpeta de resultados. No aceptes rutas arbitrarias ni escapes mediante enlaces. Renderizá los textos como datos, sin ejecutar HTML. No expongas claves, variables de entorno o archivos de configuración. El modo de demostración debe requerir selección explícita y tener una etiqueta visible. Si no hay sesiones, mostrá un estado vacío con instrucciones.

## 5. Caso real de aceptación

Usá este fragmento como fixture de prueba. Es la salida resumida de la consola, con tres eventos relevantes. Debe verse correctamente aunque no haya velas.

```jsonl
{"tipo":"COMIENZO","utc":"2026-12-24T12:46:00Z","modelo":"auto","mercados":["NAS100","BTCUSDT","ETHUSDT"],"consultas_maximas":1,"objetivo_nivel":4,"solo_simulacion":true}
{"tipo":"DECISION","utc":"2026-12-24T12:46:00Z","recibida":"2026-12-24T12:46:50Z","nivel":1,"equity":"5000","decision":{"accion":"SHORT","mercado":"NAS100","stop_pb":9,"objetivo_pb":20,"fundamento":"NAS100 muestra máximos y mínimos descendentes y cierra en el mínimo de la ventana, 27882,45. Su costo de ida y vuelta es de 2 pb frente a 10 pb en las criptos. Una recuperación sobre 27906,35 invalidaría la tesis bajista."},"solo_lectura":true}
{"tipo":"RESUMEN","estado":"IA_VERIFICADA","nivel":1,"premio_simulado_usd":"0.00","equity_usd":"5000.00","posicion_abierta":false,"menor_distancia_al_piso_usd":"250.00","operaciones_cerradas":0,"vetos":0,"minutos_ambiguos":0,"costos_usd":{"comision":"0.00","swap":"0.00","friccion":"0.00"},"consultas":1}
```

Resultado obligatorio. Debo ver «IA verificada», «SHORT propuesto en NAS100», «Solo lectura», stop de 9 pb, objetivo de 20 pb, equity de USD 5.000, margen de USD 250, 1/1 consultas, cero operaciones y ninguna posición abierta. No debe aparecer una venta ejecutada ni un gráfico inventado.

## 6. Entrega y verificación

- Entregá código funcional, instrucciones breves y `ABRIR-PANEL.cmd` para iniciar el monitor y abrir el navegador en Windows. No reemplaces `INICIAR.cmd`. Documentá requisitos, primera instalación y cómo cerrar el monitor.
- Corré la suite original antes y después. Agregá pruebas del caso anterior, apertura y cierre, veto, descarte tardío, decisión de esperar, sesión interrumpida, reinicio por nivel, archivos parciales, cambio entre dos sesiones y reconexión sin duplicados.
- Verificá el panel en un navegador agregando líneas progresivamente a un diario de prueba temporal. Confirmá que se actualice sin recargar. Probá el diseño móvil y de escritorio. No escribas en mis diarios reales ni consumas consultas a Codex para estas pruebas.
- Terminá con las instrucciones para arrancar, capturas si pudiste obtenerlas, pruebas ejecutadas y limitaciones pendientes. No declares probado en Windows lo que solo verificaste en otro sistema.

# AscentLab · piloto 0.3 y ejecución 0.4

> **Novedad de 0.4.** Se agregó un ejecutor para MyFundedPerps con modos LOCAL, SANDBOX, LIVE_READ_ONLY y LIVE. **El único modo activo por defecto es LOCAL y Live está desactivado.** Todo lo que sigue en este documento describe el simulador, que no cambió. La ejecución está en [EJECUCION.md](EJECUCION.md) y sus pruebas en [INFORME-PRUEBAS-v0.4.md](INFORME-PRUEBAS-v0.4.md).

**Para Nahue · 24 de diciembre de 2026 · Python 3.11 o superior**

Este proyecto independiente de QHS permite investigar una pregunta. Si un modelo elige el mercado y decide cuándo entrar, esperar o salir, ¿con qué frecuencia completa los cuatro primeros niveles de Ascent dentro de los plazos y con todos los costos del ensayo?

**En modo LOCAL solo simula.** No envía órdenes a MyFundedPerps, no toma control de ninguna cuenta, no elige Climb en la web ni tramita retiros. No hay experiencia de mercado validada en esta entrega. Los datos y las decisiones de la demo son ficticios.

## Inicio guiado en Windows

Leé **EMPEZAR.txt** y abrí **INICIAR.cmd**. Cada sesión usa una cartera ficticia nueva. Por defecto, el objetivo es el cuarto nivel, con un premio teórico de USD 1.350. La opción de simular los cinco niveles se conserva en el replay por consola para comparar.

| Opción | Qué verifica | Consultas máximas de IA | Éxito técnico |
|---|---|---:|---|
| 1 | Verificar precios de los mercados elegidos | 0 | DATOS_OK |
| 2 | Una respuesta válida de Codex con ChatGPT sin aplicarla | 1 | IA_VERIFICADA |
| 3 | Piloto prospectivo de unos 91 minutos | 6 | FIN_DE_PRUEBA |
| 4 | Piloto prospectivo de unas 24 horas | 96 | FIN_DE_PRUEBA |
| 5 | Comprobar la sesión local de Codex con ChatGPT | 0 | CHATGPT_OK |

Para comenzar, elegí 5, luego 1 y 2. Al verificar las conexiones podés probar 3. El menú prepara websockets 16.0 en .venv para el canal de precios. La única clave que pide es la de prueba de MyFundedPerps. Se puede definir en MFP_TEST_KEY o ingresar de forma oculta. No compartas credenciales.

### Mercados

Al presionar Enter se usan NAS100, BTCUSDT y ETHUSDT. Para probar únicamente Nasdaq, escribí NAS100. Podés seleccionar hasta ocho símbolos distintos en el menú, separados por comas. Por ejemplo, NAS100,SP500. El agente solo compara los seleccionados.

| Mercado local | Fuente | Símbolo de datos | Comisión por lado | Swap diario | Fricción de ensayo por lado |
|---|---|---|---:|---:|---:|
| NAS100 | Composite | XYZ100 | 0,0025 % | 0,015 % | 0,75 pb |
| SP500 | Hyperliquid | xyz:SP500 | 0,0025 % | 0,015 % | 0,75 pb |
| BTCUSDT, ETHUSDT | Binance | Mismo código | 0,03 % | 0,03 % | 2 pb |

NAS100 es el perpetuo simulado del Nasdaq 100 de MyFundedPerps. Sus fuentes, costos y tamaños no corresponden a los contratos NQ y MNQ de CME. El laboratorio no aplica multiplicadores, vencimientos ni rollovers del CME. El precio de marca del perpetuo puede diferir del futuro. La simulación admite cantidades fraccionarias. Falta validar las restricciones de tamaño y disponibilidad por cuenta.

Los costos se calculan por mercado, incluido el tamaño al stop y el cargo horario. La fricción es una hipótesis respecto del precio de marca, no un límite garantizado. Se pueden indicar otros perpetuos cripto USDT de Binance si tienen datos de marca en MyFundedPerps y se verificó su clase. No pongas acciones o materias primas con sufijo USDT. El importador no descubre la clase automáticamente. Una fuente sin marcas o sin historial suficiente detiene la prueba sin sustituirla.

La observación prospectiva usa precios nuevos y se ejecuta mientras la consola está abierta. Mantiene una conexión de datos y solicita los minutos de marca cerrados que faltan. Cada 15 minutos el modelo decide con las 30 velas cerradas más recientes. Se usa la apertura del minuto siguiente a recibir la respuesta si llegó a tiempo. Si llega demasiado tarde se descarta. La ejecución local se registra al recibir la vela completa, con retraso. No representa una orden en la plataforma. En las sesiones del menú se guardan eventos conforme ocurren en resultados. La tabla describe finales normales y el motor puede detener antes una sesión por sus propios límites.

Si la PC entra en suspensión, se interrumpe la conexión, faltan velas o el reloj está fuera de sincronía, el ensayo se interrumpe. No se reinicia automáticamente ni recupera una cartera de otro día. No sumes los resultados de sesiones separadas para declarar un nivel superado. Para un ensayo de varios días con cartera persistente usá el replay de un CSV continuo. Quedan pendientes las pruebas de integración con credenciales, la validación prospectiva de varios días y la evaluación de rentabilidad.

## Ejemplo sin conexión y replay por consola

Descomprimí el archivo y abrí la carpeta AscentLab en Codex. El texto de `PROMPT-CODEX.md` sirve para encargar la revisión. Los siguientes comandos se ejecutan desde esta carpeta. En Windows podés reemplazar `python` por `py -3`.

```shell
python -m unittest -v
python ascent.py demo
python ascent.py replay muestra.csv --grabacion ejemplo.jsonl --diario repeticion.jsonl
python escenarios.py
```

No hace falta una clave ni instalar paquetes para esos cuatro comandos. Los diarios usan nombres nuevos para conservar los anteriores. La demo y la repetición deben terminar con cuatro operaciones cerradas, USD 5.029,47 de equity y **DATOS_AGOTADOS**. El resultado solo verifica la aritmética con el guion del ejemplo.

## Qué hay que conseguir

Cada nivel empieza en USD 5.000. El plazo es de 30 días por nivel. Tocar USD 4.750 de equity, incluidas posiciones abiertas, o dejar vencer el plazo termina el intento. El límite es estático. La plataforma no impone consistencia ni un límite diario en Ascent.

| Nivel | Ganancia exigida | Equity objetivo | Premio al terminar ahí, tras el reparto | Ganancia exigida en unidades de USD 10 |
|---|---:|---:|---:|---:|
| 1 | USD 250 | USD 5.250 | Sin premio | 25 |
| 2 | USD 400 | USD 5.400 | USD 112,50 | 40 |
| 3 | USD 500 | USD 5.500 | USD 337,50 | 50 |
| 4 | USD 750 | USD 5.750 | USD 1.350 | 75 |
| 5 | USD 950 | USD 5.950 | USD 6.525 | 95 |

Los cinco objetivos suman USD 2.850 de ganancias simuladas en etapas separadas. Solo se cobra un premio. Los USD 6.525 equivalen al 90 % de USD 7.250 antes de descontar inscripción, cómputo, impuestos u otros gastos. No hay que llevar el saldo a USD 7.000.

Después del nivel 1 se exige verificación de identidad para desbloquear el nivel 2. Al superar el 2, 3 o 4 hay 24 horas para cobrar o continuar. Si no elegís, la plataforma asegura el premio de ese nivel. Si avanzás y fallás, lo perdés. El ensayo asume verificación inmediata y avance al minuto siguiente hasta el nivel elegido con `--hasta`. La decisión real queda en manos del titular.

### ¿Vale la pena arriesgar el cuarto premio?

Si solo mirás valor esperado bruto, continuar iguala a cobrar cuando la probabilidad de completar el nivel 5, habiendo superado el 4, es 1.350 / 6.525 = **20,69 %**. Ese valor es un umbral de indiferencia. La probabilidad real del agente se desconoce. El cálculo omite el tiempo adicional, los costos externos, las preferencias de riesgo y posibles problemas de cobro.

`escenarios.py` calcula las probabilidades exactas de alcanzar cada barrera en un juego simplificado mediante programación dinámica. Supone ganancias de USD 20 y pérdidas de USD 10 netas, tasas de acierto constantes, decisiones independientes y el mismo número de oportunidades por día. Las trayectorias paran al tocar un límite. El producto de las probabilidades supone niveles independientes. No simula el modelo, sus pausas, gaps, correlaciones ni el consumo de Codex. Es una prueba de sensibilidad. La tabla no justifica operar más veces ni aumentar el riesgo.

## Cómo decide

1. El motor prepara las últimas 30 velas cerradas de un minuto de cada mercado y una instantánea de equity, posición, costos y plazo. No entrega la vela que se usará para ejecutar. El contexto no incluye noticias, volumen, libro, indicadores externos ni datos personales.
2. El modelo puede elegir cualquier mercado del CSV, proponer LONG, SHORT, ESPERAR o CERRAR, y fijar distancias de stop y objetivo con una justificación breve. No se impone un patrón técnico, una relación beneficio/riesgo ni una cuota de operaciones. Con una posición abierta solo puede mantener o cerrar.
3. El motor valida la respuesta, calcula tamaño y deja el rastro en el diario. Cada 15 minutos vuelve a consultar por defecto. Las protecciones se evalúan en cada vela. En el replay histórico se simula la ejecución a la apertura posterior a los datos visibles, sin modelar latencia. El piloto prospectivo espera la siguiente apertura posterior a la decisión.
4. La respuesta del modelo solo contiene datos. El proceso recibe un contexto de mercado y devuelve una propuesta que debe validar el motor. Las respuestas inválidas interrumpen la corrida. El código no usa órdenes reales, ni siquiera de sandbox.

| Supuesto inicial para el laboratorio | Valor |
|---|---:|
| Riesgo estimado al stop, incluidos costos y un swap | Hasta USD 10 |
| Nocional máximo por entrada | USD 2.500 |
| Posiciones simultáneas | 1 |
| Pausa hasta el siguiente día UTC | Pérdida diaria de USD 30 o 3 operaciones perdedoras seguidas |
| Corte preventivo interno | Equity de USD 4.775 |
| Comisión, fricción y swap | Según la tabla de mercados |

Estos límites internos son hipótesis de prueba. Un salto de precio o varios cargos horarios pueden generar pérdidas superiores al riesgo estimado. La fricción se incorpora en el precio y la comisión en el saldo. El importe de fricción del diario es informativo, no debe descontarse nuevamente. Un punto básico equivale a 0,01 %. La hora del cargo tiene un desplazamiento propio por cuenta. `--offset` admite 0, 10, 20, 30, 40 o 50 minutos UTC. Por defecto se asume 0. MyFundedPerps aplica un swap fijo, no el funding variable del exchange.

## Ensayo opcional con precios históricos

El importador acepta solo una clave de prueba de MyFundedPerps con prefijo `fp_test_`, leída desde la variable local `MFP_TEST_KEY`. No pegues claves en el chat, en el diario ni en los archivos del proyecto. El programa no necesita una clave del desafío. Usá un gestor de secretos para inyectar la variable en el proceso local. Instalar la dependencia y consultar la fuente requiere conexión. La compra del desafío suele incluir 90 días de acceso al sandbox.

```shell
python -m pip install -r requirements-datos.txt
python datos.py --mercados NAS100 BTCUSDT ETHUSDT --minutos 120 --salida marcas.csv
```

El importador solo solicita `candles.history` de marca al WebSocket oficial. Se puede elegir el primer minuto con `--desde 2026-12-01T00:00:00Z`. Se usan los nombres locales de la tabla. Cada instrumento debe estar disponible en su proveedor respectivo. La disponibilidad de marcas históricas depende del proveedor. Ante datos incompletos se rechaza la descarga. Para historiales largos se requiere memoria proporcional al número de mercados y minutos.

También podés aportar CSV local. Una fila por minuto UTC y mercado con columnas `utc,mercado,o,h,l,c`, separador coma, punto decimal y marcas de apertura, máximo, mínimo y cierre. Usá velas cerradas y precios positivos, orden cronológico, sin huecos ni duplicados. La cuenta simulada comienza después de los primeros 30 minutos de contexto. El CSV debe cubrir el período a evaluar. Los USD 100.000 del sandbox no se utilizan en la simulación local.

## Codex con inicio de sesión de ChatGPT

Instalá la [CLI oficial](https://learn.chatgpt.com/docs/cli) y usá `codex login` con la opción de ChatGPT. Verificá `codex login status`. Si tu sesión usa otra forma de autenticación, el programa la rechaza sin modificarla. La opción 5 hace esa verificación sin pedir una decisión.

El menú usa `codex exec` en una carpeta temporal y una salida JSON validada. Cada invocación exige autenticación de ChatGPT y descarta las variables de claves y proveedores externos. Se pide un entorno de solo lectura sin comandos, complementos ni búsquedas web. El conector no lee el archivo de credenciales de Codex ni automatiza la web de ChatGPT. El modelo recibe datos de mercado y el estado simulado. La clave de MyFundedPerps queda fuera del proceso de Codex. Asegurate de contar con autorización para procesar los precios con tu proveedor.

El modo `auto` omite el parámetro de modelo y usa la selección predeterminada de la CLI sin cargar la configuración personal. Para elegir un modelo específico, revisá `/model` en Codex y escribí su identificador exacto al iniciar. Los modelos disponibles en la interfaz de ChatGPT pueden diferir de los habilitados en Codex. El registro guarda el identificador solicitado, incluido `auto` si se eligió esa opción. Para ensayos comparables conviene fijar un identificador.

El uso consume el cupo compartido de Codex y puede usar créditos según tu configuración. Consultá `/status` y los ajustes de uso de tu cuenta. No se presupone acceso ilimitado. Una respuesta inválida, un error de acceso o un tiempo de espera superior a 42 segundos interrumpen la sesión. No se reintenta automáticamente ni se cambia de proveedor. En el piloto, una decisión válida que llegó demasiado tarde se descarta.

### Replay sobre un archivo de precios

```shell
python ascent.py replay marcas.csv --modelo auto --max-llamadas 6 --diario piloto.jsonl
python ascent.py replay marcas.csv --grabacion piloto.jsonl --diario verificacion.jsonl
```

El máximo del replay es de 500 invocaciones por ejecución. Una invocación de Codex no equivale a una unidad fija de consumo del plan. Si faltan decisiones se registra DECISIONES_AGOTADAS. Para extender un replay histórico usá el mismo CSV y parámetros, un archivo de destino nuevo y un límite explícito.

```shell
python ascent.py replay marcas.csv --modelo auto --continuar piloto.jsonl --max-llamadas 6 --diario bloque2.jsonl
```

Las respuestas previas se reutilizan si coincide la huella del contexto. Los diarios v0.2 y los de la observación prospectiva no son entradas compatibles con el replay v0.3. Cada operación de la observación prospectiva incorpora un plazo de decisión distinto. El replay histórico guarda su diario al final de la ejecución.

## Lectura de resultados

- **META_FINAL** indica que la simulación tocó las cinco metas. El saldo tras el cierre puede quedar por debajo de la última meta por la fricción y las comisiones. El premio es hipotético.
- **COBRO_SIMULADO** indica que se eligió terminar al aprobar el nivel 2, 3 o 4 (predeterminado) con `--hasta`.
- **PISO**, **VENCIMIENTO** y **CORTE_INTERNO** distinguen infracción, plazo y protección propia.
- **DATOS_AGOTADOS**, **DECISIONES_AGOTADAS** e **INTERRUMPIDO** son ensayos inconclusos. La equity puede incluir una posición abierta. No cuentes un ensayo inconcluso como aprobado. Los dos últimos estados devuelven código de salida 2.

Las velas no revelan por qué extremo pasó primero el precio. Si stop y objetivo caben en una vela se toma el peor resultado y se registra AMBIGUA. La simulación supone movimiento continuo entre extremos y permite saltos entre velas. No reproduce profundidad, ejecuciones parciales, restricciones de noticias, límites propios de cada instrumento, liquidaciones o latencia. Los símbolos y el modelo pueden introducir sesgo de selección o conocimiento histórico. Antes de atribuirle una ventaja, hacen falta una prueba fuera de muestra y otra prospectiva con datos que el modelo no podía conocer.

## Fuentes oficiales consultadas

- [Reglas, objetivos y premios de Ascent](https://docs.myfundedperpetuals.com/guides/prize-ladders)
- [Preguntas frecuentes y automatización](https://myfundedperpetuals.com/faq)
- [Comisiones y swap](https://docs.myfundedperpetuals.com/guides/commissions-and-fees)
- [Entorno de pruebas](https://docs.myfundedperpetuals.com/sandbox) y [datos de mercado](https://docs.myfundedperpetuals.com/market-streaming)
- [Capacidades de la API](https://docs.myfundedperpetuals.com/api-capabilities) y [condiciones de uso](https://myfundedperpetuals.com/terms)
- [Autenticación en Codex](https://learn.chatgpt.com/docs/auth?surface=cli) y [modo no interactivo](https://learn.chatgpt.com/docs/non-interactive-mode)
- [Límites y créditos de Codex](https://help.openai.com/es-419/articles/11369540-using-codex-with-your-chatgpt-plan)
- [Perpetuos sobre índices](https://myfundedperpetuals.com/blog/index-perps-on-myfundedperps-trading-nas100-and-sp500-around-the-clock)

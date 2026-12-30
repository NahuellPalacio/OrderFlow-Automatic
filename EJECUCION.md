# AscentLab · ejecución 0.4

**24 de diciembre de 2026 · Windows · Python 3.11 o superior**

La versión 0.4 agrega un ejecutor para MyFundedPerps: simulación local, ejecución en Sandbox, observación de la cuenta del desafío y un ejecutor Live **desactivado por defecto**. El simulador, el escáner, el panel y el agente de Codex siguen funcionando como antes.

**Al instalar, el único modo activo es LOCAL.** Sin `ejecucion.json` no sale nada de esta PC. Una prueba técnica satisfactoria no demuestra rentabilidad.

## Estado de cada etapa

| Etapa | Estado | Quién la hace |
|---|---|---|
| Implementación | Hecha | — |
| Validación offline | Hecha: 174 pruebas de ejecución con transporte falso y reloj controlado | `python -B -m unittest` |
| Aceptación de Sandbox | **Pendiente**. La prueba está lista y deshabilitada | El titular, con `PRUEBA-SANDBOX.cmd` |
| Verificación Live de solo lectura | **Pendiente** | El titular, opción 4 de `EJECUCION.cmd` |
| Habilitación de Live | **DESACTIVADA** | El titular, después de las dos anteriores |

Nada de esto se ejecutó contra la plataforma real durante el desarrollo: no se usaron claves, no se conectó Sandbox ni Live y no se consultó a Codex.

## Modos

| Modo | Qué hace | Qué puede escribir |
|---|---|---|
| `LOCAL` | Simulador, replay y escáner de siempre | Nada fuera de la PC |
| `SANDBOX` | Operaciones de prueba en la cuenta de sandbox elegida | Entradas de mercado con SL/TP, cancelación de la entrada propia, cierre y reposición de salidas |
| `LIVE_READ_ONLY` | Lee el desafío Ascent: estado, posiciones, órdenes y riesgo | Nada. El cliente no tiene métodos de escritura |
| `LIVE` | Ejecución sobre el desafío | Lo mismo que Sandbox, solo con la sesión armada |

Cada modo externo usa su propio cliente, su host y su prefijo de clave. Si falla la conexión no se sustituye un entorno por otro. En los modos externos las posiciones, los fills y el saldo salen únicamente de la plataforma.

| | Sandbox | Live |
|---|---|---|
| Clave | `fp_test_…` | `fp_live_…` |
| REST | `https://sandbox.myfundedperpetuals.com` | `https://developers.myfundedperpetuals.com` |
| Canal de cuenta | `wss://account-stream.myfundedperpetuals.com/v1/sandbox/stream` | `wss://account-stream.myfundedperpetuals.com/v1/stream` |

El canal de precios (`wss://api-stream.myfundedperpetuals.com/v1/market-data`) es compartido y distinto del canal privado de cuenta. Sigue usándose solo para las velas de marca.

## Lanzadores

| Archivo | Para qué |
|---|---|
| `INICIAR.cmd` | Menú de siempre. Las opciones 1 a 6 son LOCAL. La 7 abre la consola de ejecución |
| `EJECUCION.cmd` | Consola de operador local: estado, diagnóstico, sesión, observación, pausar, cerrar, reanudar |
| `PAUSAR-ENTRADAS.cmd` | Pausa las entradas sin pasar por el menú |
| `PRUEBA-SANDBOX.cmd` | Prueba de integración de Sandbox. Deshabilitada hasta que la actives |
| `VOLVER-A-LOCAL.cmd` | Interruptor de función: deja el modo en LOCAL y apaga la habilitación de Live |
| `ABRIR-PANEL.cmd` | Panel de solo lectura. Muestra la ejecución leyendo el diario |

La consola corre en una terminal de esta PC. No abre puertos ni hay controles operativos en la red. Pausar y cerrar funcionan con el panel cerrado.

## Configuración

Copiá `ejecucion.ejemplo.json` como `ejecucion.json` y editá lo necesario. Sin ese archivo, o si es inválido, el sistema queda en LOCAL y lo dice al arrancar.

| Campo | Significado |
|---|---|
| `modo` | `LOCAL`, `SANDBOX`, `LIVE_READ_ONLY` o `LIVE` |
| `cuenta_permitida` | Identificador exacto de la única cuenta a usar. Obligatorio fuera de LOCAL. La opción 6 de `EJECUCION.cmd` lista los identificadores que ve una clave |
| `nivel_declarado` | Nivel de Ascent en que está la cuenta (1 a 5). Debe coincidir con el que se infiere de la plataforma |
| `vence_declarado_utc` | Vencimiento del nivel, `AAAA-MM-DDTHH:MM:SSZ`. La API no lo informa: lo declarás vos |
| `limites` | Solo se pueden endurecer. Un valor más laxo que el de v0.3 se ignora con un aviso |
| `ejecucion` | Tolerancia de deslizamiento, apalancamiento, modo de margen y plazo de envío |
| `sandbox.prueba_habilitada` | `true` para permitir `PRUEBA-SANDBOX.cmd` |
| `live.habilitado` y `live.habilitado_para_cuenta` | Habilitación local de Live, atada a una cuenta. No arma nada por sí sola |

**Nunca escribas una clave en este archivo.** Si aparece una, la configuración se rechaza.

### Claves

Se crean en [API Key Settings](https://myfundedperpetuals.com/settings?section=api-keys). Se ingresan en la consola con entrada oculta, viven solo en la memoria del proceso y no se guardan en ningún lado. No se leen de variables de entorno.

| Uso | Entorno | Nivel de acceso | Cuentas |
|---|---|---|---|
| Sandbox | Test (Sandbox) | Read And Trade | La cuenta de prueba va en `cuenta_permitida` |
| Observación del desafío | Live | Read Only | Selected Accounts, solo la cuenta Ascent |
| Ejecución Live | Live | Read And Trade | Selected Accounts, solo la cuenta Ascent |

Usá claves separadas para lectura y para ejecución. El prefijo no demuestra permisos y la API no informa el nivel de acceso de una clave ni su lista de cuentas. Lo que el programa sí comprueba: que el host informe el entorno esperado antes de enviar la clave, que la clave vea la cuenta configurada y que, en Live, vea exactamente una cuenta.

## De la propuesta al cierre

Cada paso queda en el diario con sus identificadores (`propuesta_id`, `intencion_id`, `client_order_id`, `order_id`).

| Evento | Qué significa |
|---|---|
| `EJ_PROPUESTA` | Codex propuso LONG o SHORT. Todavía no se envió nada |
| `EJ_VETO` | No se envía. El motivo dice si fue un control local o un rechazo de la plataforma |
| `EJ_ENVIO` | La intención se guardó en disco y la solicitud salió |
| `EJ_ACEPTACION` | La plataforma aceptó. **Aceptación no es ejecución** |
| `EJ_INCIERTA`, `EJ_RECUPERADA`, `EJ_SIN_EFECTO` | No hubo respuesta clara; se buscó la orden existente; la plataforma no la registra |
| `EJ_FILL_PARCIAL`, `EJ_FILL_TOTAL` | Ejecuciones informadas por la plataforma |
| `EJ_PROTECCION` | Cobertura de stop y objetivo: confirmada, parcial, faltante o restablecida |
| `EJ_EMERGENCIA` | Restablecer protección, cerrar o alerta para intervención manual |
| `EJ_CIERRE` | Cierre confirmado, o **cierre sin confirmar** |

Reglas del ejecutor:

- **Una posición global.** Con una posición, una entrada pendiente o una respuesta incierta no se abre nada en ningún mercado. Sin piramidación, martingala ni reversión.
- **Solo entradas de mercado** con tolerancia de deslizamiento explícita y SL/TP nativos adjuntos desde la solicitud inicial. Sin ambos, el cliente no envía.
- **Tamaño con Decimal**, a partir de una cotización ejecutable del momento, nunca del cierre de una vela. Se redondea hacia menor exposición y el riesgo se recalcula después. Si el mínimo del mercado supera el presupuesto, veto.
- **Un envío por decisión.** La intención y sus identificadores se guardan antes de enviar. Ante una duda se busca la orden por `client_order_id`; no se crea otra y una entrada vencida no se reenvía.
- **Protección verificada** después de cada fill y de cada cambio de la posición: identificadores, lado, cantidad, precios, estado y vínculo con la entrada.
- **Emergencia independiente de Codex.** Con exposición sin protección confirmada se bloquean las entradas, se relee la plataforma y se intenta reponer el stop y el objetivo. Si no se puede, se cierra la exposición gestionada. Nunca se aumenta ni se invierte. Sin conexión, permisos o certeza queda una alerta y el incidente abierto.
- **Vigilancia en un hilo propio.** Procesa el canal de cuenta y los controles de riesgo cada segundo. Si Codex tarda o se queda sin cupo, se suspenden las entradas y la vigilancia sigue. No se reintenta la inferencia.

**Un stop reduce el riesgo. No garantiza el precio de salida ni el límite de pérdida.** El riesgo estimado es una hipótesis. Según la documentación, en Binance, Bybit y Hyperliquid el stop se dispara con el último precio operado y en Composite, Veranta y Ostium con el precio de marca. NAS100 usa Composite y SP500 usa Hyperliquid.

## Límites internos

| Límite | Valor |
|---|---:|
| Posiciones simultáneas | 1 |
| Riesgo estimado por entrada | USD 10 |
| Nocional máximo por entrada | USD 2.500 |
| Pérdida diaria que pausa hasta el próximo día UTC | USD 30 |
| Pérdidas consecutivas que pausan | 3 |
| Reserva sobre el piso (corte preventivo en USD 4.775) | USD 25 |

Se aplica siempre la condición más restrictiva. El saldo inicial del día, la racha, la pausa y el corte se guardan en el registro: reiniciar el programa no los reinicia. El día UTC nuevo renueva la base diaria, la racha y la pausa diaria. El corte preventivo y los bloqueos del operador no se levantan solos.

### Sandbox no es Ascent

El Sandbox estándar parte de USD 100.000 y tiene reglas propias. El programa muestra por separado la cuenta de prueba y una **referencia Ascent de USD 5.000**, calculada como 5.000 más la variación neta desde un punto de partida conciliado. El tamaño se calcula sobre esa referencia y no escala con el saldo. El diagnóstico lista las discrepancias con el plan Ascent. Un ensayo en Sandbox demuestra integración técnica, no rendimiento ni aprobación del desafío.

## Controles de emergencia

**Pausar entradas** (`PAUSAR-ENTRADAS.cmd` o P en la consola). Impide nuevas aperturas desde ese instante y cancela las entradas pendientes propias. Mantiene la vigilancia y las protecciones. La pausa persiste hasta que la levantes.

**Cerrar y bloquear** (C en la consola). Pide escribir `CERRAR <ENTORNO> ····<últimos 4 de la cuenta>`. Bloquea entradas, cancela las entradas propias, verifica fills en tránsito y cierra únicamente la exposición que abrió AscentLab. Las protecciones quedan puestas mientras haya exposición. Concilia hasta confirmar posición cero y ausencia de órdenes propias, o deja la alerta **Cierre sin confirmar**. No usa cancelación masiva ni cierre masivo.

Si hay un ejecutor en marcha, la consola le pasa el pedido. Si no lo hay, pide la clave con permiso de operar y lo hace ella misma.

**Reanudar** (R). Lista los bloqueos del operador y levanta los que escribas por nombre. No arma Live y no levanta un incidente mientras haya una intención viva.

El panel no tiene botones de acción. Solo muestra el diario.

## Recuperar el estado

El registro durable está en `estado\<entorno>\<marca>\libro.sqlite3`, uno por entorno y cuenta. No lo edites. El diario JSONL es solo para mirar.

- **Qué quedó guardado, sin red:** `EJECUCION.cmd`, opción 1. Muestra bloqueos, intención viva, incidentes abiertos y estado de riesgo.
- **Al abrir una sesión** el programa reconstruye antes de admitir decisiones: resuelve operaciones a medias, lee cuenta, órdenes y posiciones, y recupera los fills que falten del histórico paginado.
- **Respuesta incierta.** Entradas bloqueadas hasta encontrar la orden o confirmar, con el plazo vencido, que la plataforma no la registra.
- **Hueco, silencio o replay incompleto del canal de cuenta.** Entradas bloqueadas hasta recibir un estado completo.
- **Actividad externa.** Una posición, una orden o un fill que el programa no originó bloquea las entradas. No se apropia de nada ajeno. Revisá la cuenta y usá Reanudar.
- **Cambio de nivel o de estado de la cuenta.** Desarma Live y bloquea, aunque el identificador sea el mismo. Actualizá `nivel_declarado` y `vence_declarado_utc` y volvé a armar a mano.
- **Meta del nivel 4.** El programa avisa y bloquea. **La decisión de cobro la tomás vos en la plataforma.** No automatiza identidad, Climb, Cash Out ni cobros.

## Desactivar el sistema

1. Si hay exposición, `EJECUCION.cmd` → C, o cerrala en la plataforma.
2. `VOLVER-A-LOCAL.cmd`.
3. Opcional: revocá las claves en la plataforma.

Volver a LOCAL no cierra posiciones: una posición abierta sigue en la plataforma con sus protecciones.

## Prueba de integración de Sandbox

Está deshabilitada y **no se ejecutó**. Para iniciarla:

1. En `ejecucion.json`: `"modo": "SANDBOX"`, la cuenta de sandbox en `"cuenta_permitida"` y `"sandbox": {"prueba_habilitada": true}`.
2. Abrí `PRUEBA-SANDBOX.cmd`. Necesita el entorno `.venv` del piloto (INICIAR.cmd, opción 1, una vez).
3. Ingresá la clave `fp_test_` con entrada oculta. Vas a ver la cuenta elegida y la operación propuesta.
4. Escribí la confirmación que pide. Sin ella no se envía nada.

Valida, en orden: conexión y cuenta, diagnóstico sin bloqueos, canal de cuenta, apertura protegida dentro del límite, fills, salidas nativas, desconexión controlada y reanudación, conciliación, cierre y ausencia de exposición y órdenes residuales. Si un paso falla, informa qué quedó pendiente en la cuenta. Si termina bien, registra la evidencia de Sandbox.

Sandbox admite 30 lecturas por minuto y 60 por hora con clave. La prueba usa entre 20 y 25: no la repitas más de una vez por hora.

## Camino a Live

Live exige, todo junto: `modo` LIVE, `live.habilitado` con la misma cuenta en `live.habilitado_para_cuenta`, evidencia de una prueba de Sandbox completa con esta versión, una conciliación en `LIVE_READ_ONLY` de esa cuenta y ese nivel en las últimas 24 horas, estado conciliado sin bloqueos y la frase `ARMAR LIVE ····<cuenta> NIVEL <n>` escrita en esa sesión.

El armado vive en la memoria del proceso. Se pierde al cerrar, al reiniciar y ante cualquier transición de la cuenta. Ingresar una clave, abrir el panel, cargar una configuración anterior o aprobar Sandbox no arma nada. `EJECUCION.cmd`, opción 5, muestra qué falta.

## Incertidumbres del contrato público

Contrastadas con la documentación oficial el 24 de diciembre de 2026. La API está en beta y puede cambiar.

| Tema | Qué se sabe | Qué hace el programa |
|---|---|---|
| Nivel de Ascent y vencimiento | La API no los informa | Infiere el nivel de la meta de ganancia, exige que coincida con el declarado y bloquea si no. El vencimiento es declarado |
| Permisos de la clave | No hay endpoint que los informe | No los prueba con una orden. En solo lectura bloquea las escrituras en el cliente |
| `expected_price` en órdenes de mercado | Obligatorio según la guía, opcional según el esquema | Lo envía siempre |
| Entrada ejecutada sin poder colocar SL/TP | Sin documentar | Verifica las salidas después del fill y aplica la emergencia |
| Fill parcial de una orden de mercado | La guía dice que no queda parcial | Lo maneja igual |
| Estado `passed` pendiente de Climb o Cash Out | Sin documentar | Cualquier cambio de estado desarma y bloquea |
| Retención de la clave de idempotencia | Sin documentar | No depende de ella: recupera por `client_order_id` |
| Fuente de disparo del stop por «Last» | Confirmado en la guía de la API | Se informa en cada envío. No se modela |
| Restricciones por noticias en Ascent | Sin restricción publicada para evaluación | El diagnóstico informa las ventanas del calendario. El ejecutor no bloquea por noticias en esta versión |
| Topes de exposición y apalancamiento de Ascent | Remiten a los de Elite, sin cifras | Usa apalancamiento 1 y el tope de la política de la cuenta |

Pendientes de esta versión: la sesión de ejecución usa selección manual de mercados. El ejecutor ya valida el conjunto de candidatos que vio Codex, pero falta conectar el escáner con los modos externos. El escáner sigue siendo solo LOCAL.

## Pruebas

```shell
py -3 -B -m unittest
py -3 -B -m unittest discover -s ejecucion\pruebas -t .
```

La primera corre todo: simulador, escáner y ejecución. La segunda, solo la ejecución. No usan red, claves ni Codex. El diagnóstico rápido de `INICIAR.cmd` no incluye las pruebas de ejecución: LOCAL no depende de este paquete. El detalle está en `INFORME-PRUEBAS-v0.4.md`.

## Fuentes oficiales contrastadas

- [Capacidades de la API](https://docs.myfundedperpetuals.com/api-capabilities), [autenticación](https://docs.myfundedperpetuals.com/authentication) y [claves](https://docs.myfundedperpetuals.com/settings/api-keys)
- [Sandbox](https://docs.myfundedperpetuals.com/sandbox), [ejecución](https://docs.myfundedperpetuals.com/trading-with-api), [idempotencia](https://docs.myfundedperpetuals.com/idempotency) y [errores y límites](https://docs.myfundedperpetuals.com/errors-and-rate-limits)
- [Canal de cuenta](https://docs.myfundedperpetuals.com/account-streaming), [precios](https://docs.myfundedperpetuals.com/market-streaming), [OpenAPI](https://docs.myfundedperpetuals.com/openapi.yaml) y [AsyncAPI](https://docs.myfundedperpetuals.com/asyncapi.yaml)
- [Política de trading](https://docs.myfundedperpetuals.com/trading-policy) y [paginación](https://docs.myfundedperpetuals.com/pagination)
- [Reglas de Ascent](https://docs.myfundedperpetuals.com/guides/prize-ladders), [preguntas frecuentes](https://myfundedperpetuals.com/faq) y [condiciones de uso](https://myfundedperpetuals.com/terms)

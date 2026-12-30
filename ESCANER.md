# AscentLab · escáner automático de mercados

**Solo simulación.** El escáner descubre mercados, los ordena y arma una lista de hasta cinco. Codex decide si entra, en cuál y en qué dirección, o si espera. El motor de la versión 0.3 conserva una sola posición, el tamaño, los topes y las salidas. No hay órdenes externas, retiros, claves Live ni facturación por API.

El puntaje ordena mercados por condiciones de ejecución y movimiento reciente. **No es una probabilidad de éxito** y no indica dirección.

## Cómo se usa

1. Abrí **INICIAR.cmd** y elegí **6 · Escáner automático**. Las opciones 1 a 5 del modo manual no cambian.
2. Presioná Enter para leer el catálogo oficial de sandbox, que es público y no usa credenciales. También podés indicar la ruta de un catálogo local de prueba, como `catalogo_prueba.json`. El lanzador muestra la cobertura real antes de seguir.
3. Elegí el modo.

| Modo | Qué hace | Consultas a Codex |
|---|---|---:|
| A | Cobertura y ranking durante unos 5 minutos, sin IA y sin cartera | 0 |
| B | Una consulta de verificación sobre los cinco mejores, sin aplicarla | 1 |
| C | Simulación de unos 91 minutos | hasta 6 |
| D | Simulación de unas 24 horas | hasta 96 |

4. Los modos B, C y D verifican la sesión de ChatGPT en Codex CLI y piden confirmar la cantidad de consultas, igual que el modo manual. Todos piden la clave de prueba `fp_test_`, que solo se usa para leer precios.
5. Abrí **ABRIR-PANEL.cmd** y mirá la pestaña **Escáner**. Sin credenciales podés verla con «Ver una demostración con datos ficticios» y la sesión `demo-escaner`.

Para probar todo sin conexión: `py -3 -B -m unittest` y **MEDIR-ESCANER.cmd**.

## Qué mercados entran

El catálogo se lee con `GET /v1/markets` del entorno de pruebas. Lectura real del 24 de diciembre de 2026:

- Publica 79 mercados, solo con los doce campos obligatorios. La operación no pagina.
- **No publica la clase, el horario ni la moneda de cotización.** Oro, plata, petróleo y acciones figuran en Binance con código terminado en USDT, igual que las criptos. El Nasdaq figura como `XYZ100` en `composite`.
- Por eso la clase sale de una tabla explícita por identificador y nunca del sufijo. Sin tocar nada entran **NAS100, SP500, BTC, ETH, SOL, XRP y BNB**. Los otros 72 se muestran como «clase sin verificar» y no reciben entradas.

Para sumar un mercado, verificá su clase y agregalo en `escaner.json`, copiado de `escaner.ejemplo.json`:

```json
{"clases_por_mercado": {"binance|DOGEUSDT": "cripto"}}
```

Forex, acciones y materias primas quedan deshabilitados aunque tengan clase. Para habilitar una clase hay que agregarla en `clases` y fijar su fricción en `friccion_pb`, después de validar sus sesiones y costos en el sandbox. NAS100 es el perpetuo de MyFundedPerps: no es NQ ni MNQ y no usa sus multiplicadores.

Si no hay acceso al catálogo, el lanzador lo dice, informa cobertura cero y deja el modo manual. Nunca usa una lista fija como si fuera el universo.

## Fórmula `escaner-2`

Sobre los mercados aptos de un mismo corte:

| Componente | Peso | Cómo se mide |
|---|---:|---|
| Movimiento | 35 % | Mediana del rango verdadero de las últimas 15 velas, en pb sobre el cierre anterior. Cada rango se recorta a 500 pb |
| Liquidez | 35 % | Profundidad en USD del lado más débil del libro dentro de ±10 pb del punto medio. Precio por cantidad |
| Costo | 30 % | Costo total estimado de ida y vuelta para USD 2.500: dos comisiones, cruce del libro y una hora de swap |

Cada componente pasa a percentil 0 a 100 con rango medio en empates. El del costo se invierte. Con un solo apto o si todos empatan, vale 50. Se ordena por puntaje exacto, luego menor costo, luego identificador. El cruce del libro ya contiene spread y deslizamiento y no se suman otra vez. El panel muestra aparte lo que contabiliza el motor, que usa su fricción fija.

Un mercado queda fuera del ranking, con su motivo, si su movimiento es menor que **1 pb por minuto**, si no tiene 30 velas consecutivas, si no hubo marcas en el último minuto, si el libro tiene más de 30 segundos, está incompleto o no alcanza para USD 2.500, o si el catálogo lo excluye.

El mínimo de movimiento (`movimiento_minimo_pb` en `escaner.json`, 0 lo desactiva) se agregó en `escaner-2`. En la primera corrida real, NAS100 quedó segundo moviéndose 0,34 pb por minuto, con la bolsa de EE. UU. cerrada, mientras las criptos se movían entre 7 y 11 pb. El valor de 1 pb es una elección inicial, no un resultado medido. Frena entradas nuevas: una posición ya abierta se sigue vigilando y se puede cerrar.

## Tiempos y datos

- Una conexión persistente. Las velas de marca se arman con los ticks `mark` de cada minuto UTC. Punto medio y último cruce se guardan aparte. El histórico se usa solo para la ventana inicial y para reparar huecos.
- Límites oficiales respetados: 32 símbolos por suscripción, 64 libros por conexión (se usan 60) y 30 históricos por minuto (se usan 24).
- Con más de 60 aptos hay dos etapas: todos con datos livianos y 60 con libro. Entran primero la posición abierta y los siete prioritarios; el resto rota cada 5 minutos de forma reproducible.
- El ranking se actualiza al cierre de cada minuto, 2 segundos después. Codex recibe una sola consulta conjunta cada 15 minutos. Sin candidatos y sin posición, el escáner registra su abstención y no consulta.
- El movimiento que ve Codex va como `movimiento_por_minuto_pb`, con la aclaración de que no es el recorrido de una operación. Las corridas anteriores a este cambio lo enviaban como `movimiento_pb`, y Codex lo comparaba con el costo de ida y vuelta.
- La propuesta se aplica en la apertura del minuto siguiente, como en el modo manual. Antes se revalida: si el mercado dejó de ser apto se registra un veto y no se cambia de mercado.
- Con posición abierta Codex solo recibe ese instrumento y puede mantener o cerrar. Las protecciones se evalúan cada minuto. Si falta su precio se bloquean las entradas, se intenta recuperar con histórico y, si no se puede, la simulación se interrumpe sin inventar una salida.

### Medición simulada, método anterior contra escáner

Mismo mercado inventado, mismas demoras de red y mismo modelo falso. Tiempos desde el cierre de referencia, en operación estable. Plazo de aplicación: 59 s.

| Mercados | Respuesta | Método | Consultas | Tardías | Inicio mediana | Inicio p95 | Recepción mediana | Recepción p95 | Cobertura | Arranque en frío |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 34 s | anterior | 6 | 0 | 16,5 s | 16,7 s | 50,5 s | 50,7 s | 100 % | 4 s |
| 3 | 34 s | escáner | 6 | 0 | 2,0 s | 2,0 s | 36,0 s | 36,0 s | 100 % | 110 s |
| 8 | 34 s | anterior | 6 | 6 | 27,6 s | 28,0 s | 61,6 s | 62,0 s | 100 % | 16 s |
| 8 | 34 s | escáner | 6 | 0 | 2,0 s | 2,0 s | 36,0 s | 36,0 s | 100 % | 110 s |
| 8, 24 h | 20 a 45 s | anterior | 96 | 58 | 27,7 s | 28,0 s | 61,3 s | 71,4 s | 100 % | 16 s |
| 8, 24 h | 20 a 45 s | escáner | 96 | 0 | 2,0 s | 2,0 s | 35,6 s | 45,9 s | 100 % | 110 s |
| 32 | 34 s | anterior | 0 | sin dato | sin dato | sin dato | sin dato | sin dato | 0 % | no completa |
| 32 | 34 s | escáner | 6 | 0 | 2,0 s | 2,0 s | 36,0 s | 36,0 s | 100 % | 170 s |
| 70 | 34 s | escáner | 6 | 0 | 2,0 s | 2,0 s | 36,0 s | 36,0 s | 85,6 % | 230 s |

La línea base se confirma: ocho mercados suman siete pausas de 2,1 s, 14,7 s, después de los 12 s de espera del cierre. El método anterior consulta a los 27,6 s y una respuesta de 34 s llega tarde. El escáner consulta a los 2 s. **El arranque en frío es más lento**: el minuto de la conexión no se arma con ticks y se espera a que cierre. El método anterior pide ocho históricos por minuto; el escáner pidió ocho en las 24 horas. Estos tiempos no dicen nada sobre la rentabilidad.

## Diario

`resultados/<sesión>/diario.jsonl` conserva los eventos de la versión 0.3 y agrega otros con `v: 1` y el identificador de `sesion`. Las sesiones 0.3 se leen igual que antes.

| Evento | Contenido |
|---|---|
| `COMIENZO` | Igual que antes, más `modo: "escaner"` y `esquema` |
| `ESCANER` | Fórmula, ajustes, origen del catálogo, columnas y ficha de cada instrumento con su motivo de exclusión |
| `COBERTURA` | Cuántos hay en cada etapa, qué quedó sin cobertura y los de observación liviana. Se escribe cuando cambia |
| `RANKING` | Uno por minuto: corte, aptos, top, llegada de datos, duración del cálculo y una fila por mercado evaluado |
| `CONSULTA` | Número de consulta, corte y la lista exacta enviada a Codex con sus valores de ese corte |
| `DECISION` | Igual que antes, más `consulta`, `enviados` y `tiempos` medidos con reloj monotónico |
| `ABSTENCION` | El escáner no consultó, con su motivo |
| `VETO` | Igual que antes, con `origen` motor o escáner |
| `INCIDENTE`, `RECUPERACION` | Falta el precio de la posición y cómo se resolvió |
| `HISTORIAL` | Ventana de velas con hora explícita para un mercado que completó su historial después del inicio |

`recibida - utc` incluye la espera previa. La duración de la inferencia es `tiempos.codex_s`. No se guardan libros completos ni secretos. Con 8 mercados el diario crece unos 2,5 KB por minuto; con 60, unos 10 KB.

## Qué está validado y qué falta

**Validado en simulación**, con reloj y proveedor simulados y sin credenciales: selección de 0, 1, 3, 5 y 8 elegibles; catálogos de 8, 32 y más de 64; mismo ranking con las entradas en otro orden; exclusiones motivadas; posición que baja al puesto 12; propuesta fuera de lista, tardía y de solo lectura; reconexión, cuota agotada y dos sesiones simultáneas; diario antiguo y línea parcial; conjunto exacto por consulta.

**Verificado contra el servicio real**: solo la forma del catálogo público y los identificadores de los siete mercados prioritarios.

**Falta comprobar con el sandbox**, porque exige tu clave de prueba y tu cupo de Codex:

- Que el canal entregue los eventos como describe la guía. Los `events` no declaran su tipo: se identifican por la suscripción.
- Que las suscripciones a `ticks` no cuenten para el límite de 64 instrumentos, que la guía solo aplica a velas, libros y operaciones.
- Cuántos niveles trae el libro y cada cuánto se repite si el mercado está quieto. El máximo de 30 s puede excluir un mercado tranquilo.
- La diferencia entre las velas armadas con ticks y las de histórico del proveedor.
- El hilo lector en una sesión real larga. En las pruebas el canal se recorre paso a paso.
- Sesiones y costos reales de Forex, acciones y materias primas.

## Límites conocidos

- La clase de cada mercado es una tabla local. Si la plataforma cambia un identificador, ese mercado queda sin verificar hasta actualizarla.
- El motor no redondea la cantidad al incremento del catálogo. El escáner guarda mínimos e incrementos y excluye lo que no llega al mínimo.
- Tras un corte de conexión, los minutos afectados quedan como hueco hasta repararse con histórico, a razón de 24 por minuto.
- Una respuesta inválida de Codex o una propuesta fuera de la lista detiene la sesión, como en la versión 0.3.

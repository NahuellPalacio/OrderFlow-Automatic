# Claude Code · Escáner de mercados y ranking para AscentLab

Trabajá en mi copia local de AscentLab para Windows. Implementá el escáner en el backend, integralo con el piloto de Codex y mostrá el ranking en el frontend. Entregá código funcionando, pruebas reproducibles e instrucciones de arranque. Quiero ver qué mercados se evaluaron, cuáles llegaron a Codex, por qué quedaron afuera los demás y qué terminó haciendo el simulador.

## 1. Punto de partida

- Leé las instrucciones del proyecto y revisá `instrumentos.py`, `datos.py`, `piloto.py`, `agente.py`, `motor.py`, `iniciar.py`, `ascent.py`, los diarios de ejemplo, el frontend y sus tests. Si existe `PROMPT-CLAUDE-ASCENTLAB-FRONT.md`, usalo como referencia para la interfaz. Respetá las modificaciones locales.
- En v0.3 hay 59 pruebas de referencia. Ejecutá la suite actual antes y después. Si el proyecto avanzó, documentá las diferencias y adaptate al código vigente. Conservá el modo manual y agregá la opción **Escáner automático** en el lanzador. No cambies el comportamiento de los diarios históricos.
- Mantené la simulación local, una sola posición global, las protecciones actuales y el objetivo del nivel 4. Conservá Codex CLI con inicio de sesión de ChatGPT. Solo se admite la clave de pruebas de MyFundedPerps para lectura de mercado. No habilites operaciones externas, retiros, claves Live, facturación por API de OpenAI ni cambios en QHS. Durante el desarrollo usá dobles de prueba sin credenciales ni consumo del plan.

## 2. Catálogo y cobertura

Descubrí el universo disponible con el catálogo oficial de sandbox, mediante la operación de lectura documentada `GET /v1/markets`. Respetá la paginación y verificá los nombres reales de los campos en la documentación. Separá instrumentos publicados, instrumentos observados con datos recientes y candidatos aptos para simular una entrada.

- Guardá por instrumento su identificador, símbolo visible, proveedor y código exacto de datos, clase, horario, estado, mínimos, incrementos y costos aplicables. No deduzcas la clase por el sufijo USDT. No mezcles libros de dos proveedores ni dupliques el mismo subyacente.
- Verificá primero NAS100, SP500, BTC, ETH, SOL, XRP y BNB. Sumá oro, plata, petróleo, acciones y Forex cuando se puedan validar sus identificadores, sesiones y costos. NAS100 de MyFundedPerps es un perpetuo. No uses los multiplicadores de NQ o MNQ.
- Si faltan datos de un instrumento, mostralo con el motivo concreto y excluilo de nuevas entradas. Ejemplos válidos son mercado cerrado, fuente sin cobertura, historial incompleto, libro vencido o costos sin verificar. No sustituyas fuentes silenciosamente.
- Si no hay acceso al catálogo, conservá el modo manual e informá la cobertura real. Permití probar el descubrimiento con un catálogo local de prueba, claramente identificado. No presentes una lista fija como si fuera el universo disponible.

## 3. Datos y tiempo de respuesta

En la v0.3, `datos.obtener` espera 2,1 segundos entre pedidos. Ocho mercados introducen 14,7 segundos de espera programada por tanda, además del tiempo de red. Verificá esa línea base. El objetivo es que agregar mercados no deje a Codex sin tiempo para responder.

1. Separá la recepción de datos del cálculo del ranking, de la consulta a Codex y de la actualización del panel. Mantené conexiones persistentes, suscripciones agrupadas por proveedor y una caché por instrumento. Respetá los límites oficiales de conexiones, suscripciones, concurrencia e histórico. No elimines las pausas para reemplazarlas por solicitudes sin límite.
2. Usá datos de marca para las velas del piloto. Comprobá el tipo de precio de cada canal. Si solo hay ticks de marca, agregalos en minutos UTC y validá continuidad. Conservá la distinción entre marca, último cruce y punto medio. Usá histórico para inicialización y reparación de huecos, con control de cuota y retroceso ante fallos.
3. Si la capacidad impide seguir todo con igual detalle, aplicá dos etapas. Primero observá el universo amplio con datos livianos. Después mantené ventanas completas y libro para los preseleccionados. Rotá los candidatos de forma reproducible. Mostrá cuántos están en cada etapa y qué quedó fuera de cobertura.
4. Para cada corte usá una instantánea inmutable con datos recibidos a tiempo. Exigí 30 velas cerradas consecutivas de un minuto por candidato y controlá antigüedad del libro. No uses la vela futura ni esperes indefinidamente a un símbolo lento. Recuperá cortes de conexión sin duplicar minutos, decisiones ni operaciones.
5. Actualizá el ranking al cierre de cada minuto. Conservá la consulta de Codex cada 15 minutos, los topes de 1, 6 y 96 del menú y el plazo de aplicación de v0.3. Una consulta conjunta por ciclo como máximo. No llames a Codex por instrumento, por actualización visual ni al reconectar. Si no hay candidatos y estamos sin posición, registrá abstención del escáner y omití la consulta.
6. Registrá por separado el cierre de referencia, la llegada de datos, la duración del ranking, el inicio y fin de Codex, el plazo de ejecución y los descartes. Medí duraciones con reloj monotónico. La diferencia entre `utc` y `recibida` incluye la espera previa y no mide por sí sola la inferencia.

## 4. Ranking reproducible y decisión autónoma

El escáner ordena mercados por condiciones de ejecución y movimiento reciente. Codex conserva el criterio de entrada y dirección. La puntuación no representa una probabilidad de éxito.

Implementá esta hipótesis inicial, versionada y configurable, junto con pruebas de sensibilidad. Si necesitás modificarla por una limitación de los datos, explicá y probá el cambio.

- **Movimiento reciente, 35 %.** Mediana del rango verdadero de las últimas 15 velas en puntos básicos sobre el cierre anterior. Limitá el efecto de valores extremos.
- **Liquidez, 35 %.** Profundidad disponible en USD del lado más débil dentro de una banda común alrededor del punto medio. Indicá la banda, la edad del libro y el método de conversión. Un libro incompleto o vencido queda sin puntuación.
- **Costo, 30 %.** Menor costo total estimado recibe más puntos. Usá una referencia nocional común y documentada, comisiones de ambas ejecuciones, costo estimado de cruzar el libro y swap para un horizonte común. No dupliques spread o deslizamiento cuando ya estén incluidos en la estimación. Desglosá los componentes y distinguí estimaciones de costos contabilizados por el motor.

Antes de ordenar, excluí mercados sin datos suficientes o sin profundidad para el nocional de referencia. Convertí cada componente a percentil entre 0 y 100 dentro del mismo corte. Invertí el percentil del costo. Usá rango medio en empates y valor neutral 50 si todos empatan o hay un solo candidato. Documentá los umbrales, ordená por puntaje sin redondear y resolvé empates por menor costo y luego identificador estable. Si hay menos de cinco elegibles, enviá solo los existentes.

**Sin posición abierta**, pasá a Codex hasta cinco candidatos con sus velas y costos, junto con el estado de cuenta. Permití LONG, SHORT o ESPERAR. Validá que el símbolo de entrada pertenezca al conjunto exacto de esa consulta. El agente puede elegir cualquiera de los cinco o abstenerse. Revalidá vigencia, elegibilidad y riesgo antes de aplicar la propuesta. Si algo cambió, registrá el veto. No cambies el mercado de la propuesta.

**Con posición abierta**, seguí vigilando su instrumento aunque caiga al último puesto. Mostralo aparte y priorizá sus datos. El ranking continúa como referencia y Codex solo puede mantener o cerrar la posición. Evaluá las protecciones cada minuto, independientemente del modelo. Si falta el precio de la posición, bloqueá entradas, indicá el incidente y aplicá una recuperación verificable o interrumpí la simulación. Nunca inventes un precio de salida.

## 5. Diario y panel

Extendé `resultados/<sesión>/diario.jsonl` con eventos compatibles y versionados. Incluí identificación de sesión y corte, versión de fórmula, cobertura, componentes, costos, puntaje, exclusiones, lista exacta enviada a Codex y tiempos. Vinculá cada consulta, decisión, descarte, veto, entrada o salida con identificadores estables cuando corresponda. Conservá la lectura de sesiones v0.3. Evitá guardar libros completos por segundo o cualquier secreto.

Integrá una pestaña **Escáner** en el panel existente. Si aún no está implementado, creá una vista local funcional con React, TypeScript y un servicio Python de solo lectura en 127.0.0.1. Mantené el estilo oscuro y la hora de Buenos Aires con UTC accesible.

- Arriba, mostrá cobertura, mercados aptos y excluidos, última actualización, próxima consulta estimada y estado de la posición.
- En el centro, una tabla con puesto, símbolo, clase, precio de marca, movimiento en pb, profundidad en USD, spread, costo total en pb, puntaje y estado. Permití buscar, ordenar y filtrar sin cambiar el ranking que recibe Codex.
- Distinguí **Top 5 actual**, **enviados en la última consulta**, **elegido por Codex** y **posición simulada**. Mostrá cuándo difieren. Fijá la posición abierta aunque cambie el filtro.
- Al seleccionar una fila, abrí el gráfico y el desglose de la puntuación o el motivo de exclusión. Mostrá la justificación registrada por Codex solo donde exista. Si eligió ESPERAR, dejalo explícito. Una decisión de solo lectura nunca dibuja una entrada ejecutada.
- Actualizá sin recargar, tolerá líneas parciales y reconexiones, y aislá las sesiones. Si un diario anterior no tiene ranking, mostrá “Ranking no registrado”. Cerrar el panel no debe detener el piloto. Probá escritorio y móvil.

## 6. Pruebas y entrega

Verificá los siguientes casos con reloj y proveedores simulados.

| Caso | Resultado exigido |
|---|---|
| 0, 1, 3, 5 y 8 elegibles | Selección de hasta cinco, sin relleno, sin duplicados y sin consulta vacía |
| 8, 32 y más de 64 instrumentos de catálogo | Cobertura visible, sin exceder cuotas ni bloquear el motor |
| Misma información en distinto orden | Mismo ranking, candidatos y puntajes |
| Mercado cerrado, libro viejo o hueco en velas | Exclusión motivada, los demás continúan |
| Posición en NAS100 que baja al puesto 12 | Continúan sus protecciones y se impide una segunda entrada |
| Propuesta fuera de lista, tardía o de solo lectura | Cero entradas y estado correcto en el panel |
| Reconexión, cuota agotada y dos sesiones simultáneas | Sin consultas duplicadas, órdenes ficticias ni mezcla de sesiones |
| Diario antiguo y línea parcial | Lectura compatible, sin inventar ranking |
| Ranking cambia entre dos consultas | La interfaz conserva el conjunto exacto que vio Codex |

Compará el método anterior y el nuevo con las mismas entradas y demoras de red. Incluí el caso de ocho mercados y una respuesta simulada de 34 segundos. Reportá mediana, p95, descartes por tardanza, porcentaje de cobertura y consultas a Codex. Separá arranque en frío de operación estable. No atribuyas rentabilidad a una mejora de latencia.

Entregá el código, configuración de ejemplo, lanzadores para Windows, pruebas, capturas del panel si podés obtenerlas y una guía breve. Indicá qué validaste con datos simulados y qué queda por comprobar con el sandbox. Si no hay acceso a servicios externos, completá la implementación y las pruebas locales. No actives el desafío ni uses credenciales reales.

### Referencias oficiales para verificar al implementar

- [Catálogo de mercados](https://myfundedperpetuals.com/markets)
- [Alcance de la API](https://docs.myfundedperpetuals.com/api-capabilities)
- [Datos de mercado, identidad de instrumentos y cuotas](https://docs.myfundedperpetuals.com/market-streaming)
- [Entorno de pruebas](https://docs.myfundedperpetuals.com/sandbox)
- [Comisiones y swap](https://docs.myfundedperpetuals.com/guides/commissions-and-fees)

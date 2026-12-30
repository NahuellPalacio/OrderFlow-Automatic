# Claude Code · AscentLab v0.4 · Ejecución en MyFundedPerps

Trabajá en mi proyecto local de Windows como responsable de ingeniería de ejecución y pruebas. Implementá una versión funcional con simulación local, ejecución en Sandbox, observación de la cuenta del desafío y un ejecutor Live desactivado por defecto. Entregá código, pruebas, panel integrado y guía de operación. El objetivo es que pueda comprobar cada paso desde una propuesta de Codex hasta la confirmación del cierre por la plataforma.

**Al entregar, el único modo activo por defecto debe ser LOCAL.** Esta tarea autoriza a construir el software y probarlo sin conexión con dobles de prueba. No autoriza a operar cuentas, conectar Live, leer secretos del equipo, comprar desafíos, consumir consultas del plan, habilitar tareas al iniciar Windows ni enviar órdenes externas. Prepará una prueba de Sandbox que yo pueda iniciar explícitamente después. Los ensayos que no puedas realizar deben quedar como pendientes.

## 1. Inspección y alcance

- Leé las instrucciones del repositorio y revisá el estado de Git antes de modificar archivos. Preservá mi trabajo local. No toques QHS ni hagas push.
- Revisá `iniciar.py`, `piloto.py`, `motor.py`, `datos.py`, `agente.py`, `instrumentos.py`, `ascent.py`, diarios, interfaz y tests. Corré la suite de referencia. La copia conocida de v0.3 tiene 59 pruebas. Si encontrás una versión posterior, documentá la diferencia y adaptate al código real.
- Si el frontend o escáner ya existen, integralos sin duplicarlos. Si faltan, mantené la selección manual y entregá el monitor mínimo de ejecución. La implementación del escáner completo es independiente.
- Las instrucciones anteriores mantenían la aplicación en simulación. Esta versión agrega adaptadores y controles de ejecución. El panel de observación, el escáner y el modelo deben seguir sin acceso directo a órdenes ni secretos.
- Conservá Codex CLI con sesión de ChatGPT. Sin clave de API de OpenAI, sin proveedor alternativo automático y sin reintentos de inferencia por cuota agotada. El modelo elige mercado, dirección, distancias de protección o abstención dentro del contrato vigente. La cuenta, entorno, cantidad, permisos, límites y activación pertenecen al código determinista y al titular.

## 2. Modos que deben quedar implementados

| Modo | Alcance | Permisos |
|---|---|---|
| LOCAL | Simulador y replay existentes | Cero escrituras externas |
| SANDBOX | Operaciones de prueba en una cuenta de sandbox elegida explícitamente | Clave de prueba con permiso de operar |
| LIVE_READ_ONLY | Estado de mi desafío Ascent, posiciones, órdenes y riesgo | Solo lectura, con escrituras bloqueadas también por el cliente |
| LIVE | Ejecución sobre el desafío oficial simulado que puede generar un premio | Desactivado al instalar, iniciar, reiniciar o cambiar de cuenta o nivel |

Usá un contrato común de ejecución y clientes separados por entorno. El adaptador LOCAL conserva los fills simulados. En los modos externos, el único origen válido de posiciones, ejecuciones y saldo es la plataforma. Nunca mezcles un fill local con uno del servidor. No sustituyas un entorno por otro si falla la conexión.

Para Sandbox y Live usá únicamente la API pública documentada. Validá host exacto, TLS, entorno, prefijo de clave y cuenta permitida. Prohibí redirecciones de solicitudes autenticadas a otros hosts. Distinguí el canal compartido de precios del canal privado de cuenta.

- Sandbox utiliza `fp_test_`, REST en `https://sandbox.myfundedperpetuals.com` y cuenta en `wss://account-stream.myfundedperpetuals.com/v1/sandbox/stream`.
- Live utiliza `fp_live_`, REST en `https://developers.myfundedperpetuals.com` y cuenta en `wss://account-stream.myfundedperpetuals.com/v1/stream`.
- El prefijo por sí solo no demuestra permisos. En Live usá credenciales independientes de lectura y de ejecución, restringidas a una sola cuenta Ascent mediante Selected Accounts. Verificá los atributos disponibles sin probar permisos con una orden. Si la API no permite comprobar un requisito, explicitá la limitación y mantené el bloqueo correspondiente.
- Los secretos solo se ingresan localmente, con entrada oculta o almacenamiento seguro del sistema. No los incluyas en el navegador, prompts, argumentos de consola, variables heredadas por Codex, archivos compartidos, diarios, capturas o trazas de errores. No copies sesiones de autenticación.

## 3. Activación, cuenta y límites

Agregá a la consola un diagnóstico previo sin escritura. Mostrá entorno, cuenta enmascarada, nivel, vencimiento, equity, piso, margen al piso, permisos verificables, conectividad, reglas activas, posiciones, órdenes pendientes y estado de protecciones. Revisá restricciones de negociación, cierres, noticias, exposición, grupos de copia y bloqueos. Si la cuenta o el nivel son ambiguos, hay actividad externa sin conciliar o falta información crítica, bloqueá entradas.

Live debe requerir habilitación local explícita y otra confirmación interactiva por sesión, vinculada a cuenta, entorno y nivel. Ingresar una clave, abrir el panel, cargar una configuración anterior o aprobar Sandbox nunca activa Live. No guardes el estado armado para otro arranque. Exigí evidencia de una prueba Sandbox completa y de una conciliación previa en LIVE_READ_ONLY antes de permitir nuevas entradas Live. No generes evidencia ficticia para superar controles.

Respetá las reglas publicadas de Ascent y contrastalas con el estado efectivo de la cuenta. Cada nivel parte de USD 5.000, el piso estático es USD 4.750 y hay 30 días por nivel. Para los primeros cuatro niveles las metas de equity son USD 5.250, 5.400, 5.500 y 5.750. El objetivo del proyecto es el premio del nivel 4, USD 1.350 después del reparto. La plataforma resuelve los cambios de nivel y el cierre de la cuenta. Nunca reinicies localmente una cuenta externa. Desarmá ante cualquier transición, incluso si se conserva el mismo ID. No automatices verificación de identidad, Climb, Cash Out, cobros ni el paso al nivel 5.

Mantené como límites internos iniciales de v0.3 una posición global, USD 10 de riesgo estimado por entrada, USD 2.500 de nocional máximo, USD 30 de pérdida diaria, pausa tras tres pérdidas consecutivas y reserva de USD 25 sobre el piso. Aplicá siempre la condición más restrictiva. Persistí saldo inicial del día, racha, pausa y corte preventivo. No los reinicies por reiniciar el programa.

El Sandbox estándar parte de USD 100.000 y tiene reglas propias. Mostrá por separado la cuenta de prueba y una referencia Ascent de USD 5.000 calculada a partir de la variación neta desde un punto de partida conciliado. No escales el tamaño por el saldo mayor. Identificá cualquier discrepancia con el plan Ascent. Un ensayo en Sandbox demuestra integración técnica, no rendimiento ni aprobación del desafío.

## 4. Flujo de ejecución

1. Registrá la propuesta con identificador, sesión, ventana, mercado, nivel, plazo y fundamento. Preservá la semántica de solo lectura, ESPERAR, propuesta tardía y veto. Revalidá vigencia al enviar. Si existe ranking, verificá el conjunto de candidatos que vio Codex. Conservá la gestión de la posición abierta aunque salga del ranking.
2. Con una posición, una entrada pendiente o una respuesta incierta, bloqueá nuevas entradas en todos los mercados. Usá exclusión entre procesos por entorno y cuenta. No permitas piramidación, martingala, reversión automática ni apertura por dos instancias.
3. Calculá cantidades con Decimal, precios ejecutables recientes, reglas de tick, tamaño mínimo, incremento, nocional, margen, comisiones, swap y deslizamiento. Redondeá hacia menor exposición y reevaluá el riesgo. Si el mínimo supera el presupuesto, vetá. No uses el cierre de una vela histórica como precio confirmado de ejecución. Separá la fuente de activación del stop de la referencia de equity según el instrumento y el proveedor.
4. Limitá la primera versión a entradas de mercado con tolerancia de deslizamiento explícita y SL/TP nativos adjuntos desde la solicitud inicial. Comprobá el contrato vigente y los campos aceptados. Si no se admite la protección completa, no abras. Una vez ejecutada, comprobá IDs de salida, lado, cantidad protegida, precios, estado y vínculo con la entrada. Revisá de nuevo después de fills parciales o cambios en la posición.
5. Si existe exposición sin protección confirmada, bloqueá nuevas entradas y activá la gestión de emergencia independiente de Codex. Conciliá la cantidad existente y, dentro de una sesión autorizada para operar, reducí o cerrá de forma segura si no se puede restablecer la protección. Nunca aumentes ni inviertas la posición. Si no hay conexión, permisos o certeza, alertá y dejá el incidente abierto para intervención manual. No afirmes que un stop garantiza el precio o el límite de pérdida.
6. No esperes al siguiente ciclo de IA para proteger la cuenta. Procesá eventos de cuenta y controles de riesgo en una tarea independiente de la inferencia, el escáner y el frontend. Si Codex se bloquea o agota su cupo, suspendé nuevas entradas y mantené la vigilancia. Al terminar el intervalo de prueba, cerrar la consola o perder conectividad, informá toda posición u orden pendiente y preservá las protecciones.

## 5. Persistencia, recuperación y órdenes duplicadas

Usá un registro transaccional durable, por ejemplo SQLite, separado por entorno y cuenta. El diario JSONL sirve para observabilidad. La recuperación debe sobrevivir a un cierre entre enviar y recibir la respuesta.

- Guardá la intención y sus identificadores antes de enviar. Aplicá `Idempotency-Key` por operación y `client_order_id` único donde corresponda. Conservá método, ruta, cuenta, cuerpo canónico sin secretos y estado de conciliación. Una repetición válida de la misma operación conserva los mismos identificadores y contenido.
- Una respuesta de aceptación o estado pendiente no equivale a ejecución. Si hay timeout, desconexión o resultado incierto, buscá la orden por identificador, movimientos y posición. No generes una entrada nueva para resolver una duda. No reenvíes una entrada vencida. Tratá explícitamente rechazos, conflictos, límites de solicitud y respuestas parciales.
- Al iniciar, reconstruí el estado antes de admitir decisiones. Conciliá snapshots REST y eventos del stream de cuenta. Persistí cursor y deduplicá fills por ID. Aplicá la recuperación documentada de secuencias, replay e histórico paginado. Ante un hueco, silencio o replay incompleto, suspendé entradas hasta recuperar coherencia. El canal de cuenta por sí solo no actualiza cada variación de equity por precio.
- Una cancelación puede coincidir con un fill. Confirmá el estado final, las protecciones y la exposición residual. No deduzcas que una orden cancelada garantiza una posición cerrada. Detectá cambios manuales sin apropiarte de posiciones desconocidas.
- Al recomponer resultados, usá el PnL neto informado para el alcance correspondiente. Evitá contar dos veces comisiones, swap, parciales o eventos repetidos.

## 6. Emergencia y frontend

Proporcioná dos controles distintos, accesibles al operador local aun si el frontend falla.

- **Pausar entradas** impide nuevas aperturas y cancela las entradas pendientes propias. Mantiene vigilancia y protecciones.
- **Cerrar y bloquear** solicita confirmación explícita del entorno y cuenta, bloquea nuevas entradas, cancela las entradas propias, verifica fills en tránsito y cierra únicamente la exposición gestionada por el ejecutor. Conserva las protecciones mientras exista exposición. Reconciliá hasta confirmar posición cero y ausencia de órdenes propias residuales, o dejá una alerta “Cierre sin confirmar”. No uses una cancelación masiva que retire los stops antes de cerrar.

Conservá el monitor de solo lectura. Si agregás botones, reservá las acciones para una consola de operador local separada y autenticada. Un botón de emergencia en el monitor puede abrir el flujo de confirmación local, nunca enviar órdenes por sí mismo. No expongas controles operativos en la LAN.

Mostrá modo, cuenta enmascarada, estado armado o bloqueado, causa, última sincronización, nivel, margen, orden pendiente, posición conciliada y cobertura SL/TP. Diferenciá propuesta, veto, envío, aceptación, fill parcial, fill total, protección confirmada y cierre confirmado. Vinculá todo por identificadores sin romper diarios anteriores. Al detectar la meta del nivel 4, mostrale al titular que debe revisar la decisión de cobro en la plataforma.

## 7. Pruebas de aceptación

Corré pruebas automatizadas con transporte falso, reloj controlado y registros temporales. Demostrá cada resultado con aserciones sobre el estado y sobre las solicitudes que efectivamente salieron del adaptador.

| Escenario | Resultado exigido |
|---|---|
| Instalación limpia, reinicio o configuración incompleta | Live desarmado, cero escrituras |
| Clave cruzada, cuenta equivocada, solo lectura, copia activa o nivel incierto | Entrada bloqueada antes del envío |
| Doble clic, dos procesos o misma decisión repetida | Una intención y como máximo una apertura |
| Timeout después de aceptar y reinicio antes del acuse | Se recupera la orden existente sin duplicarla |
| Parcial, protección faltante o stop rechazado | Se detecta el riesgo y se ejecuta la política de emergencia |
| Cancelación concurrente con fill o TP/SL | Sin posición inversa ni falsa confirmación de cierre |
| Corte de red, secuencia perdida, stream silencioso o replay incompleto | Nuevas entradas bloqueadas hasta conciliar |
| Codex lento, sin cuota o panel cerrado | Continúa la vigilancia independiente |
| Cambio de nivel con igual ID, pausa y reinicio diario | Sin rearme automático ni pérdida de restricciones |
| Prueba Sandbox con equity inicial de USD 100.000 | Riesgo interno de Ascent preservado y resultados separados |
| Claves ficticias identificables | Sin filtraciones a diario, errores, frontend o proceso de Codex |

Incluí una prueba de integración de Sandbox separada y deshabilitada por defecto. El titular debe poder iniciarla después desde Windows, con vista previa de la única cuenta seleccionada y de la operación propuesta. Validá conexión, apertura protegida de prueba dentro del límite, confirmación de fills y salidas nativas, desconexión controlada, conciliación, cierre y saldo final sin exposición ni órdenes residuales. Si falla cualquier paso, informá exactamente qué quedó pendiente. No ejecutes esa prueba en esta tarea.

## 8. Entrega

Entregá una versión funcional con un interruptor de función para volver a LOCAL, configuración de ejemplo sin secretos, lanzadores de Windows, instrucciones para recuperar el estado y desactivar el sistema, y un informe breve de pruebas.

Separá claramente los estados de implementación, validación offline, aceptación de Sandbox, verificación Live de solo lectura y habilitación de Live. Al entregar, Live debe quedar **DESACTIVADO**. Una prueba técnica satisfactoria no demuestra rentabilidad. Si una particularidad de Ascent no figura en el contrato público, documentá la incertidumbre, bloqueá esa operación y completá todo lo verificable sin inventar endpoints ni campos.

### Fuentes oficiales que debés contrastar antes de implementar

- [Capacidades y restricciones de la API](https://docs.myfundedperpetuals.com/api-capabilities)
- [Autenticación y permisos](https://docs.myfundedperpetuals.com/authentication) y [gestión de claves](https://docs.myfundedperpetuals.com/settings/api-keys)
- [Entornos y cuentas Sandbox](https://docs.myfundedperpetuals.com/sandbox)
- [Ejecución y protecciones](https://docs.myfundedperpetuals.com/trading-with-api) e [idempotencia](https://docs.myfundedperpetuals.com/idempotency)
- [Eventos privados de cuenta](https://docs.myfundedperpetuals.com/account-streaming) y [precios de mercado](https://docs.myfundedperpetuals.com/market-streaming)
- [Reglas de Ascent](https://docs.myfundedperpetuals.com/guides/prize-ladders), [preguntas frecuentes](https://myfundedperpetuals.com/faq) y [condiciones de uso](https://myfundedperpetuals.com/terms)

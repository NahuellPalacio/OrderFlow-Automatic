// Vista de ejecución en la plataforma. Solo lectura: no hay ningún control que envíe algo.
// Todo sale de los eventos EJ_ del diario. Lo que el diario no trae se muestra «Sin dato».

import type { ReactNode } from 'react';
import {
  ayudaModo, ETIQUETA_RESULTADO, etiquetaModo, NOMBRE_ETAPA, nombreCausa, nombreIncidente, nombreMotivoCierre,
  TONO_RESULTADO, type Cobertura, type ModeloEjecucion, type OperacionEjecucion, type Pata,
} from '../ejecucion';
import { cantidad, numero, precio, usd } from '../formato';
import type { Decision, ModeloSesion, Tono } from '../modelo';
import { Dato, Hora, Insignia, Panel, SinDato, Vacio } from './basicos';

const GLIFO: Record<Tono, string> = { neutro: '○', acento: '●', positivo: '✓', negativo: '✕', alerta: '!' };

const ESTADOS: Record<string, { texto: string; tono: Tono; ayuda: string }> = {
  ARMADO: { texto: 'Armado', tono: 'positivo', ayuda: 'La sesión puede enviar entradas dentro de los límites.' },
  BLOQUEADO: { texto: 'Bloqueado', tono: 'alerta', ayuda: 'No se abren entradas nuevas. La vigilancia sigue.' },
  DESARMADO: { texto: 'Desarmado', tono: 'neutro', ayuda: 'La sesión no puede abrir. Armar es una acción de la consola de operador.' },
  OBSERVANDO: { texto: 'Observando', tono: 'acento', ayuda: 'Solo lectura. Este modo no envía órdenes.' },
};

function estadoVisible(estado: string | null): { texto: string; tono: Tono; ayuda: string } {
  return (estado ? ESTADOS[estado] : undefined) ?? { texto: estado ?? 'Sin dato', tono: 'neutro', ayuda: 'Estado sin dato en el diario.' };
}

function Tarjeta({ rotulo, valor, tono = '', children, ayuda }: {
  rotulo: string; valor: ReactNode; tono?: string; children?: ReactNode; ayuda?: string;
}) {
  return (
    <article className="tarjeta" title={ayuda}>
      <h3 className="tarjeta-rotulo">{rotulo}</h3>
      <div className={`tarjeta-valor num ${tono}`}>{valor}</div>
      <div className="tarjeta-pie">{children}</div>
    </article>
  );
}

/** Avisos que el titular tiene que ver antes que cualquier otra cosa. */
export function AvisosEjecucion({ ej }: { ej: ModeloEjecucion }) {
  if (!ej.avisos.length) return null;
  return (
    <ul className="ej-avisos" aria-label="Avisos de la ejecución">
      {ej.avisos.map((a, i) => (
        <li key={`${a.clase}-${a.linea ?? i}`} className={`ej-aviso tono-${a.tono}${a.clase === 'meta_nivel_4' ? ' destacado' : ''}`}>
          <span className="ej-aviso-glifo" aria-hidden="true">{GLIFO[a.tono]}</span>
          <span>
            <strong>{a.titulo}</strong>
            <span className="ej-aviso-texto"> {a.texto}</span>
            {a.utc ? <span className="tenue"> · <Hora utc={a.utc} /></span> : null}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Cifras de la cuenta informadas por la plataforma. Reemplaza al resumen de la simulación. */
export function ResumenEjecucion({ ej }: { ej: ModeloEjecucion }) {
  const e = ej.estado;
  const visible = estadoVisible(e?.estado ?? null);
  const sandbox = ej.modo === 'SANDBOX';
  const margen = numero(e?.margenPiso);
  const reserva = numero(ej.sesion?.limites?.reserva);
  const alerta = margen !== null && reserva !== null && margen <= reserva * 2;
  const n = ej.cerradas.length;
  const tonoPnl = ej.pnlNeto > 0.004 ? 'gana' : ej.pnlNeto < -0.004 ? 'pierde' : '';
  return (
    <section className="resumen" aria-label="Resumen de la cuenta en la plataforma">
      <Tarjeta rotulo="Estado de la ejecución" valor={<span className={`ej-estado tono-${visible.tono}`}>{visible.texto}</span>} ayuda={visible.ayuda}>
        {e ? (
          <>
            {e.causas.length ? <>Causa: {e.causas.map(nombreCausa).join(' · ')}</> : 'Sin bloqueos de entradas'}
            <br />
            Última sincronización {e.ultimaSync ? <Hora utc={e.ultimaSync} /> : <SinDato />}
          </>
        ) : 'El diario todavía no trae un estado de ejecución'}
      </Tarjeta>

      <Tarjeta
        rotulo={sandbox ? 'Referencia Ascent' : 'Equity de la cuenta'}
        valor={e?.equity ? usd(e.equity) : <SinDato />}
        ayuda={sandbox
          ? 'USD 5.000 más la variación neta de la cuenta de prueba desde un punto de partida conciliado. El tamaño se calcula sobre esta referencia.'
          : 'Equity informada por la plataforma para la cuenta del desafío.'}
      >
        {e?.equity ? (
          <>
            {e.equityOrigen === 'plataforma' ? 'Informada por la plataforma' : <><span className="estimacion">Estimación</span> {e.equityOrigen ?? 'origen sin dato'}</>}
            <br />
            {sandbox ? 'No escala con el saldo de la cuenta de prueba' : 'Cuenta del desafío'}
          </>
        ) : 'Sin equity conciliada todavía'}
      </Tarjeta>

      <Tarjeta
        rotulo="Margen al piso"
        valor={e?.margenPiso ? usd(e.margenPiso) : <SinDato />}
        tono={alerta ? 'alerta' : ''}
        ayuda="Equity de referencia menos el piso estático de Ascent. Tocar el piso termina el nivel."
      >
        {alerta ? <><span className="alerta">Alerta: cerca de la reserva interna</span><br /></> : null}
        Nivel {e?.nivel ?? <SinDato />} · meta {e?.meta ? usd(e.meta) : <SinDato />}
        {ej.sesion?.venceDeclarado ? <><br />Vence <Hora utc={ej.sesion.venceDeclarado} dia seg={false} /> (declarado)</> : null}
      </Tarjeta>

      {sandbox ? (
        <Tarjeta
          rotulo="Cuenta de prueba"
          valor={e?.cuentaPrueba?.equity ? usd(e.cuentaPrueba.equity) : <SinDato />}
          ayuda="Cifras propias de la cuenta de Sandbox. Se muestran aparte de la referencia Ascent."
        >
          Saldo {e?.cuentaPrueba?.saldo ? usd(e.cuentaPrueba.saldo) : <SinDato />} · inicial {e?.cuentaPrueba?.saldoInicial ? usd(e.cuentaPrueba.saldoInicial) : <SinDato />}
          <br />
          Integración técnica, no rendimiento
        </Tarjeta>
      ) : (
        <Tarjeta
          rotulo="Nivel declarado"
          valor={ej.sesion?.nivelDeclarado !== null && ej.sesion?.nivelDeclarado !== undefined ? <>Nivel {ej.sesion.nivelDeclarado}</> : <SinDato />}
          ayuda="La API no informa el nivel: se infiere de la meta y debe coincidir con el declarado."
        >
          Inferido de la plataforma: {e?.nivel ?? <SinDato />}
          <br />
          La plataforma resuelve los cambios de nivel
        </Tarjeta>
      )}

      <Tarjeta
        rotulo="PnL neto confirmado"
        valor={usd(ej.pnlNeto, true)}
        tono={tonoPnl}
        ayuda="Suma del PnL neto de los cierres confirmados. Sale de la diferencia de saldo que informa la plataforma: ya incluye comisiones y swap."
      >
        {n} cierre{n === 1 ? '' : 's'} confirmado{n === 1 ? '' : 's'} por la plataforma
        <br />
        No incluye posiciones abiertas
      </Tarjeta>
    </section>
  );
}

function FilaPata({ rotulo, pata }: { rotulo: string; pata: Pata | null }) {
  const hay = pata !== null && pata.orderId !== null;
  return (
    <div className={`ej-pata ${pata?.completa ? 'completa' : 'incompleta'}`}>
      <dt>{rotulo}</dt>
      <dd>
        {hay ? (
          <>
            <span className="num">{precio(pata?.precio)}</span> × <span className="num">{cantidad(pata?.cantidad)}</span>
            <span className="tenue"> · {pata?.estado ?? 'estado sin dato'} · orden {pata?.orderId}</span>
          </>
        ) : <span className="tenue">Sin orden nativa confirmada</span>}
        <span className={`ej-pata-estado ${pata?.completa ? 'gana' : 'pierde'}`}>{pata?.completa ? '✓ Completa' : '✕ Incompleta'}</span>
      </dd>
    </div>
  );
}

function BloqueCobertura({ cobertura }: { cobertura: Cobertura | null }) {
  if (!cobertura) return <p className="tenue chico">El diario no trae la cobertura SL/TP de esta posición.</p>;
  return (
    <>
      <h3 className="subtitulo">
        Cobertura SL/TP{' '}
        <Insignia tono={cobertura.completa ? 'positivo' : 'negativo'}>{cobertura.completa ? 'Cobertura completa' : 'Cobertura incompleta'}</Insignia>
      </h3>
      <dl className="ej-patas">
        <FilaPata rotulo="Stop (SL)" pata={cobertura.sl} />
        <FilaPata rotulo="Objetivo (TP)" pata={cobertura.tp} />
      </dl>
      <p className="tenue chico">Un stop reduce el riesgo. No garantiza el precio de salida.</p>
    </>
  );
}

/** Posición conciliada, orden pendiente y cobertura, según la última foto del estado. */
export function PosicionPlataforma({ ej }: { ej: ModeloEjecucion }) {
  const e = ej.estado;
  const p = e?.posicion ?? null;
  const pendiente = e?.ordenPendiente ?? null;
  const nota = e ? (e.alTerminar ? 'estado al cierre de la sesión' : 'última foto del estado') : undefined;
  return (
    <Panel titulo="Posición en la plataforma" nota={nota} className="posicion ej-posicion" id="ej-posicion">
      {!e ? <p className="posicion-nada">Sin estado conciliado todavía</p> : null}
      {pendiente ? (
        <p className="ej-pendiente">
          <Insignia tono="alerta">Orden pendiente · {pendiente.estado ?? 'estado sin dato'}</Insignia>{' '}
          {pendiente.mercado ?? 'mercado sin dato'} · todavía sin ejecución confirmada
          <span className="tenue chico"> · orden {pendiente.orderId ?? 'sin acuse'} · {pendiente.clientOrderId ?? 'sin identificador'}</span>
        </p>
      ) : e ? <p className="tenue chico">Sin orden pendiente.</p> : null}
      {p ? (
        <>
          <p className={`posicion-titulo accion-${(p.lado ?? 'otra').toLowerCase()}`}>
            {p.lado ?? 'Lado sin dato'} {p.mercado ?? ''}{' '}
            <Insignia tono={p.conciliada ? 'positivo' : 'alerta'}>{p.conciliada ? 'Conciliada con la plataforma' : 'Sin conciliar'}</Insignia>
          </p>
          <dl className="datos">
            <Dato rotulo="Cantidad"><span className="num">{cantidad(p.cantidad)}</span></Dato>
            <Dato rotulo="Entrada" ayuda="Precio medio de los fills que informó la plataforma"><span className="num">{precio(p.entrada)}</span></Dato>
            <Dato rotulo="Estado"><span>{p.estado ?? 'Sin dato'}</span></Dato>
          </dl>
          <BloqueCobertura cobertura={e?.cobertura ?? null} />
        </>
      ) : e ? (
        <>
          <p className="posicion-nada">Sin posición gestionada</p>
          <p className="tenue chico">La última foto del estado no informa una posición abierta por AscentLab en la plataforma.</p>
        </>
      ) : null}
    </Panel>
  );
}

function Identificadores({ o }: { o: OperacionEjecucion }) {
  const filas: [string, string | null][] = [
    ['Propuesta', o.propuestaId], ['Intención', o.intencionId], ['client_order_id', o.clientOrderId], ['Orden', o.orderId],
  ];
  return (
    <dl className="ej-ids" aria-label="Identificadores que vinculan los eventos">
      {filas.map(([rotulo, valor]) => (
        <div key={rotulo}>
          <dt>{rotulo}</dt>
          <dd className="num">{valor ?? <span className="tenue">sin dato</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function TarjetaOperacion({ o, decision, onDecision }: {
  o: OperacionEjecucion; decision: Decision | null; onDecision: (d: Decision) => void;
}) {
  const titulo = `${o.accion ?? 'Operación'} ${o.mercado ?? ''}`.trim();
  return (
    <li>
      <article className="ej-operacion" aria-label={`${titulo} · ${ETIQUETA_RESULTADO[o.resultado]}`}>
        <div className="ej-operacion-cab">
          <strong className={`accion-${(o.accion ?? 'otra').toLowerCase()}`}>{titulo}</strong>
          <Insignia tono={TONO_RESULTADO[o.resultado]}>{ETIQUETA_RESULTADO[o.resultado]}</Insignia>
          {o.cierre?.confirmado ? (
            <span className={`num ${(numero(o.cierre.pnlNeto) ?? 0) < 0 ? 'pierde' : 'gana'}`}>PnL neto {usd(o.cierre.pnlNeto, true)}</span>
          ) : null}
          {decision ? <button type="button" className="boton-enlace" onClick={() => onDecision(decision)}>Ver la decisión de Codex</button> : null}
        </div>
        <Identificadores o={o} />
        <ol className="ej-etapas" aria-label="Etapas registradas, en orden">
          {o.etapas.map((etapa, i) => (
            <li key={etapa.linea} className={`ej-etapa etapa-${etapa.clase} tono-${etapa.tono}`}>
              <span className="ej-etapa-n num" aria-hidden="true">{i + 1}</span>
              <span className="ej-etapa-hora">{etapa.utc ? <Hora utc={etapa.utc} /> : <span className="tenue">sin hora</span>}</span>
              <span className="ej-etapa-texto">
                <span className="ej-etapa-nombre"><span aria-hidden="true">{GLIFO[etapa.tono]}</span> {NOMBRE_ETAPA[etapa.clase]}</span>
                <span className="ej-etapa-detalle">{etapa.detalle}</span>
                <span className="tenue chico"> · línea {etapa.linea}</span>
              </span>
            </li>
          ))}
        </ol>
      </article>
    </li>
  );
}

/** Operaciones de la sesión, cada una con sus etapas diferenciadas. */
function OperacionesDetalladas({ ej, modelo, onDecision }: { ej: ModeloEjecucion; modelo: ModeloSesion; onDecision: (d: Decision) => void }) {
  const ops = [...ej.operaciones].reverse();
  return (
    <Panel
      titulo="Operaciones en la plataforma"
      nota={`${ops.length} ${ops.length === 1 ? 'propuesta registrada' : 'propuestas registradas'} · recientes arriba`}
      className="ej-operaciones"
      id="ej-operaciones"
    >
      <p className="tenue chico">
        Propuesta, veto, envío, aceptación, fill, protección y cierre son etapas distintas. Aceptación no es ejecución y
        un cierre enviado no es un cierre confirmado. Los eventos se unen por sus identificadores.
      </p>
      {ops.length === 0 ? (
        <Vacio titulo="Sin propuestas de ejecución en el diario">
          Todavía no se registró ninguna propuesta para enviar a la plataforma.
        </Vacio>
      ) : (
        <ol className="ej-lista">
          {ops.map((o) => (
            <TarjetaOperacion key={o.id} o={o} decision={o.decision !== null ? modelo.decisiones[o.decision] ?? null : null} onDecision={onDecision} />
          ))}
        </ol>
      )}
    </Panel>
  );
}

function PanelEstado({ ej }: { ej: ModeloEjecucion }) {
  const e = ej.estado;
  const visible = estadoVisible(e?.estado ?? null);
  const limites = ej.sesion?.limites ?? null;
  return (
    <Panel titulo="Estado de la ejecución" nota={e?.alTerminar ? 'al cierre de la sesión' : undefined} className="ej-estado-panel" id="ej-estado">
      <p className="ej-linea">
        <span className="etiqueta-modo" title={ayudaModo(ej.modo)}>{etiquetaModo(ej.modo)}</span>
        <Insignia tono={visible.tono} titulo={visible.ayuda}>{GLIFO[visible.tono]} {visible.texto}</Insignia>
        {e?.flujo ? <Insignia tono={e.flujo === 'AL_DIA' ? 'positivo' : 'alerta'}>Flujo de cuenta {e.flujo === 'AL_DIA' ? 'al día' : 'sin coherencia'}</Insignia> : null}
      </p>
      <dl className="datos">
        <Dato rotulo="Cuenta" ayuda="Identificador enmascarado. El diario no guarda el completo."><span className="num">{ej.cuenta ?? 'Sin dato'}</span></Dato>
        <Dato rotulo="Autorización" ayuda="Armar y desarmar son acciones de la consola de operador local"><span>{e?.autorizacion ?? 'Sin dato'}</span></Dato>
        <Dato rotulo="Última sincronización">{e?.ultimaSync ? <Hora utc={e.ultimaSync} /> : <SinDato />}</Dato>
        <Dato rotulo="Nivel"><span className="num">{e?.nivel ?? 'Sin dato'}</span></Dato>
        <Dato rotulo="Margen al piso"><span className="num">{e?.margenPiso ? usd(e.margenPiso) : 'Sin dato'}</span></Dato>
        <Dato rotulo="Racha de pérdidas"><span className="num">{e?.riesgo?.racha ?? 'Sin dato'}</span></Dato>
      </dl>
      <h3 className="subtitulo">Bloqueos de entradas</h3>
      {ej.bloqueos.length ? (
        <ul className="ej-bloqueos">
          {ej.bloqueos.map((b) => (
            <li key={b.causa}>
              <strong>{nombreCausa(b.causa)}</strong>
              <span className="tenue"> · {b.causa}{b.persistente ? ' · solo lo levanta el operador' : ''}</span>
              {b.detalle ? <span className="ej-bloqueo-detalle">{b.detalle}</span> : null}
            </li>
          ))}
        </ul>
      ) : <p className="tenue chico">{e ? 'Ninguno. Sin bloqueos, la sesión abre solo si además está armada.' : 'Sin dato.'}</p>}
      {e?.incidentes.length ? (
        <>
          <h3 className="subtitulo">Incidentes abiertos</h3>
          <ul className="ej-bloqueos">
            {e.incidentes.map((i) => <li key={i} className="pierde"><strong>{nombreIncidente(i)}</strong><span className="tenue"> · {i}</span></li>)}
          </ul>
        </>
      ) : null}
      {limites ? (
        <p className="tenue chico">
          Límites internos de la sesión: riesgo estimado {usd(limites.riesgo)} por entrada · nocional máximo {usd(limites.nocional)} ·
          pérdida diaria {usd(limites.perdidaDiaria)} · reserva {usd(limites.reserva)} · una posición.
        </p>
      ) : null}
    </Panel>
  );
}

/** Nota fija: los controles operativos viven en la consola local, nunca en este panel. */
export function NotaOperador() {
  return (
    <p className="ej-nota-operador" role="note" aria-label="Controles del operador">
      Para pausar entradas o cerrar y bloquear abrí <code>EJECUCION.cmd</code> en esta PC. Este panel no envía órdenes.
    </p>
  );
}

function PanelOperador({ ej }: { ej: ModeloEjecucion }) {
  const mandos = [...ej.operador].reverse().slice(0, 6);
  return (
    <Panel titulo="Acciones del operador" nota="registradas en el diario" className="ej-operador" id="ej-operador">
      {mandos.length ? (
        <>
          <ul className="ej-mandos">
            {mandos.map((m) => (
              <li key={m.linea}>
                <span className="ej-etapa-hora">{m.utc ? <Hora utc={m.utc} /> : null}</span>
                <span><strong>{m.accion ?? 'Acción sin dato'}</strong> <span className="tenue">· {m.resultado ?? 'sin resultado registrado'}</span></span>
              </li>
            ))}
          </ul>
        </>
      ) : <p className="tenue chico">El diario no registra acciones del operador en esta sesión.</p>}
    </Panel>
  );
}

/** Pestaña Ejecución: estado, posición conciliada, cobertura y etapas de cada operación. */
export function VistaEjecucion({ ej, modelo, onDecision }: { ej: ModeloEjecucion; modelo: ModeloSesion; onDecision: (d: Decision) => void }) {
  return (
    <div className="ejecucion">
      <ResumenEjecucion ej={ej} />
      <NotaOperador />
      {ej.modo === 'SANDBOX' ? (
        <p className="esc-aviso">
          <strong>Sandbox.</strong> La cuenta de prueba y la referencia Ascent de USD 5.000 se muestran por separado.
          Un ensayo en Sandbox demuestra integración técnica. No demuestra rendimiento ni aprobación del desafío.
        </p>
      ) : null}
      <div className="ej-cuerpo">
        <OperacionesDetalladas ej={ej} modelo={modelo} onDecision={onDecision} />
        <div className="ej-lateral">
          <PosicionPlataforma ej={ej} />
          <PanelEstado ej={ej} />
          <PanelOperador ej={ej} />
        </div>
      </div>
    </div>
  );
}

/** Cierres confirmados por la plataforma. Reemplaza a las operaciones simuladas en una sesión externa. */
export function OperacionesPlataforma({ ej }: { ej: ModeloEjecucion }) {
  const n = ej.cerradas.length;
  return (
    <Panel
      titulo="Cierres confirmados por la plataforma"
      nota={`${n} ${n === 1 ? 'cierre confirmado' : 'cierres confirmados'}`}
      className="operaciones"
      id="operaciones"
    >
      {n === 0 ? (
        <Vacio titulo="Ningún cierre confirmado por la plataforma">
          Una propuesta, un envío, una aceptación o un fill de entrada no cuentan como operación cerrada.
        </Vacio>
      ) : (
        <ol className="ops">
          {ej.cerradas.map((o) => {
            const pnl = numero(o.cierre?.pnlNeto);
            return (
              <li key={o.id}>
                <div className="op">
                  <span className="op-fila">
                    <strong>{o.accion ?? 'Lado sin dato'} {o.mercado ?? ''}</strong>
                    <span className={`op-pnl num ${pnl === null ? '' : pnl < 0 ? 'pierde' : 'gana'}`}>
                      {pnl === null ? <SinDato /> : <>{pnl < 0 ? 'Pérdida' : 'Ganancia'} {usd(pnl, true)}</>}
                    </span>
                  </span>
                  <span className="op-fila tenue">
                    <span>
                      {o.entrada ? <><Hora utc={o.entrada.utc} seg={false} /> a <span className="num">{precio(o.entrada.precio)}</span></> : 'Entrada sin dato'}
                      {' → '}
                      <Hora utc={o.cierre?.utc} seg={false} />
                    </span>
                  </span>
                  <span className="op-fila tenue">
                    <span>Motivo: {nombreMotivoCierre(o.cierre?.motivo ?? null)}</span>
                    <span className="num">Saldo {usd(o.cierre?.saldo)}</span>
                  </span>
                </div>
              </li>
            );
          })}
        </ol>
      )}
      <div className="costos">
        <h3 className="subtitulo">Costos</h3>
        <p className="tenue chico">
          El PnL neto de cada cierre sale de la diferencia de saldo que informa la plataforma. Ya incluye comisiones y swap:
          no hay que restarlos otra vez.
        </p>
      </div>
    </Panel>
  );
}

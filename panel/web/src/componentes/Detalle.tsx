import { useEffect, useRef, type ReactNode } from 'react';
import { cantidad, duracion, isoDeSegundos, nombreMotivo, numero, precio, puntosBasicos, usd } from '../formato';
import { ACCIONES_ENTRADA, etiquetaEstado, tituloDecision, type Decision, type ModeloSesion, type Operacion } from '../modelo';
import { explicarEstado } from '../sesion';
import type { Evento, Json } from '../tipos';
import { Dato, HoraDoble, Insignia, SinDato } from './basicos';
import { TONO_ESTADO } from './Decision';

export type Seleccion =
  | { tipo: 'decision'; id: number }
  | { tipo: 'operacion'; id: number }
  | { tipo: 'evento'; linea: number };

interface Props {
  modelo: ModeloSesion;
  seleccion: Seleccion | null;
  onCerrar: () => void;
  onIr: (seleccion: Seleccion) => void;
}

function valorTexto(v: Json): string {
  if (v === null) return 'null';
  if (typeof v === 'object') {
    const s = JSON.stringify(v);
    return s.length > 260 ? `${s.slice(0, 260)}…` : s;
  }
  return String(v);
}

/** El contenido del diario se muestra siempre como texto. Nunca se interpreta como HTML. */
function Crudo({ linea, evento }: { linea: number; evento: Evento | undefined }) {
  if (!evento) return null;
  return (
    <details className="crudo">
      <summary>JSON original · línea {linea}</summary>
      {evento.compactado === true ? (
        <p className="tenue chico">El panel soltó de la memoria las filas de este ranking antiguo. El diario en disco las conserva.</p>
      ) : null}
      <pre>{JSON.stringify(evento, null, 2)}</pre>
    </details>
  );
}

function Vinculado({ linea, evento, children }: { linea: number; evento: Evento | undefined; children?: ReactNode }) {
  const tipo = typeof evento?.tipo === 'string' ? evento.tipo : 'Evento';
  return (
    <li className="vinculado">
      <div className="vinculado-cab">
        <strong>{tipo}</strong>
        <span className="tenue">línea {linea}</span>
      </div>
      {typeof evento?.utc === 'string' ? <p className="chico"><HoraDoble utc={evento.utc} /></p> : null}
      {children}
      <Crudo linea={linea} evento={evento} />
    </li>
  );
}

function DetalleOperacion({ o, m, onIr }: { o: Operacion; m: ModeloSesion; onIr: Props['onIr'] }) {
  const pnl = numero(o.salida?.pnl);
  const swap = o.swaps.reduce((s, x) => s + (numero(x.importe) ?? 0), 0);
  return (
    <>
      <p className={`detalle-titulo accion-${(o.lado ?? 'otra').toLowerCase()}`}>
        {o.lado ?? 'Lado sin dato'} {o.mercado ?? ''} · nivel {o.nivel ?? 'sin dato'}
      </p>
      <div className="decision-insignias">
        <Insignia tono={o.salida ? 'neutro' : 'acento'}>{o.salida ? 'Operación cerrada' : 'Posición abierta'}</Insignia>
        {pnl !== null ? <Insignia tono={pnl < 0 ? 'negativo' : 'positivo'}>{pnl < 0 ? 'Pérdida' : 'Ganancia'} {usd(pnl, true)}</Insignia> : null}
      </div>
      <h3 className="subtitulo">Entrada</h3>
      {o.entrada ? (
        <dl className="datos">
          <Dato rotulo="Hora"><HoraDoble utc={o.entrada.utc} /></Dato>
          <Dato rotulo="Precio">{precio(o.entrada.precio, 8)}</Dato>
          <Dato rotulo="Cantidad">{cantidad(o.entrada.cantidad)}</Dato>
          <Dato rotulo="Stop">{precio(o.entrada.stop, 8)}</Dato>
          <Dato rotulo="Objetivo">{precio(o.entrada.objetivo, 8)}</Dato>
          <Dato rotulo="Riesgo estimado">{usd(o.entrada.riesgo)}</Dato>
        </dl>
      ) : <p className="tenue">El diario no trae la ENTRADA de esta operación.</p>}
      <h3 className="subtitulo">Salida</h3>
      {o.salida ? (
        <dl className="datos">
          <Dato rotulo="Hora"><HoraDoble utc={o.salida.utc} /></Dato>
          <Dato rotulo="Precio">{precio(o.salida.precio, 8)}</Dato>
          <Dato rotulo="Motivo">{nombreMotivo(o.salida.motivo)} <span className="tenue">({o.salida.motivo ?? 'sin dato'})</span></Dato>
          <Dato rotulo="PnL neto"><span className={pnl !== null && pnl < 0 ? 'pierde' : 'gana'}>{usd(o.salida.pnl, true)}</span></Dato>
          <Dato rotulo="Saldo posterior">{usd(o.salida.saldo)}</Dato>
          <Dato rotulo="Swap registrado">{o.swaps.length ? usd(swap) : 'Ninguno'}</Dato>
        </dl>
      ) : <p className="tenue">Sin SALIDA registrada. La posición simulada sigue abierta en el diario.</p>}
      <p className="tenue chico">
        El PnL es la diferencia de saldo entre antes de entrar y después de salir. Ya incluye las dos comisiones,
        la fricción de los precios y los swaps cobrados. No hay que restar ningún costo otra vez.
      </p>
      <h3 className="subtitulo">Decisiones vinculadas</h3>
      <div className="enlaces">
        {o.decisionEntrada !== null ? <button type="button" className="boton-enlace" onClick={() => onIr({ tipo: 'decision', id: o.decisionEntrada as number })}>Propuesta de entrada · línea {m.decisiones[o.decisionEntrada].linea}</button> : <span className="tenue chico">Sin propuesta de entrada vinculada.</span>}
        {o.decisionCierre !== null ? <button type="button" className="boton-enlace" onClick={() => onIr({ tipo: 'decision', id: o.decisionCierre as number })}>Propuesta de cierre · línea {m.decisiones[o.decisionCierre].linea}</button> : null}
      </div>
      <h3 className="subtitulo">Eventos de la operación</h3>
      <ul className="vinculados">
        {o.entrada ? <Vinculado linea={o.entrada.linea} evento={m.porLinea.get(o.entrada.linea)} /> : null}
        {o.swaps.map((s) => <Vinculado key={s.linea} linea={s.linea} evento={m.porLinea.get(s.linea)}><p className="chico">Importe {usd(s.importe)} · ya descontado del saldo</p></Vinculado>)}
        {o.ambiguas.map((l) => <Vinculado key={l} linea={l} evento={m.porLinea.get(l)}><p className="chico">Stop y objetivo cabían en la misma vela. Se tomó el peor resultado.</p></Vinculado>)}
        {o.salida ? <Vinculado linea={o.salida.linea} evento={m.porLinea.get(o.salida.linea)} /> : null}
      </ul>
    </>
  );
}

function DetalleDecision({ d, m, onIr }: { d: Decision; m: ModeloSesion; onIr: Props['onIr'] }) {
  const esEntrada = d.accion !== null && ACCIONES_ENTRADA.has(d.accion);
  const op = d.operacion !== null ? m.operaciones[d.operacion] : null;
  return (
    <>
      <p className={`detalle-titulo accion-${(d.accion ?? 'otra').toLowerCase()}`}>{tituloDecision(d)}</p>
      <div className="decision-insignias">
        {d.soloLectura === true ? <Insignia tono="acento">Solo lectura</Insignia> : null}
        {d.estado !== 'solo_lectura' ? <Insignia tono={TONO_ESTADO[d.estado]}>{etiquetaEstado(d)}</Insignia> : <Insignia>Sin ejecución confirmada</Insignia>}
      </div>
      <p className="decision-estado">{explicarEstado(d)}</p>
      <h3 className="subtitulo">Fundamento registrado</h3>
      <p className="fundamento">{d.fundamento ?? <SinDato />}</p>
      <h3 className="subtitulo">Propuesta</h3>
      <dl className="datos">
        <Dato rotulo="Acción">{d.accion ?? <SinDato />}</Dato>
        <Dato rotulo="Mercado">{d.mercado ?? <span className="tenue">Sin mercado</span>}</Dato>
        <Dato rotulo="Stop">{esEntrada ? puntosBasicos(d.stopPb) : <span className="tenue">No aplica</span>}</Dato>
        <Dato rotulo="Objetivo">{esEntrada ? puntosBasicos(d.objetivoPb) : <span className="tenue">No aplica</span>}</Dato>
        <Dato rotulo="Nivel">{d.nivel ?? <SinDato />}</Dato>
        <Dato rotulo="Equity al decidir">{d.equity !== null ? usd(d.equity) : <SinDato />}</Dato>
      </dl>
      <h3 className="subtitulo">Horas</h3>
      <dl className="datos dos">
        <Dato rotulo="Referencia"><HoraDoble utc={d.utc} /></Dato>
        <Dato rotulo="Recepción">{d.recibida ? <HoraDoble utc={d.recibida} /> : <SinDato />}</Dato>
        <Dato rotulo="Desfase respecto de la referencia">
          {d.desfase !== null ? `${d.desfase >= 0 ? '+' : ''}${duracion(d.desfase)}` : <SinDato />}
          <br /><span className="tenue">No es la duración exacta de la inferencia.</span>
        </Dato>
        <Dato rotulo="Minuto de aplicación">
          {d.tAplicacion !== null ? <HoraDoble utc={isoDeSegundos(d.tAplicacion)} /> : <SinDato />}
          <br /><span className="tenue">{d.prospectiva ? 'Piloto: apertura del minuto siguiente a la referencia.' : 'Replay: apertura del mismo minuto.'}</span>
        </Dato>
      </dl>
      <h3 className="subtitulo">Eventos vinculados</h3>
      <ul className="vinculados">
        <Vinculado linea={d.linea} evento={m.porLinea.get(d.linea)} />
        {d.vinculados.map((l) => <Vinculado key={l} linea={l} evento={m.porLinea.get(l)} />)}
      </ul>
      {d.vinculados.length === 0 ? <p className="tenue chico">Ningún otro evento del diario corresponde a esta decisión. El panel no enlaza por cercanía.</p> : null}
      {op ? (
        <div className="enlaces">
          <button type="button" className="boton-enlace" onClick={() => onIr({ tipo: 'operacion', id: op.id })}>
            Ver la operación {op.lado ?? ''} {op.mercado ?? ''} completa
          </button>
        </div>
      ) : null}
    </>
  );
}

function DetalleEvento({ linea, m }: { linea: number; m: ModeloSesion }) {
  const e = m.porLinea.get(linea);
  const item = m.cronologia.find((c) => c.linea === linea);
  if (!e) return <p className="tenue">La línea {linea} ya no está en el diario cargado.</p>;
  return (
    <>
      <p className="detalle-titulo">{item?.titulo ?? 'Evento'}</p>
      {item?.detalle ? <p className="decision-estado">{item.detalle}</p> : null}
      {typeof e.utc === 'string' ? <p className="chico"><HoraDoble utc={e.utc} /></p> : <p className="tenue chico">Este evento no trae hora propia.</p>}
      <h3 className="subtitulo">Campos registrados</h3>
      <dl className="campos">
        {Object.entries(e).map(([clave, valor]) => (
          <div key={clave}><dt>{clave}</dt><dd>{valorTexto(valor)}</dd></div>
        ))}
      </dl>
      <Crudo linea={linea} evento={e} />
    </>
  );
}

export function Detalle({ modelo: m, seleccion, onCerrar, onIr }: Props) {
  const cerrar = useRef<HTMLButtonElement>(null);
  const clave = seleccion ? `${seleccion.tipo}-${'id' in seleccion ? seleccion.id : seleccion.linea}` : null;
  useEffect(() => {
    if (!clave) return;
    cerrar.current?.focus();
    const tecla = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onCerrar();
    };
    document.addEventListener('keydown', tecla);
    return () => document.removeEventListener('keydown', tecla);
  }, [clave, onCerrar]);

  if (!seleccion) return null;
  let titulo = 'Detalle';
  let cuerpo: ReactNode = null;
  if (seleccion.tipo === 'decision') {
    const d = m.decisiones[seleccion.id];
    titulo = d ? `Decisión · línea ${d.linea}` : 'Decisión';
    cuerpo = d ? <DetalleDecision d={d} m={m} onIr={onIr} /> : <p className="tenue">La decisión ya no está en el diario cargado.</p>;
  } else if (seleccion.tipo === 'operacion') {
    const o = m.operaciones[seleccion.id];
    titulo = o ? `Operación simulada ${o.id + 1}` : 'Operación';
    cuerpo = o ? <DetalleOperacion o={o} m={m} onIr={onIr} /> : <p className="tenue">La operación ya no está en el diario cargado.</p>;
  } else {
    titulo = `Evento · línea ${seleccion.linea}`;
    cuerpo = <DetalleEvento linea={seleccion.linea} m={m} />;
  }
  return (
    <aside className="detalle" role="dialog" aria-label={titulo}>
      <div className="detalle-cab">
        <h2>{titulo}</h2>
        <button type="button" className="boton-secundario" onClick={onCerrar} ref={cerrar}>Cerrar</button>
      </div>
      <div className="detalle-cuerpo">{cuerpo}</div>
    </aside>
  );
}

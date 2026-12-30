import { cantidad, duracion, horaDeSegundos, isoDeSegundos, precio, puntosBasicos, usd } from '../formato';
import {
  ACCIONES_ENTRADA, etiquetaEstado, tituloDecision, type Decision, type EstadoEjecucion, type ModeloSesion, type Tono,
} from '../modelo';
import type { DecisionExterna } from '../ejecucion';
import { explicarEstado } from '../sesion';
import { Dato, Hora, Insignia, Panel, SinDato, Vacio } from './basicos';

export const TONO_ESTADO: Record<EstadoEjecucion, Tono> = {
  solo_lectura: 'acento', descartada: 'alerta', entrada: 'positivo', vetada: 'alerta', cierre: 'positivo',
  espera: 'neutro', pendiente: 'neutro', sin_confirmacion: 'neutro',
};

export function TarjetaDecision({ modelo: m, onVer, externa = null }: {
  modelo: ModeloSesion; onVer: (d: Decision) => void;
  /** Estado de la última decisión en una sesión con ejecución externa, vinculado por identificador. */
  externa?: DecisionExterna | null;
}) {
  const d = m.decisiones[m.decisiones.length - 1];
  if (!d) {
    return (
      <Panel titulo="Última decisión de Codex" className="decision" id="decision">
        <Vacio titulo="Sin decisiones en el diario">
          {m.tipo === 'comprobacion'
            ? 'Esta sesión solo comprobó precios. No consultó al modelo.'
            : 'Todavía no se registró ninguna DECISION en esta sesión.'}
        </Vacio>
      </Panel>
    );
  }
  const esEntrada = d.accion !== null && ACCIONES_ENTRADA.has(d.accion);
  const sinEjecucion = d.estado === 'solo_lectura';
  return (
    <Panel
      titulo="Última decisión de Codex"
      nota={`línea ${d.linea} · ${m.decisiones.length} en total`}
      className="decision"
      id="decision"
      acciones={<button type="button" className="boton-enlace" onClick={() => onVer(d)}>Ver detalle</button>}
    >
      <p className={`decision-titulo accion-${(d.accion ?? 'otra').toLowerCase()}`}>{tituloDecision(d)}</p>
      <div className="decision-insignias">
        {d.soloLectura === true ? <Insignia tono="acento" titulo="solo_lectura=true: la propuesta nunca se aplica">Solo lectura</Insignia> : null}
        {externa && d.estado !== 'solo_lectura' ? <Insignia tono={externa.tono}>{externa.etiqueta}</Insignia> : null}
        {!externa && d.estado !== 'solo_lectura' ? <Insignia tono={TONO_ESTADO[d.estado]}>{etiquetaEstado(d)}</Insignia> : null}
        {sinEjecucion ? <Insignia>Sin ejecución confirmada</Insignia> : null}
        {d.agente ? <Insignia titulo="Identificador de agente registrado en el diario">Agente {d.agente}</Insignia> : null}
      </div>
      <p className="decision-estado">{externa ? externa.explicacion : explicarEstado(d)}</p>
      <h3 className="subtitulo">Fundamento registrado</h3>
      <p className="fundamento">{d.fundamento ?? <SinDato />}</p>
      {d.enviados ? (
        <p className="tenue chico" title="Lista exacta que recibió Codex en esta consulta, según el diario">
          Lista enviada por el escáner{d.consulta !== null ? ` en la consulta ${d.consulta}` : ''}: <strong>{d.enviados.join(', ') || 'vacía'}</strong>
        </p>
      ) : null}
      <dl className="datos">
        <Dato rotulo="Hora de referencia" ayuda="Campo utc de la DECISION: cierre de la ventana que vio el modelo"><Hora utc={d.utc} /></Dato>
        <Dato rotulo="Hora de recepción" ayuda="Campo recibida de la DECISION">{d.recibida ? <Hora utc={d.recibida} /> : <SinDato />}</Dato>
        <Dato rotulo="Desfase" ayuda="Recepción menos referencia. No es la duración exacta de la inferencia.">
          {d.desfase !== null ? <span className="num">{d.desfase >= 0 ? '+' : ''}{duracion(d.desfase)}</span> : <SinDato />}
        </Dato>
        <Dato rotulo="Stop">{esEntrada ? <span className="num">{puntosBasicos(d.stopPb)}</span> : <span className="tenue">No aplica</span>}</Dato>
        <Dato rotulo="Objetivo">{esEntrada ? <span className="num">{puntosBasicos(d.objetivoPb)}</span> : <span className="tenue">No aplica</span>}</Dato>
        <Dato rotulo="Nivel y equity al decidir">
          <span className="num">{d.nivel !== null ? `N${d.nivel}` : 'Sin dato'} · {d.equity !== null ? usd(d.equity) : 'Sin dato'}</span>
        </Dato>
      </dl>
      {!externa && d.motivo && (d.estado === 'vetada' || d.estado === 'descartada') ? (
        <p className="motivo"><strong>{d.estado === 'vetada' ? 'Motivo del veto' : 'Motivo del descarte'}:</strong> {d.motivo}</p>
      ) : null}
    </Panel>
  );
}

export function TarjetaPosicion({ modelo: m, onVer }: { modelo: ModeloSesion; onVer: (operacion: number) => void }) {
  const p = m.posicion;
  const f = m.indicadores.flotante;
  if (!p || !p.entrada) {
    const ultima = [...m.operaciones].reverse().find((o) => o.salida);
    return (
      <Panel titulo="Posición simulada" className="posicion" id="posicion">
        <p className="posicion-nada">
          {m.resumen?.posicionAbierta === true ? 'Abierta según el resumen. El diario no trae su ENTRADA.' : 'Sin posición abierta'}
        </p>
        <p className="tenue chico">
          {m.tipo === 'comprobacion' ? 'La comprobación de datos no simula una cuenta.'
            : ultima?.salida ? <>Último cierre: {ultima.lado ?? ''} {ultima.mercado ?? ''} · {ultima.salida.motivo ?? 'motivo sin dato'} · {usd(ultima.salida.pnl, true)}</>
            : 'El diario no registra ninguna ENTRADA abierta.'}
        </p>
      </Panel>
    );
  }
  const pendiente = m.resumen || m.interrumpido;
  return (
    <Panel
      titulo="Posición simulada"
      nota={`línea ${p.entrada.linea}`}
      className="posicion"
      id="posicion"
      acciones={<button type="button" className="boton-enlace" onClick={() => onVer(p.id)}>Ver detalle</button>}
    >
      <p className={`posicion-titulo accion-${(p.lado ?? 'otra').toLowerCase()}`}>
        {p.lado ?? 'Lado sin dato'} {p.mercado ?? ''} <Insignia tono="acento">Abierta</Insignia>
        {pendiente ? <Insignia tono="alerta">Pendiente al terminar la sesión</Insignia> : null}
      </p>
      <dl className="datos">
        <Dato rotulo="Cantidad"><span className="num">{cantidad(p.entrada.cantidad)}</span></Dato>
        <Dato rotulo="Entrada" ayuda="Precio registrado en ENTRADA. Ya incluye la fricción."><span className="num">{precio(p.entrada.precio)}</span></Dato>
        <Dato rotulo="Riesgo estimado" ayuda="riesgo_estimado de la ENTRADA: pérdida al stop con costos y un swap"><span className="num">{usd(p.entrada.riesgo)}</span></Dato>
        <Dato rotulo="Stop"><span className="num">{precio(p.entrada.stop)}</span></Dato>
        <Dato rotulo="Objetivo"><span className="num">{precio(p.entrada.objetivo)}</span></Dato>
        <Dato rotulo="Abierta desde"><Hora utc={p.entrada.utc} seg={false} /> · N{p.nivel ?? '?'}</Dato>
      </dl>
      <p className="tenue chico">
        {f ? (
          <>
            <span className="estimacion">Estimación</span> flotante <span className={`num ${f.valor >= 0 ? 'gana' : 'pierde'}`}>{usd(f.valor, true)}</span> con
            el cierre de marca {precio(f.cierre)} de las <span title={`UTC original ${isoDeSegundos(f.t)}`}>{horaDeSegundos(f.t, false)}</span>. No descuenta la comisión de salida.
          </>
        ) : 'Sin marcas posteriores a la entrada para estimar el flotante.'}
      </p>
    </Panel>
  );
}

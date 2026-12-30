import { useEffect, useMemo, useRef, useState } from 'react';
import type { EstadoDiario } from '../almacen';
import { nombreModelo, SIN_DATO } from '../formato';
import { ayudaModo, estadoPosicionExterna, etiquetaModo, type ModeloEjecucion } from '../ejecucion';
import type { ModeloSesion } from '../modelo';
import { describirFicha, estadoDatos, estadoPanel, estadoPosicion, estadoSesion } from '../sesion';
import type { FichaSesion, Origen } from '../tipos';
import type { Conexion, ListaSesiones } from '../usos';
import { Hora, Indicador, Insignia } from './basicos';

interface Props {
  modelo: ModeloSesion;
  estado: EstadoDiario | null;
  conexion: Conexion;
  ausente: boolean;
  ultimaRespuesta: number | null;
  ahora: number;
  lista: ListaSesiones;
  origen: Origen;
  sesion: string | null;
  onSesion: (id: string) => void;
  onOrigen: (origen: Origen) => void;
  /** Solo en sesiones con ejecución externa. Cambia la etiqueta fija y el indicador de posición. */
  ejecucion?: ModeloEjecucion | null;
}

function FilaSesion({ ficha, elegida, onElegir }: { ficha: FichaSesion; elegida: boolean; onElegir: () => void }) {
  const d = describirFicha(ficha);
  const mercados = ficha.comienzo?.mercados ?? ficha.resumen?.mercados ?? null;
  return (
    <li>
      <button type="button" className={`sesion-fila${elegida ? ' elegida' : ''}`} onClick={onElegir} aria-current={elegida ? 'true' : undefined}>
        <span className="sesion-linea">
          <strong>{d.inicioUtc ? <Hora utc={d.inicioUtc} dia seg={false} /> : ficha.id}</strong>
          <Insignia tono={d.tono}>{d.estado}</Insignia>
        </span>
        <span className="sesion-linea tenue">{d.tipo}</span>
        <span className="sesion-linea tenue">
          {ficha.comienzo ? `Modelo ${nombreModelo(ficha.comienzo.modelo)} · ` : ''}
          {mercados?.length ? mercados.join(', ') : 'Mercados sin dato'}
          {ficha.agentes.length ? ` · Agente ${ficha.agentes.join(', ')}` : ''}
        </span>
        <span className="sesion-id">{ficha.id}</span>
      </button>
    </li>
  );
}

function SelectorSesion({ lista, origen, sesion, onSesion, onOrigen }: Pick<Props, 'lista' | 'origen' | 'sesion' | 'onSesion' | 'onOrigen'>) {
  const [abierto, setAbierto] = useState(false);
  const [agente, setAgente] = useState('');
  const caja = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!abierto) return;
    const cerrar = (e: MouseEvent | KeyboardEvent): void => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !caja.current?.contains(e.target as Node)) setAbierto(false);
    };
    document.addEventListener('mousedown', cerrar);
    document.addEventListener('keydown', cerrar);
    return () => {
      document.removeEventListener('mousedown', cerrar);
      document.removeEventListener('keydown', cerrar);
    };
  }, [abierto]);

  const agentes = useMemo(() => [...new Set(lista.fichas.flatMap((f) => f.agentes))].sort(), [lista.fichas]);
  const visibles = agente ? lista.fichas.filter((f) => f.agentes.includes(agente)) : lista.fichas;
  const activas = visibles.filter((f) => describirFicha(f).activa);
  const historicas = visibles.filter((f) => !describirFicha(f).activa);
  const actual = lista.fichas.find((f) => f.id === sesion) ?? null;
  const descripcion = actual ? describirFicha(actual) : null;
  const elegir = (id: string): void => {
    onSesion(id);
    setAbierto(false);
  };

  return (
    <div className="selector" ref={caja}>
      <button type="button" className="selector-boton" aria-haspopup="dialog" aria-expanded={abierto} onClick={() => setAbierto(!abierto)}>
        <span className="selector-rotulo">Sesión</span>
        <span className="selector-valor">
          {actual && descripcion
            ? <>{descripcion.inicioUtc ? <Hora utc={descripcion.inicioUtc} dia seg={false} /> : actual.id} · {descripcion.tipo}</>
            : lista.cargada ? 'Sin sesiones' : 'Buscando sesiones'}
        </span>
        <span className="selector-cuenta" title="Sesiones en curso en este momento">{activas.length} en curso</span>
        <span aria-hidden="true" className="selector-flecha">▾</span>
      </button>
      {abierto ? (
        <div className="selector-lista" role="dialog" aria-label="Sesiones disponibles">
          {origen === 'demo' ? (
            <p className="aviso-demo">Demostración. Estos diarios son ficticios y vienen con el panel. No son resultados de tus agentes.</p>
          ) : null}
          {agentes.length ? (
            <label className="campo">
              <span>Agente</span>
              <select value={agente} onChange={(e) => setAgente(e.target.value)}>
                <option value="">Todos los agentes</option>
                {agentes.map((a) => <option key={a} value={a}>{a}</option>)}
              </select>
            </label>
          ) : null}
          <h3 className="selector-grupo">En curso ahora · {activas.length}</h3>
          {activas.length ? (
            <ul>{activas.map((f) => <FilaSesion key={f.id} ficha={f} elegida={f.id === sesion} onElegir={() => elegir(f.id)} />)}</ul>
          ) : <p className="tenue selector-nada">Ninguna sesión está escribiendo su diario.</p>}
          <h3 className="selector-grupo">Históricas · {historicas.length}</h3>
          {historicas.length ? (
            <ul>{historicas.map((f) => <FilaSesion key={f.id} ficha={f} elegida={f.id === sesion} onElegir={() => elegir(f.id)} />)}</ul>
          ) : <p className="tenue selector-nada">No hay sesiones anteriores en la carpeta.</p>}
          <p className="tenue selector-pie">
            Cada sesión es una cartera simulada independiente. El panel no suma resultados entre sesiones.
            {agentes.length ? '' : ' Estos diarios no identifican agentes: no hay filtro por agente.'}
          </p>
          <button type="button" className="boton-secundario" onClick={() => { onOrigen(origen === 'demo' ? 'real' : 'demo'); setAbierto(false); }}>
            {origen === 'demo' ? 'Salir de la demostración y ver mis sesiones' : 'Ver una demostración con datos ficticios'}
          </button>
        </div>
      ) : null}
    </div>
  );
}

export function Cabecera(p: Props) {
  const { modelo: m } = p;
  const c = m.consultas;
  const sustantivo = c?.fuente === 'decisiones' ? 'decisiones observadas' : c?.fuente === 'INTERRUMPIDO' ? 'consultas iniciadas' : 'consultas';
  const origenConsultas = c?.fuente === 'RESUMEN' ? 'Cantidad informada por el RESUMEN del diario.'
    : c?.fuente === 'INTERRUMPIDO' ? 'Cantidad informada por el evento INTERRUMPIDO.'
    : 'Decisiones presentes en el diario. La cantidad de consultas no está registrada todavía.';
  const hayVentana = m.ultimaHora !== null;
  const ej = p.ejecucion ?? null;
  const deSesion = estadoSesion(m, p.estado);
  // En una sesión externa la posición la informa la plataforma: nada se describe como simulado.
  const sesionVisible = ej && deSesion.detalle.includes('simulada')
    ? { ...deSesion, detalle: 'Sesión finalizada con una posición abierta en la plataforma' } : deSesion;

  return (
    <header className="cabecera">
      <div className="cab-fila">
        <div className="marca">
          <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true">
            <rect width="32" height="32" rx="7" fill="#1e232b" />
            <path d="M6 23l6-8 5 4 9-11" fill="none" stroke="#22d3ee" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <h1>AscentLab</h1>
          {ej
            ? <span className={`etiqueta-modo modo-${(ej.modo ?? 'otro').toLowerCase()}`} title={ayudaModo(ej.modo)}>{etiquetaModo(ej.modo)}</span>
            : <span className="etiqueta-simulacion" title="El panel solo muestra una cartera ficticia. No hay órdenes reales.">SIMULACIÓN</span>}
          {p.origen === 'demo' ? <span className="etiqueta-demo" title="Diarios ficticios incluidos con el panel">DEMOSTRACIÓN · DATOS FICTICIOS</span> : null}
        </div>
        <SelectorSesion lista={p.lista} origen={p.origen} sesion={p.sesion} onSesion={p.onSesion} onOrigen={p.onOrigen} />
        <div className="indicadores" role="group" aria-label="Estado del panel, de los datos, de la sesión y de la posición">
          <Indicador rotulo="Panel" estado={estadoPanel(p.conexion, p.ultimaRespuesta, p.ahora)} />
          <Indicador rotulo="Datos" estado={estadoDatos(p.estado, p.ausente)} />
          <Indicador rotulo="Sesión" estado={sesionVisible} />
          <Indicador rotulo="Posición" estado={ej ? estadoPosicionExterna(ej) : estadoPosicion(m)} />
        </div>
      </div>
      <dl className="cab-datos">
        <div className="cab-dato" title={m.comienzo?.modelo === 'auto' ? 'El diario registra «auto»: el predeterminado de Codex CLI. No indica el modelo efectivo.' : 'Identificador registrado en el diario'}>
          <dt>{m.tipo === 'replay' ? 'Modo del replay' : 'Modelo registrado'}</dt>
          <dd>{m.comienzo ? nombreModelo(m.comienzo.modelo) : m.config?.modo ?? m.resumen?.modo ?? SIN_DATO}</dd>
        </div>
        <div className="cab-dato">
          <dt>Mercados</dt>
          <dd title={m.comienzo?.modo === 'escaner' ? m.comienzo.mercados.join(', ') : undefined}>
            {m.comienzo?.modo === 'escaner' ? `${m.comienzo.mercados.length} aptos del catálogo · escáner automático`
              : m.mercados.length ? m.mercados.join(' · ') : SIN_DATO}
          </dd>
        </div>
        <div className="cab-dato" title={c ? origenConsultas : undefined}>
          <dt>{c?.fuente === 'decisiones' ? 'Decisiones' : 'Consultas'}</dt>
          <dd className="num">
            {c ? <>{c.valor}{c.maximas !== null ? `/${c.maximas}` : ''} <span className="tenue">{sustantivo}{c.maximas === null ? ' · máximo sin dato' : ''}</span></> : SIN_DATO}
          </dd>
        </div>
        <div className="cab-dato" title="Hora más reciente registrada dentro del diario y último tipo de evento escrito">
          <dt>Último evento</dt>
          <dd>
            {hayVentana ? <Hora utc={m.ultimaHora?.utc} /> : SIN_DATO}
            {m.ultimaLinea ? <span className="tenue"> · {m.ultimaLinea.tipo} · línea {m.ultimaLinea.linea}</span> : null}
          </dd>
        </div>
        <div className="cab-dato" title="Momento en que el sistema operativo registró la última escritura del archivo">
          <dt>Archivo escrito</dt>
          <dd>{p.estado?.meta ? <Hora utc={p.estado.meta.modificadoUtc} /> : SIN_DATO}</dd>
        </div>
        <div className="cab-dato cab-reloj" title="Todas las horas se muestran en America/Argentina/Buenos_Aires. La hora UTC original aparece al pasar el cursor y en cada detalle.">
          <dt>Reloj</dt>
          <dd>Buenos Aires <span className="tenue">UTC−3</span></dd>
        </div>
      </dl>
    </header>
  );
}

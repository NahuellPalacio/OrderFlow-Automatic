import { useMemo, useState, type ReactNode } from 'react';
import {
  vistaFilas, type Consulta, type Fila, type Filtro, type Grupo, type ModeloEscaner, type Orden,
} from '../escaner';
import { duracion, horaDeSegundos, isoDeSegundos, numero, precio, usd } from '../formato';
import { lineasDe, marcasDe } from '../marcas';
import { ACCIONES_ENTRADA, etiquetaEstado, tituloDecision, type Decision, type ModeloSesion } from '../modelo';
import { explicarEstado } from '../sesion';
import { Hora, Insignia, Panel, SinDato, Vacio } from './basicos';
import { TONO_ESTADO } from './Decision';
import { GraficoVelas } from './GraficoVelas';

const CLASES: Record<string, string> = {
  cripto: 'Cripto', indice: 'Índice', forex: 'Forex', accion: 'Acción', materia_prima: 'Materia prima',
};
const GRUPOS: Record<Grupo, string> = {
  apto: 'Apto', excluido: 'Excluido', liviana: 'Observación liviana', catalogo: 'Fuera por catálogo',
};
const COLUMNAS: { clave: Orden; rotulo: string; ayuda: string }[] = [
  { clave: 'puesto', rotulo: 'Puesto', ayuda: 'Puesto que calculó el escáner en el último corte' },
  { clave: 'simbolo', rotulo: 'Símbolo', ayuda: 'Símbolo visible del catálogo' },
  { clave: 'movPb', rotulo: 'Mov. pb', ayuda: 'Mediana del rango verdadero de 15 velas, en puntos básicos' },
  { clave: 'profUsd', rotulo: 'Prof. USD', ayuda: 'Profundidad del lado más débil del libro dentro de la banda' },
  { clave: 'spreadPb', rotulo: 'Spread pb', ayuda: 'Diferencia entre la mejor compra y la mejor venta' },
  { clave: 'costoPb', rotulo: 'Costo pb', ayuda: 'Costo total estimado de ida y vuelta' },
  { clave: 'puntaje', rotulo: 'Puntaje', ayuda: 'Puntaje 0 a 100. Ordena mercados: no es una probabilidad de éxito' },
];

const n = (x: number | null, decimales = 2): string => (x === null ? '—'
  : x.toLocaleString('es-AR', { minimumFractionDigits: decimales, maximumFractionDigits: decimales }));

function Marcas({ f }: { f: Fila }) {
  return (
    <span className="esc-marcas">
      {f.posicion ? <Insignia tono="alerta" titulo="Hay una posición simulada abierta en este mercado">Posición simulada</Insignia> : null}
      {f.elegido ? <Insignia tono="positivo" titulo="Mercado de la propuesta de Codex en la última consulta">Elegido por Codex</Insignia> : null}
      {f.enviado ? <Insignia tono="acento" titulo="Formó parte de la lista exacta de la última consulta">Enviado</Insignia> : null}
      {f.top5 ? <Insignia titulo="Entre los cinco primeros del último corte">Top 5</Insignia> : null}
    </span>
  );
}

function textoDecision(d: Decision | null, c: Consulta): string {
  if (c.invalida) return `Respuesta inválida: ${c.invalida}`;
  if (!d) return 'Sin respuesta registrada';
  return `${tituloDecision(d)} · ${etiquetaEstado(d)}`;
}

function Desglose({ f, e, m, onDecision }: { f: Fila; e: ModeloEscaner; m: ModeloSesion; onDecision: (d: Decision) => void }) {
  const i = e.instrumentos.get(f.simbolo) ?? null;
  const peso = (clave: string): number => numero(e.ajustes[clave]) ?? 0;
  const horizonte = numero(e.ajustes.horizonte_swap_h) ?? 1;
  const comision = i?.comisionPb != null ? 2 * i.comisionPb : null;
  const swap = i?.swapDiarioPb != null ? (i.swapDiarioPb / 24) * horizonte : null;
  const motor = comision !== null && swap !== null && i?.friccionPb != null ? comision + 2 * i.friccionPb + swap : null;
  const c = e.ultimaConsulta;
  const d = c?.decision ?? null;
  const propias = m.decisiones.filter((x) => x.mercado === f.simbolo);
  return (
    <div className="esc-desglose">
      <p className="esc-titulo">
        {f.simbolo} <span className="tenue">{f.clase ? CLASES[f.clase] ?? f.clase : 'Clase sin verificar'}</span>
      </p>
      <p className="tenue chico">
        {i ? <>Datos: {i.proveedor ?? 'proveedor sin dato'} · {i.codigo ?? 'código sin dato'} · {i.id ?? ''}</> : 'Instrumento sin ficha en el diario.'}
      </p>
      <Marcas f={f} />
      {f.grupo === 'apto' ? (
        <>
          <h3 className="subtitulo">Puntaje {n(f.puntaje)} · puesto {f.puesto}</h3>
          <table className="tabla esc-componentes">
            <caption className="oculto">Componentes del puntaje</caption>
            <thead><tr><th>Componente</th><th>Valor</th><th>Percentil</th><th>Peso</th><th>Aporte</th></tr></thead>
            <tbody>
              <tr><td>Movimiento</td><td>{n(f.movPb, 3)} pb</td><td>{n(f.pMov, 1)}</td><td>{peso('peso_movimiento')} %</td><td>{f.pMov === null ? '—' : n((f.pMov * peso('peso_movimiento')) / 100)}</td></tr>
              <tr><td>Liquidez</td><td>{f.profUsd === null ? '—' : usd(f.profUsd).replace(',00', '')}</td><td>{n(f.pLiq, 1)}</td><td>{peso('peso_liquidez')} %</td><td>{f.pLiq === null ? '—' : n((f.pLiq * peso('peso_liquidez')) / 100)}</td></tr>
              <tr title="El percentil del costo se invierte: menor costo, más puntos"><td>Costo, invertido</td><td>{n(f.costoPb, 3)} pb</td><td>{f.pCosto === null ? '—' : n(100 - f.pCosto, 1)}</td><td>{peso('peso_costo')} %</td><td>{f.pCosto === null ? '—' : n(((100 - f.pCosto) * peso('peso_costo')) / 100)}</td></tr>
            </tbody>
          </table>
          <p className="tenue chico">El puntaje ordena mercados por condiciones de ejecución y movimiento reciente. No es una probabilidad de éxito ni indica dirección.</p>
          <h3 className="subtitulo">Costo estimado de ida y vuelta</h3>
          <p className="num chico">
            Comisión {n(comision, 3)} pb + cruce del libro {n(f.crucePb, 3)} pb + swap de {horizonte} h {n(swap, 4)} pb = <strong>{n(f.costoPb, 3)} pb</strong>
          </p>
          <p className="tenue chico">
            <span className="estimacion">Estimación</span> para USD {String(e.ajustes.nocional_usd ?? 'sin dato')}. El cruce ya contiene spread y deslizamiento.
            El motor contabiliza otra cosa: comisión + fricción fija de {i?.friccionPb ?? 'sin dato'} pb por lado + swap = {n(motor, 3)} pb.
          </p>
        </>
      ) : (
        <p className="motivo"><strong>{GRUPOS[f.grupo]}:</strong> {f.motivo ?? 'Motivo sin dato'}</p>
      )}
      <h3 className="subtitulo">Libro y datos</h3>
      <p className="tenue chico">
        Marca {f.marca ? precio(f.marca, 8) : 'sin dato'} · banda de ±{String(e.ajustes.banda_pb ?? 'sin dato')} pb alrededor del punto medio ·
        edad del libro {f.edadLibroS === null ? 'sin dato' : duracion(f.edadLibroS)} (máximo {String(e.ajustes.edad_libro_s ?? 'sin dato')} s) ·
        conversión a USD: precio por cantidad.
      </p>
      <h3 className="subtitulo">Codex</h3>
      {!c ? <p className="tenue chico">Todavía no hubo consultas en esta sesión.</p> : f.elegido && d ? (
        <>
          <p className="chico"><Insignia tono={TONO_ESTADO[d.estado]}>{d.soloLectura ? 'Solo lectura' : etiquetaEstado(d)}</Insignia> {tituloDecision(d)}</p>
          <p className="fundamento">{d.fundamento ?? <SinDato />}</p>
          <p className="tenue chico">{explicarEstado(d)}</p>
        </>
      ) : f.enviado ? (
        <p className="chico">
          Codex recibió este mercado en la consulta {c.consulta} y {!d ? 'todavía no hay respuesta registrada.'
            : d.accion === 'ESPERAR' ? 'eligió ESPERAR. No propuso ninguna entrada.'
            : d.accion && ACCIONES_ENTRADA.has(d.accion) ? `propuso ${d.accion} en ${d.mercado}.` : `respondió ${d.accion ?? 'sin acción'}.`}
        </p>
      ) : <p className="tenue chico">No formó parte de la lista de la última consulta.</p>}
      {propias.length ? (
        <div className="enlaces">
          {propias.map((x) => (
            <button key={x.id} type="button" className="boton-enlace" onClick={() => onDecision(x)}>
              {horaDeSegundos(x.t, false)} · {tituloDecision(x)} · {etiquetaEstado(x)}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function Escaner({ modelo: m, escaner: e, onDecision, escenario }: {
  modelo: ModeloSesion; escaner: ModeloEscaner; onDecision: (d: Decision) => void;
  /** La escena 3D, que puede pedir que se abra el detalle de un mercado. */
  escenario?: (elegir: (simbolo: string) => void) => ReactNode;
}) {
  const [filtro, setFiltro] = useState<Filtro>({ buscar: '', estado: 'todos', clase: '', marca: 'todas' });
  const [orden, setOrden] = useState<{ clave: Orden; descendente: boolean }>({ clave: 'puesto', descendente: false });
  const [elegida, setElegida] = useState<string | null>(null);
  const [tabla, setTabla] = useState(false);
  const filas = useMemo(() => vistaFilas(e.filas, filtro, orden.clave, orden.descendente), [e.filas, filtro, orden]);
  const clases = useMemo(() => [...new Set(e.filas.map((f) => f.clase).filter((c): c is string => !!c))].sort(), [e.filas]);
  const seleccion = e.filas.find((f) => f.simbolo === elegida) ?? e.filas.find((f) => f.posicion) ?? e.filas[0] ?? null;
  const velas = seleccion ? m.velas[seleccion.simbolo] ?? [] : [];
  const marcas = useMemo(() => marcasDe(m, seleccion?.simbolo ?? null, null), [m, seleccion?.simbolo]);
  const lineas = useMemo(() => lineasDe(m.posicion, seleccion?.simbolo ?? null), [m.posicion, seleccion?.simbolo]);

  if (!e.registrado) {
    return (
      <Vacio titulo="Ranking no registrado">
        Esta sesión se hizo en modo manual o con una versión anterior al escáner. Su diario no trae ranking y el panel no lo reconstruye.
        Para ver el escáner, iniciá una sesión con la opción 6 de INICIAR.cmd o abrí la demostración.
      </Vacio>
    );
  }
  const r = e.ranking;
  const c = e.ultimaConsulta;
  const dif = e.diferencia;
  const ordenar = (clave: Orden): void => setOrden((o) => ({ clave, descendente: o.clave === clave ? !o.descendente : clave !== 'puesto' && clave !== 'simbolo' && clave !== 'costoPb' && clave !== 'spreadPb' }));
  const personalizado = orden.clave !== 'puesto' || orden.descendente || filtro.buscar || filtro.estado !== 'todos' || filtro.clase || filtro.marca !== 'todas';

  return (
    <div className="escaner">
      <section className="resumen" aria-label="Cobertura del escáner">
        <article className="tarjeta" title="Publicados por el catálogo, con libro y ventana completa, y en observación liviana">
          <h3 className="tarjeta-rotulo">Cobertura</h3>
          <div className="tarjeta-valor num">{e.conteo.publicados}<span className="tarjeta-sub"> publicados</span></div>
          <div className="tarjeta-pie">
            {e.cobertura?.etapa2 ?? e.conteo.aptos + e.conteo.excluidos} con libro y ventana · {e.conteo.liviana} en observación liviana
            <br />Catálogo {e.origenCatalogo === 'prueba_local' ? 'local de prueba' : e.origenCatalogo === 'sandbox' ? 'oficial de sandbox' : e.origenCatalogo ?? 'sin dato'} · fórmula {e.formula ?? 'sin dato'}
          </div>
        </article>
        <article className="tarjeta">
          <h3 className="tarjeta-rotulo">Aptos y excluidos</h3>
          <div className="tarjeta-valor num">{e.conteo.aptos}<span className="tarjeta-sub"> aptos</span></div>
          <div className="tarjeta-pie">
            {e.conteo.excluidos} excluidos por datos · {e.conteo.catalogo} fuera por catálogo
            {e.cobertura && Object.keys(e.cobertura.sinCobertura).length ? <><br /><span className="alerta">Sin cobertura: {Object.keys(e.cobertura.sinCobertura).join(', ')}</span></> : null}
            {e.cobertura?.reconexiones ? <><br />{e.cobertura.reconexiones} reconexión{e.cobertura.reconexiones === 1 ? '' : 'es'} del canal de datos</> : null}
          </div>
        </article>
        <article className="tarjeta" title="Corte del último ranking escrito en el diario">
          <h3 className="tarjeta-rotulo">Última actualización</h3>
          <div className="tarjeta-valor num">{r?.corte ? <Hora utc={r.corte} seg={false} /> : <SinDato />}</div>
          <div className="tarjeta-pie">
            Corte {e.cortes} · línea {r?.linea ?? 'sin dato'}
            <br />Datos {r?.datosS === null || r === null ? 'sin dato' : `${n(r.datosS, 1)} s después del cierre`} · ranking en {r?.rankingMs === null || r === null ? 'sin dato' : `${n(r.rankingMs, 1)} ms`}
          </div>
        </article>
        <article className="tarjeta" title="El escáner consulta a Codex una vez cada 15 minutos como máximo">
          <h3 className="tarjeta-rotulo">Próxima consulta</h3>
          <div className="tarjeta-valor num">
            {e.proxima.t !== null ? <span title={`UTC original ${isoDeSegundos(e.proxima.t)}`}>{horaDeSegundos(e.proxima.t, false)}</span> : <span className="tarjeta-texto">{e.proxima.texto}</span>}
          </div>
          <div className="tarjeta-pie">
            {e.proxima.t !== null ? <><span className="estimacion">Estimación</span> ciclo de 15 minutos · quedan {e.proxima.restantes}</> : null}
            {e.proxima.t !== null ? <br /> : null}
            {e.consultas.length} consulta{e.consultas.length === 1 ? '' : 's'} · {e.abstenciones.length} abstenci{e.abstenciones.length === 1 ? 'ón' : 'ones'} del escáner
          </div>
        </article>
        <article className="tarjeta">
          <h3 className="tarjeta-rotulo">Posición simulada</h3>
          <div className="tarjeta-valor"><span className="tarjeta-texto">{m.posicion ? `${m.posicion.lado ?? ''} ${m.posicion.mercado ?? ''}` : 'Sin posición abierta'}</span></div>
          <div className="tarjeta-pie">
            {m.posicion ? <>Puesto actual {e.filas.find((f) => f.posicion)?.puesto ?? 'fuera del ranking'} · se vigila cada minuto aunque baje</>
              : 'Sin posición, Codex puede elegir entre los cinco primeros o esperar'}
          </div>
        </article>
      </section>

      {escenario?.(setElegida)}

      {dif ? (
        <p className={`esc-aviso${dif.ordenDistinto ? ' cambio' : ''}`} role="status">
          {dif.soloPosicion ? (
            <>Con posición abierta, la consulta {c?.consulta} llevó solo <strong>{c?.enviados.map((x) => x.simbolo).join(', ')}</strong>. El ranking sigue como referencia: Top 5 actual {r?.top.join(', ') || 'sin candidatos'}.</>
          ) : dif.ordenDistinto ? (
            <>
              El Top 5 actual difiere de lo que vio Codex en la consulta {c?.consulta} ({c?.corte ? <Hora utc={c.corte} seg={false} /> : 'sin hora'}).
              Codex vio: <strong>{c?.enviados.map((x) => x.simbolo).join(', ')}</strong>. Ahora: <strong>{r?.top.join(', ') || 'sin candidatos'}</strong>.
              {dif.entraron.length ? ` Entraron ${dif.entraron.join(', ')}.` : ''}{dif.salieron.length ? ` Salieron ${dif.salieron.join(', ')}.` : ''}
              {!dif.entraron.length && !dif.salieron.length ? ' Mismos mercados en otro orden.' : ''}
            </>
          ) : <>El Top 5 actual coincide con la lista enviada en la consulta {c?.consulta}.</>}
        </p>
      ) : null}

      <div className="esc-cuerpo">
        <Panel
          titulo="Ranking de mercados"
          nota={`${filas.length} de ${e.filas.length} · ${personalizado ? 'vista personalizada' : 'orden del escáner'}`}
          className="esc-tabla"
          id="ranking"
          acciones={(
            <>
              <input type="search" className="buscar" placeholder="Buscar símbolo" aria-label="Buscar símbolo" value={filtro.buscar} onChange={(ev) => setFiltro({ ...filtro, buscar: ev.target.value })} />
              <select aria-label="Filtrar por estado" value={filtro.estado} onChange={(ev) => setFiltro({ ...filtro, estado: ev.target.value as Filtro['estado'] })}>
                <option value="todos">Todos los estados</option><option value="aptos">Aptos</option><option value="excluidos">Excluidos</option>
              </select>
              <select aria-label="Filtrar por marca" value={filtro.marca} onChange={(ev) => setFiltro({ ...filtro, marca: ev.target.value as Filtro['marca'] })}>
                <option value="todas">Todas las marcas</option><option value="top5">Top 5 actual</option><option value="enviados">Enviados a Codex</option>
              </select>
              {clases.length > 1 ? (
                <select aria-label="Filtrar por clase" value={filtro.clase} onChange={(ev) => setFiltro({ ...filtro, clase: ev.target.value })}>
                  <option value="">Todas las clases</option>
                  {clases.map((x) => <option key={x} value={x}>{CLASES[x] ?? x}</option>)}
                </select>
              ) : null}
              {personalizado ? <button type="button" className="filtro" onClick={() => { setOrden({ clave: 'puesto', descendente: false }); setFiltro({ buscar: '', estado: 'todos', clase: '', marca: 'todas' }); }}>Orden del escáner</button> : null}
            </>
          )}
        >
          <p className="tenue chico">Buscar, ordenar y filtrar cambia solo esta vista. El puesto y la lista que recibe Codex los fija el escáner.</p>
          <div className="tabla-caja esc-caja">
            <table className="tabla esc-ranking">
              <caption className="oculto">Mercados evaluados por el escáner en el último corte</caption>
              <thead>
                <tr>
                  {COLUMNAS.slice(0, 2).map((col) => (
                    <th key={col.clave} aria-sort={orden.clave === col.clave ? (orden.descendente ? 'descending' : 'ascending') : 'none'}>
                      <button type="button" className="orden" title={col.ayuda} onClick={() => ordenar(col.clave)}>{col.rotulo}{orden.clave === col.clave ? (orden.descendente ? ' ▼' : ' ▲') : ''}</button>
                    </th>
                  ))}
                  <th>Clase</th>
                  <th title="Último cierre de marca">Marca</th>
                  {COLUMNAS.slice(2).map((col) => (
                    <th key={col.clave} aria-sort={orden.clave === col.clave ? (orden.descendente ? 'descending' : 'ascending') : 'none'}>
                      <button type="button" className="orden" title={col.ayuda} onClick={() => ordenar(col.clave)}>{col.rotulo}{orden.clave === col.clave ? (orden.descendente ? ' ▼' : ' ▲') : ''}</button>
                    </th>
                  ))}
                  <th>Estado</th>
                </tr>
              </thead>
              <tbody>
                {filas.map((f) => (
                  <tr
                    key={f.simbolo} className={`${seleccion?.simbolo === f.simbolo ? 'elegida ' : ''}${f.posicion ? 'fijada ' : ''}grupo-${f.grupo}`}
                    onClick={() => setElegida(f.simbolo)}
                  >
                    <td>{f.puesto ?? '—'}</td>
                    <td>
                      <button type="button" className="esc-simbolo" onClick={() => setElegida(f.simbolo)} aria-pressed={seleccion?.simbolo === f.simbolo}>{f.simbolo}</button>
                      <Marcas f={f} />
                      <span className="esc-movil" aria-hidden="true">{f.grupo === 'apto' ? `Puntaje ${n(f.puntaje)} · costo ${n(f.costoPb)} pb` : f.motivo ?? GRUPOS[f.grupo]}</span>
                    </td>
                    <td>{f.clase ? CLASES[f.clase] ?? f.clase : '—'}</td>
                    <td>{f.marca ? precio(f.marca) : '—'}</td>
                    <td>{n(f.movPb)}</td>
                    <td>{f.profUsd === null ? '—' : f.profUsd.toLocaleString('es-AR')}</td>
                    <td>{n(f.spreadPb)}</td>
                    <td>{n(f.costoPb)}</td>
                    <td><strong>{n(f.puntaje)}</strong></td>
                    <td className="esc-estado" title={f.motivo ?? undefined}>{f.grupo === 'apto' ? 'Apto' : f.motivo ?? GRUPOS[f.grupo]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {filas.length === 0 ? <p className="tenue chico esc-nada">Ningún mercado coincide con la búsqueda o los filtros.</p> : null}
          </div>
          {e.consultas.length || e.abstenciones.length ? (
            <div className="esc-consultas">
              <h3 className="subtitulo">Lo que vio Codex en cada consulta</h3>
              <ol>
                {e.consultas.map((x) => (
                  <li key={x.linea}>
                    <button type="button" className="esc-consulta" disabled={!x.decision} onClick={() => x.decision && onDecision(x.decision)}>
                      <span className="num">{x.consulta} · {x.corte ? <Hora utc={x.corte} seg={false} /> : 'sin hora'}</span>
                      <span>{x.conPosicion ? 'Con posición: ' : 'Enviados: '}<strong>{x.enviados.map((y) => y.simbolo).join(', ') || 'sin dato'}</strong></span>
                      <span className="tenue">{textoDecision(x.decision, x)}</span>
                    </button>
                  </li>
                ))}
                {e.abstenciones.map((x) => (
                  <li key={x.linea} className="esc-abstencion">
                    <span className="num">{x.corte ? <Hora utc={x.corte} seg={false} /> : 'sin hora'}</span>
                    <span>Abstención del escáner: <strong>{x.motivo ?? 'motivo sin dato'}</strong>. No se consultó a Codex.</span>
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
        </Panel>

        <Panel
          titulo={seleccion ? `${seleccion.simbolo} · velas y desglose` : 'Detalle'}
          nota="Velas de 1 minuto · precios de marca"
          className="esc-detalle"
          id="esc-detalle"
          acciones={velas.length ? <button type="button" className={`filtro${tabla ? ' activo' : ''}`} aria-pressed={tabla} onClick={() => setTabla(!tabla)}>Tabla</button> : null}
        >
          {seleccion ? (
            <>
              <GraficoVelas
                velas={velas} decimales={m.decimales[seleccion.simbolo] ?? 2} marcas={marcas} lineas={lineas} foco={null}
                serie={`escaner:${seleccion.simbolo}`} tabla={tabla} replay={false}
                onMarca={(id) => { const d = id[0] === 'd' ? m.decisiones[Number(id.slice(1))] : null; if (d) onDecision(d); }}
              />
              <Desglose f={seleccion} e={e} m={m} onDecision={onDecision} />
            </>
          ) : <Vacio titulo="Sin mercados en el diario" />}
        </Panel>
      </div>
    </div>
  );
}

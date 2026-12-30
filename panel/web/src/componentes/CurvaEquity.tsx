import { useEffect, useMemo, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { diaDeSegundos, horaDeSegundos, isoDeSegundos, numero, usd } from '../formato';
import type { FuenteEquity, ModeloSesion, PuntoEquity } from '../modelo';
import type { Reglas } from '../tipos';
import { Panel, Vacio } from './basicos';

const TRAZO = '#12a9c7';
const SUPERFICIE = '#171b21';
const MARGEN = { izq: 10, der: 62, arr: 18, aba: 22 };
const FUENTE: Record<FuenteEquity, string> = {
  DECISION: 'DECISION', SALIDA: 'SALIDA', RESUMEN: 'RESUMEN', INICIO_NIVEL: 'INICIO_NIVEL',
};

type Punto = PuntoEquity & { t: number };

function pasoLimpio(rango: number, cortes: number): number {
  const bruto = rango / Math.max(1, cortes);
  const potencia = 10 ** Math.floor(Math.log10(bruto));
  const base = bruto / potencia;
  return (base >= 5 ? 10 : base >= 2 ? 5 : base >= 1 ? 2 : 1) * potencia;
}

function usarTamano(): [(el: HTMLDivElement | null) => void, { ancho: number; alto: number }] {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [tamano, setTamano] = useState({ ancho: 420, alto: 190 });
  useEffect(() => {
    if (!el || typeof ResizeObserver === 'undefined') return;
    const obs = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect;
      if (width > 0 && height > 0) setTamano({ ancho: Math.round(width), alto: Math.round(height) });
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, [el]);
  return [setEl, tamano];
}

export function CurvaEquity({ modelo: m, reglas, onPunto }: {
  modelo: ModeloSesion; reglas: Reglas | null; onPunto: (linea: number) => void;
}) {
  const [ajustar, setAjustar] = useState(false);
  const [tabla, setTabla] = useState(false);
  const [sobre, setSobre] = useState<number | null>(null);
  const [caja, { ancho, alto }] = usarTamano();

  const puntos = useMemo(() => m.equity.filter((p): p is Punto => p.t !== null), [m.equity]);
  const inicio = numero(reglas?.inicio);
  const piso = numero(reglas?.piso);

  const g = useMemo(() => {
    if (puntos.length === 0) return null;
    const niveles = [...new Set(puntos.map((p) => p.nivel))];
    const tramos = niveles.map((nivel) => {
      const lista = puntos.filter((p) => p.nivel === nivel);
      const ficha = m.niveles.find((n) => n.nivel === nivel);
      const objetivo = nivel !== null ? numero(reglas?.objetivos[nivel - 1]) : null;
      const meta = numero(ficha?.meta) ?? (inicio !== null && objetivo !== null ? inicio + objetivo : null);
      return { nivel, lista, meta, desde: lista[0].t };
    });
    let t0 = puntos[0].t;
    let t1 = puntos[puntos.length - 1].t;
    if (t1 - t0 < 120) {
      t0 -= 60;
      t1 += 60;
    }
    const holgura = (t1 - t0) * 0.03;
    t0 -= holgura;
    t1 += holgura;
    const valores = puntos.map((p) => p.valor);
    let y0 = Math.min(...valores);
    let y1 = Math.max(...valores);
    if (!ajustar) {
      if (piso !== null) y0 = Math.min(y0, piso);
      for (const tr of tramos) if (tr.meta !== null) y1 = Math.max(y1, tr.meta);
    }
    if (y1 - y0 < 4) {
      y0 -= 2;
      y1 += 2;
    }
    const aire = (y1 - y0) * 0.09;
    y0 -= aire;
    y1 += aire;
    const paso = pasoLimpio(y1 - y0, 4);
    const marcasY: number[] = [];
    for (let v = Math.ceil(y0 / paso) * paso; v <= y1; v += paso) marcasY.push(v);
    const w = Math.max(80, ancho - MARGEN.izq - MARGEN.der);
    const h = Math.max(60, alto - MARGEN.arr - MARGEN.aba);
    const x = (t: number): number => MARGEN.izq + ((t - t0) / (t1 - t0)) * w;
    const y = (v: number): number => MARGEN.arr + (1 - (v - y0) / (y1 - y0)) * h;
    const cortesX = Math.max(2, Math.min(5, Math.floor(w / 90)));
    const marcasX = Array.from({ length: cortesX + 1 }, (_, k) => t0 + holgura + ((t1 - t0 - 2 * holgura) * k) / cortesX);
    return { tramos, t0, t1, y0, y1, x, y, w, h, marcasY, marcasX, variosDias: t1 - t0 > 86400, conSegundos: t1 - t0 < 600 };
  }, [puntos, m.niveles, reglas, inicio, piso, ajustar, ancho, alto]);

  const mover = (e: PointerEvent<SVGSVGElement>): void => {
    if (!g) return;
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    let mejor = 0;
    let distancia = Infinity;
    puntos.forEach((p, k) => {
      const d = Math.abs(g.x(p.t) - px);
      if (d <= distancia) {
        distancia = d;
        mejor = k;
      }
    });
    setSobre(mejor);
  };
  const teclas = (e: KeyboardEvent<SVGSVGElement>): void => {
    if (puntos.length === 0) return;
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      const actual = sobre ?? puntos.length - 1;
      setSobre(Math.max(0, Math.min(puntos.length - 1, actual + (e.key === 'ArrowRight' ? 1 : -1))));
    } else if (e.key === 'Enter' && sobre !== null) onPunto(puntos[sobre].linea);
    else if (e.key === 'Escape') setSobre(null);
  };

  const activo = sobre !== null ? puntos[sobre] ?? null : null;
  const superados = m.niveles.filter((n) => n.cerradas > 0 || n.superado || n.linea !== null);

  return (
    <Panel
      titulo="Curva de equity"
      className="equity"
      id="equity"
      acciones={puntos.length ? (
        <>
          <button type="button" className={`filtro${ajustar ? ' activo' : ''}`} aria-pressed={ajustar} onClick={() => setAjustar(!ajustar)} title="Acercar la escala a los valores observados. Sin activar, la escala incluye el piso y la meta.">
            Acercar
          </button>
          <button type="button" className={`filtro${tabla ? ' activo' : ''}`} aria-pressed={tabla} onClick={() => setTabla(!tabla)}>Tabla</button>
        </>
      ) : null}
    >
      {!g ? (
        <Vacio titulo="Sin observaciones de equity">
          {m.tipo === 'comprobacion' ? 'La comprobación de datos no simula una cuenta.' : 'El diario todavía no trae valores de equity con hora.'}
        </Vacio>
      ) : tabla ? (
        <div className="tabla-caja">
          <table className="tabla">
            <caption className="oculto">Equity observada en el diario, en orden de tiempo</caption>
            <thead><tr><th>Hora</th><th>Nivel</th><th>Equity</th><th>Origen</th><th>Línea</th></tr></thead>
            <tbody>
              {puntos.map((p) => (
                <tr key={`${p.linea}-${p.fuente}`}>
                  <td title={`UTC original ${isoDeSegundos(p.t)}`}>{horaDeSegundos(p.t)}{p.horaInferida ? ' (inferida)' : ''}</td>
                  <td>{p.nivel ?? 'Sin dato'}</td>
                  <td>{usd(p.valor)}{p.conPosicion ? ' con flotante' : ''}</td>
                  <td>{FUENTE[p.fuente]}</td>
                  <td>{p.linea}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="equity-caja" ref={caja}>
          <svg
            width={ancho} height={alto} className="equity-svg" tabIndex={0} role="img"
            aria-label={`Equity observada: ${puntos.length} puntos. Último valor ${usd(puntos[puntos.length - 1].valor)}. Flechas para recorrer los puntos, Enter para abrir el evento. La tabla ofrece los mismos datos.`}
            onPointerMove={mover} onPointerLeave={() => setSobre(null)} onKeyDown={teclas}
            onClick={() => { if (activo) onPunto(activo.linea); }}
          >
            {g.marcasY.map((v) => (
              <g key={v}>
                <line x1={MARGEN.izq} x2={MARGEN.izq + g.w} y1={g.y(v)} y2={g.y(v)} className="eq-rejilla" />
                <text x={MARGEN.izq + g.w + 6} y={g.y(v) + 3.5} className="eq-eje">{v.toLocaleString('es-AR')}</text>
              </g>
            ))}
            {g.marcasX.map((t, k) => (
              <text key={k} x={g.x(t)} y={alto - 6} textAnchor={k === 0 ? 'start' : k === g.marcasX.length - 1 ? 'end' : 'middle'} className="eq-eje">
                {g.variosDias ? `${diaDeSegundos(t)} ` : ''}{horaDeSegundos(t, g.conSegundos)}
              </text>
            ))}
            {piso !== null && piso >= g.y0 && piso <= g.y1 ? (
              <g>
                <line x1={MARGEN.izq} x2={MARGEN.izq + g.w} y1={g.y(piso)} y2={g.y(piso)} className="eq-referencia" />
                <text x={MARGEN.izq + 4} y={g.y(piso) - 5} className="eq-rotulo">Piso {usd(piso).replace(',00', '')}</text>
              </g>
            ) : null}
            {g.tramos.map((tr, k) => {
              const hasta = k + 1 < g.tramos.length ? g.tramos[k + 1].desde : g.t1;
              const xa = k === 0 ? MARGEN.izq : g.x(tr.desde);
              const xb = k + 1 < g.tramos.length ? g.x(hasta) : MARGEN.izq + g.w;
              return (
                <g key={`ref-${tr.nivel}`}>
                  {k > 0 ? <line x1={xa} x2={xa} y1={MARGEN.arr - 6} y2={MARGEN.arr + g.h} className="eq-corte" /> : null}
                  {tr.nivel !== null && g.tramos.length > 1 ? <text x={xa + 4} y={MARGEN.arr - 6} className="eq-rotulo">{xb - xa >= 52 ? 'Nivel ' : 'N'}{tr.nivel}</text> : null}
                  {tr.meta !== null && tr.meta >= g.y0 && tr.meta <= g.y1 ? (
                    <>
                      <line x1={xa} x2={xb} y1={g.y(tr.meta)} y2={g.y(tr.meta)} className="eq-referencia" />
                      {xb - xa >= 96 ? (
                        <text x={xb - 4} y={g.y(tr.meta) - 5} textAnchor="end" className="eq-rotulo">
                          Meta {usd(tr.meta).replace(',00', '')}
                        </text>
                      ) : null}
                    </>
                  ) : null}
                </g>
              );
            })}
            {g.tramos.map((tr) => (
              <polyline
                key={`linea-${tr.nivel}`} fill="none" stroke={TRAZO} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                points={tr.lista.map((p) => `${g.x(p.t).toFixed(1)},${g.y(p.valor).toFixed(1)}`).join(' ')}
              />
            ))}
            {activo ? <line x1={g.x(activo.t)} x2={g.x(activo.t)} y1={MARGEN.arr} y2={MARGEN.arr + g.h} className="eq-cursor" /> : null}
            {puntos.map((p, k) => (
              <circle
                key={`${p.linea}-${p.fuente}`} cx={g.x(p.t)} cy={g.y(p.valor)} r={k === sobre ? 6 : 4}
                fill={p.horaInferida ? SUPERFICIE : TRAZO} stroke={p.horaInferida ? TRAZO : SUPERFICIE} strokeWidth={2}
              />
            ))}
          </svg>
          {activo ? (
            <div
              className="eq-ayuda" role="status"
              style={{ left: Math.max(4, Math.min(ancho - 204, g.x(activo.t) - 100)), top: g.y(activo.valor) > alto / 2 ? 4 : undefined, bottom: g.y(activo.valor) > alto / 2 ? undefined : 26 }}
            >
              <strong className="num">{usd(activo.valor)}</strong>
              <span>{horaDeSegundos(activo.t)}{activo.horaInferida ? ' · hora inferida del diario' : ''} · {FUENTE[activo.fuente]}</span>
              <span>Nivel {activo.nivel ?? 'sin dato'} · línea {activo.linea}{activo.conPosicion ? ' · incluye flotante' : ''}</span>
            </div>
          ) : null}
        </div>
      )}
      {g ? (
        <p
          className="tenue chico equity-pie"
          title="Cada punto es un valor escrito en el diario. La línea solo une observaciones y se corta en cada reinicio de nivel. El punto hueco es el RESUMEN, ubicado en la última hora del diario."
        >
          {puntos.length} punto{puntos.length === 1 ? '' : 's'} observado{puntos.length === 1 ? '' : 's'} en el diario. La línea solo los une.{puntos.some((p) => p.horaInferida) ? ' Hueco: RESUMEN.' : ''}
        </p>
      ) : null}
      {superados.length > 1 ? (
        <ul className="niveles-lista">
          {superados.map((n) => (
            <li key={n.nivel}>
              <strong>N{n.nivel}</strong> {n.superado ? 'superado ✓' : n.nivel === m.indicadores.nivel ? 'en curso' : 'sin cierre'}
              <span className="num"> · meta {n.meta ? usd(n.meta).replace(',00', '') : 'sin dato'} · PnL realizado {usd(n.pnlRealizado, true)} · {n.cerradas} cerrada{n.cerradas === 1 ? '' : 's'}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </Panel>
  );
}

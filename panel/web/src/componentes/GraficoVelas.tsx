import {
  CandlestickSeries, ColorType, CrosshairMode, LineStyle, TickMarkType, createChart, createSeriesMarkers,
  type CandlestickData, type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi,
  type SeriesMarker, type Time, type UTCTimestamp, type WhitespaceData,
} from 'lightweight-charts';
import { useEffect, useMemo, useRef, useState } from 'react';
import { diaDeSegundos, horaDeSegundos, isoDeSegundos, precio } from '../formato';
import type { Vela } from '../modelo';
import { Vacio } from './basicos';

export const COLOR = {
  alza: '#1fb5a0', baja: '#ef5b5d', alzaTenue: 'rgba(31,181,160,0.42)', bajaTenue: 'rgba(239,91,93,0.42)',
  propuesta: '#9887ef', espera: '#8490a0', ejecucion: '#eef2fb', superficie: '#0f1524',
  texto: '#a6b1c9', rejilla: 'rgba(148,170,224,0.08)', borde: 'rgba(148,170,224,0.18)',
};

export interface MarcaGrafico {
  id: string;
  t: number;
  forma: 'circle' | 'square' | 'arrowUp' | 'arrowDown';
  posicion: 'aboveBar' | 'belowBar';
  color: string;
  texto: string;
  /** Lo que se lee al pasar el cursor por el símbolo. */
  descripcion: string;
  destacada?: boolean;
}

export interface LineaPrecio {
  precio: number;
  titulo: string;
  color: string;
  punteada: boolean;
}

export interface Foco {
  t: number;
  clave: number;
}

interface Props {
  velas: Vela[];
  decimales: number;
  marcas: MarcaGrafico[];
  lineas: LineaPrecio[];
  foco: Foco | null;
  /** Cambia con el mercado o la sesión: el encuadre vuelve al final de la serie. */
  serie: string;
  tabla: boolean;
  /** Los diarios de replay no registran velas. */
  replay: boolean;
  onMarca: (id: string) => void;
}

const FUENTE = '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif';

function etiquetaEje(time: Time, tipo: TickMarkType): string {
  const t = time as number;
  if (tipo === TickMarkType.Year || tipo === TickMarkType.Month || tipo === TickMarkType.DayOfMonth) return diaDeSegundos(t);
  return horaDeSegundos(t, tipo === TickMarkType.TimeWithSeconds);
}

export function GraficoVelas({ velas, decimales, marcas, lineas, foco, serie, tabla, replay, onMarca }: Props) {
  const caja = useRef<HTMLDivElement>(null);
  const grafico = useRef<IChartApi | null>(null);
  const velasApi = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const marcasApi = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lineasApi = useRef<IPriceLine[]>([]);
  const porTiempo = useRef(new Map<number, Vela>());
  const tiempos = useRef<number[]>([]);
  const serieVista = useRef<string | null>(null);
  // El eje no necesita los 8 decimales que trae una marca. La lectura y la tabla muestran el dato entero.
  const nivel = velas.length ? velas[velas.length - 1].c : 0;
  const decimalesEje = Math.min(decimales, nivel >= 1000 ? 2 : nivel >= 10 ? 3 : nivel >= 0.1 ? 4 : decimales);
  const decimalesRef = useRef(decimalesEje);
  const [cursor, setCursor] = useState<Vela | null>(null);
  const [sobreMarca, setSobreMarca] = useState<string | null>(null);
  const alElegir = useRef(onMarca);
  alElegir.current = onMarca;
  const [fallo, setFallo] = useState(false);
  const hayVelas = velas.length > 0;
  decimalesRef.current = decimalesEje;

  useEffect(() => {
    if (!caja.current || !hayVelas || tabla) return;
    let api: IChartApi;
    try {
      api = createChart(caja.current, {
        autoSize: true,
        layout: {
          background: { type: ColorType.Solid, color: COLOR.superficie }, textColor: COLOR.texto,
          fontFamily: FUENTE, fontSize: 11, attributionLogo: true,
        },
        grid: { vertLines: { color: COLOR.rejilla }, horzLines: { color: COLOR.rejilla } },
        rightPriceScale: { borderColor: COLOR.borde, scaleMargins: { top: 0.14, bottom: 0.12 } },
        timeScale: {
          borderColor: COLOR.borde, timeVisible: true, secondsVisible: false, rightOffset: 4,
          tickMarkFormatter: etiquetaEje,
        },
        crosshair: {
          mode: CrosshairMode.Normal,
          vertLine: { color: 'rgba(255,255,255,0.28)', labelBackgroundColor: '#22304f', style: LineStyle.Solid, width: 1 },
          horzLine: { color: 'rgba(255,255,255,0.28)', labelBackgroundColor: '#22304f', style: LineStyle.Solid, width: 1 },
        },
        localization: {
          locale: 'es-AR',
          timeFormatter: (time: Time) => `${diaDeSegundos(time as number)} ${horaDeSegundos(time as number, false)}`,
          priceFormatter: (p: number) => precio(p.toFixed(decimalesRef.current), decimalesRef.current),
        },
        handleScroll: { vertTouchDrag: false },
      });
    } catch {
      setFallo(true);
      return;
    }
    const s = api.addSeries(CandlestickSeries, {
      upColor: COLOR.alza, downColor: COLOR.baja, wickUpColor: COLOR.alza, wickDownColor: COLOR.baja,
      borderVisible: false, priceLineVisible: false, lastValueVisible: true,
    });
    grafico.current = api;
    velasApi.current = s;
    marcasApi.current = createSeriesMarkers(s, []);
    serieVista.current = null;
    api.subscribeCrosshairMove((p) => {
      setCursor(typeof p.time === 'number' ? porTiempo.current.get(p.time) ?? null : null);
      setSobreMarca(typeof p.hoveredObjectId === 'string' ? p.hoveredObjectId : null);
    });
    api.subscribeClick((p) => {
      if (typeof p.hoveredObjectId === 'string') alElegir.current(p.hoveredObjectId);
    });
    return () => {
      api.remove();
      grafico.current = null;
      velasApi.current = null;
      marcasApi.current = null;
      lineasApi.current = [];
    };
  }, [hayVelas, tabla]);

  // Datos y símbolos. Una marca sin vela ocupa un hueco vacío: no se dibuja un precio inventado.
  useEffect(() => {
    const api = grafico.current;
    const s = velasApi.current;
    if (!api || !s) return;
    const mapa = new Map<number, Vela>();
    for (const v of velas) mapa.set(v.t, v);
    porTiempo.current = mapa;
    const huecos = marcas.filter((m) => !mapa.has(m.t)).map((m) => m.t);
    const todos = [...new Set([...mapa.keys(), ...huecos])].sort((a, b) => a - b);
    tiempos.current = todos;
    const datos: (CandlestickData<Time> | WhitespaceData<Time>)[] = todos.map((t) => {
      const v = mapa.get(t);
      if (!v) return { time: t as UTCTimestamp };
      const base = { time: t as UTCTimestamp, open: v.o, high: v.h, low: v.l, close: v.c };
      if (v.origen !== 'contexto') return base;
      const tenue = v.c >= v.o ? COLOR.alzaTenue : COLOR.bajaTenue;
      return { ...base, color: tenue, wickColor: tenue, borderColor: tenue };
    });
    s.applyOptions({ priceFormat: { type: 'price', precision: decimalesEje, minMove: 10 ** -decimalesEje } });
    s.setData(datos);
    const simbolos: SeriesMarker<Time>[] = [...marcas].sort((a, b) => a.t - b.t).map((m) => ({
      time: m.t as UTCTimestamp, position: m.posicion, shape: m.forma, color: m.color, text: m.texto,
      id: m.id, size: m.destacada ? 2 : 1,
    }));
    marcasApi.current?.setMarkers(simbolos);
    if (serieVista.current !== serie) {
      serieVista.current = serie;
      const n = todos.length;
      if (n <= 150) api.timeScale().fitContent();
      else api.timeScale().setVisibleLogicalRange({ from: n - 120, to: n + 3 });
    }
  }, [velas, marcas, decimalesEje, serie, hayVelas, tabla]);

  // Entrada, stop y objetivo: únicamente con los precios registrados de la operación.
  useEffect(() => {
    const s = velasApi.current;
    if (!s) return;
    for (const l of lineasApi.current) s.removePriceLine(l);
    lineasApi.current = lineas.map((l) => s.createPriceLine({
      price: l.precio, color: l.color, lineWidth: 1, lineStyle: l.punteada ? LineStyle.Dashed : LineStyle.Solid,
      axisLabelVisible: true, title: l.titulo,
    }));
  }, [lineas, hayVelas, tabla]);

  useEffect(() => {
    const api = grafico.current;
    if (!api || !foco || tiempos.current.length === 0) return;
    let indice = tiempos.current.findIndex((t) => t >= foco.t);
    if (indice < 0) indice = tiempos.current.length - 1;
    api.timeScale().setVisibleLogicalRange({ from: indice - 28, to: indice + 28 });
  }, [foco, hayVelas, tabla]);

  const ultima = velas[velas.length - 1] ?? null;
  const lectura = cursor ?? ultima;
  const marcaActiva = sobreMarca ? marcas.find((x) => x.id === sobreMarca) ?? null : null;
  const filas = useMemo(() => (tabla ? [...velas].reverse().slice(0, 240) : []), [tabla, velas]);

  if (!hayVelas) {
    return (
      <Vacio titulo="Sin velas registradas para este mercado">
        {replay ? 'Los diarios de replay no registran velas: el motor las lee del CSV de precios.' : 'El diario no trae CONTEXTO_INICIAL ni MARCAS de este mercado.'}
        {' '}El panel no dibuja precios que no estén registrados.
      </Vacio>
    );
  }
  if (tabla) {
    return (
      <div className="tabla-caja">
        <table className="tabla">
          <caption className="oculto">Velas de un minuto, precios de marca, de la más reciente a la más antigua</caption>
          <thead><tr><th>Hora</th><th>Apertura</th><th>Máximo</th><th>Mínimo</th><th>Cierre</th><th>Origen</th></tr></thead>
          <tbody>
            {filas.map((v) => (
              <tr key={v.t}>
                <td title={`UTC original ${isoDeSegundos(v.t)}`}>{diaDeSegundos(v.t)} {horaDeSegundos(v.t, false)}</td>
                {v.crudo.map((x, k) => <td key={k}>{precio(x)}</td>)}
                <td>{v.origen === 'contexto' ? 'Contexto reconstruido' : `MARCAS · línea ${v.linea}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <div className="grafico">
      {marcaActiva ? (
        <div className="grafico-lectura num">
          <strong>{marcaActiva.descripcion}</strong>
          <span className="tenue">clic para abrir el detalle</span>
        </div>
      ) : lectura ? (
        <div className="grafico-lectura num" aria-live="off">
          <span title={`UTC original ${isoDeSegundos(lectura.t)}`}>{horaDeSegundos(lectura.t, false)}</span>
          <span><i>A</i>{precio(lectura.crudo[0])}</span>
          <span><i>Máx</i>{precio(lectura.crudo[1])}</span>
          <span><i>Mín</i>{precio(lectura.crudo[2])}</span>
          <span><i>C</i>{precio(lectura.crudo[3])}</span>
          <span className={lectura.c >= lectura.o ? 'gana' : 'pierde'}>{lectura.c >= lectura.o ? '▲ alza' : '▼ baja'}</span>
          {lectura.origen === 'contexto' ? <span className="tenue">contexto inicial · hora reconstruida</span> : null}
          {!cursor ? <span className="tenue">última vela</span> : null}
        </div>
      ) : null}
      {fallo ? <Vacio titulo="No se pudo dibujar el gráfico">Usá la vista de tabla para leer las velas registradas.</Vacio> : null}
      <div className="grafico-lienzo" ref={caja} role="img" aria-label="Gráfico de velas de un minuto con precios de marca. La vista de tabla ofrece los mismos datos." />
    </div>
  );
}

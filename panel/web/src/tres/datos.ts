// Datos de las escenas 3D. Funciones puras: ordenan y proyectan lo que el diario registró.
// No estiman precios ni puntajes; los aportes de cada torre son los mismos del desglose.

import { numero } from '../formato';
import type { ModeloEscaner } from '../escaner';
import { ACCIONES_ENTRADA, type ModeloSesion } from '../modelo';

/** Orden fijo: el color sigue al mercado, no a su puesto. Validado para daltonismo sobre fondo oscuro. */
export const COLORES_SERIE = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef'];
/** Movimiento, liquidez y costo. */
export const COLORES_PARTE = ['#338ced', '#00a888', '#e76624'] as const;
export const NOMBRES_PARTE = ['Movimiento', 'Liquidez', 'Costo'] as const;

const MAX_PUNTOS = 480;
const MAX_TORRES = 12;
const MAX_APARTADOS = 6;

export interface PuntoRelieve { t: number; precio: number; pb: number }
export interface SerieRelieve { mercado: string; color: string; puntos: PuntoRelieve[]; cambioPb: number }
export interface Hito { t: number; accion: string; mercado: string | null; consulta: number | null }
export interface Operado { mercado: string; t: number; tipo: 'entrada' | 'salida'; lado: string | null }

export interface DatosRelieve {
  series: SerieRelieve[];
  /** Mercados con velas que no entran en la escena. */
  omitidos: string[];
  hitos: Hito[];
  operados: Operado[];
  tMin: number;
  tMax: number;
  /** Mayor cambio absoluto, para la escala vertical. */
  maxPb: number;
  /** Momento contra el que se mide el cambio. */
  tBase: number | null;
}

/** Conserva el primero, el último y como mucho `max` puntos repartidos. */
function recortar<T>(lista: T[], max: number): T[] {
  if (lista.length <= max) return lista;
  const paso = (lista.length - 1) / (max - 1);
  return Array.from({ length: max }, (_, i) => lista[Math.round(i * paso)]);
}

export function datosRelieve(m: ModeloSesion): DatosRelieve {
  const tBase = m.comienzo?.t ?? null;
  const series: SerieRelieve[] = [];
  const conVelas = m.mercados
    .map((mercado, orden) => ({
      mercado, orden,
      velas: (m.velas[mercado] ?? []).filter((v) => Number.isFinite(v.c) && v.c > 0).sort((a, b) => a.t - b.t),
    }))
    .filter((x) => x.velas.length >= 2);
  // Si no entran todos, primero los que tienen operaciones, después los que Codex propuso y por último el resto.
  const operados_ = new Set(m.operaciones.map((o) => o.mercado));
  const propuestos = new Set(m.decisiones.filter((d) => d.accion && ACCIONES_ENTRADA.has(d.accion)).map((d) => d.mercado));
  const prioridad = (x: string): number => (operados_.has(x) ? 0 : propuestos.has(x) ? 1 : 2);
  const elegidos = [...conVelas]
    .sort((a, b) => prioridad(a.mercado) - prioridad(b.mercado) || a.orden - b.orden)
    .slice(0, COLORES_SERIE.length)
    .sort((a, b) => a.orden - b.orden);
  const omitidos = conVelas.filter((x) => !elegidos.includes(x)).map((x) => x.mercado);
  const libres = new Set(COLORES_SERIE);
  for (const { mercado, orden, velas } of elegidos) {
    // Cada mercado conserva su color según su lugar en la sesión, salvo que otro ya lo use.
    const color = libres.has(COLORES_SERIE[orden % COLORES_SERIE.length]) ? COLORES_SERIE[orden % COLORES_SERIE.length] : [...libres][0];
    libres.delete(color);
    // Referencia: el último cierre anterior al inicio de la sesión. Sin él, el primero registrado.
    let base = velas[0];
    if (tBase !== null) for (const v of velas) if (v.t < tBase) base = v;
    const puntos = recortar(velas, MAX_PUNTOS).map((v) => ({ t: v.t, precio: v.c, pb: (v.c / base.c - 1) * 10000 }));
    series.push({ mercado, color, puntos, cambioPb: puntos[puntos.length - 1].pb });
  }
  const tiempos = series.flatMap((s) => [s.puntos[0].t, s.puntos[s.puntos.length - 1].t]);
  const tMin = tiempos.length ? Math.min(...tiempos) : 0;
  const tMax = tiempos.length ? Math.max(...tiempos) : 0;
  const maxPb = Math.max(1, ...series.flatMap((s) => s.puntos.map((p) => Math.abs(p.pb))));

  const hitos: Hito[] = [];
  for (const d of m.decisiones) {
    if (d.t === null || !d.accion) continue;
    const t = d.t - 60;                                     // cierre de la última vela que vio el modelo
    if (t < tMin || t > tMax) continue;
    hitos.push({
      t, accion: d.accion, consulta: d.consulta,
      mercado: ACCIONES_ENTRADA.has(d.accion) ? d.mercado : null,
    });
  }
  const operados: Operado[] = [];
  for (const o of m.operaciones) {
    if (!o.mercado) continue;
    if (o.entrada?.t != null) operados.push({ mercado: o.mercado, t: o.entrada.t, tipo: 'entrada', lado: o.lado });
    if (o.salida?.t != null) operados.push({ mercado: o.mercado, t: o.salida.t, tipo: 'salida', lado: o.lado });
  }
  return { series, omitidos, hitos, operados, tMin, tMax, maxPb, tBase };
}

export interface Torre {
  simbolo: string;
  puesto: number;
  puntaje: number;
  /** Aporte de movimiento, liquidez y costo. Suman el puntaje. */
  partes: [number, number, number];
  top5: boolean;
  enviado: boolean;
  elegido: boolean;
  posicion: boolean;
}

export interface DatosTorres {
  torres: Torre[];
  /** Evaluados que hoy no califican, con su motivo. */
  apartados: { simbolo: string; motivo: string }[];
  pesos: [number, number, number];
  masTorres: number;
}

export function datosTorres(e: ModeloEscaner): DatosTorres {
  const peso = (clave: string): number => numero(e.ajustes[clave]) ?? 0;
  const pesos: [number, number, number] = [peso('peso_movimiento'), peso('peso_liquidez'), peso('peso_costo')];
  const todas: Torre[] = [];
  for (const f of e.filas) {
    if (f.grupo !== 'apto' || f.puesto === null || f.puntaje === null) continue;
    if (f.pMov === null || f.pLiq === null || f.pCosto === null) continue;
    todas.push({
      simbolo: f.simbolo, puesto: f.puesto, puntaje: f.puntaje,
      partes: [(f.pMov * pesos[0]) / 100, (f.pLiq * pesos[1]) / 100, ((100 - f.pCosto) * pesos[2]) / 100],
      top5: f.top5, enviado: f.enviado, elegido: f.elegido, posicion: f.posicion,
    });
  }
  todas.sort((a, b) => a.puesto - b.puesto);
  const apartados = e.filas
    .filter((f) => f.grupo === 'excluido')
    .slice(0, MAX_APARTADOS)
    .map((f) => ({ simbolo: f.simbolo, motivo: (f.motivo ?? 'no califica').split(':')[0] }));
  return { torres: todas.slice(0, MAX_TORRES), apartados, pesos, masTorres: Math.max(0, todas.length - MAX_TORRES) };
}

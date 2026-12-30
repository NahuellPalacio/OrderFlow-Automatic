// Símbolos y líneas del gráfico para una sesión con ejecución externa. Las entradas y los
// cierres salen de lo que informó la plataforma (eventos EJ_), nunca de fills simulados.

import { COLOR, type LineaPrecio, type MarcaGrafico } from './componentes/GraficoVelas';
import type { Seleccion } from './componentes/Detalle';
import { decisionExterna, nombreMotivoCierre, type ModeloEjecucion, type OperacionEjecucion } from './ejecucion';
import { horaDeSegundos, numero } from './formato';
import { ACCIONES_ENTRADA, type ModeloSesion } from './modelo';

/** Prefijo de las marcas que vienen de la plataforma. Al elegirlas se abre la vista de ejecución. */
export const MARCA_PLATAFORMA = 'x';

const minuto = (t: number): number => Math.floor(t / 60) * 60;

export function marcasDeEjecucion(
  m: ModeloSesion, ej: ModeloEjecucion, mercado: string | null, seleccion: Seleccion | null,
): MarcaGrafico[] {
  if (!mercado) return [];
  const marcas: MarcaGrafico[] = [];
  const elegida = seleccion?.tipo === 'decision' ? seleccion.id : null;
  for (const d of m.decisiones) {
    if (d.t === null) continue;
    const destacada = elegida === d.id;
    // La referencia de una decisión es el cierre de la última vela que vio el modelo.
    const t = d.t - 60;
    const vista = `al cierre de la vela de ${horaDeSegundos(t, false)}`;
    const estado = decisionExterna(ej, m, d.id);
    if (d.accion && ACCIONES_ENTRADA.has(d.accion)) {
      if (d.mercado !== mercado) continue;
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.propuesta, texto: d.accion, destacada,
        descripcion: `Propuesta ${d.accion} en ${mercado} ${vista} · ${estado?.etiqueta ?? 'Sin ejecución confirmada'} · línea ${d.linea}`,
      });
    } else if (d.accion === 'CERRAR') {
      const op = estado?.operacion !== null && estado?.operacion !== undefined ? ej.operaciones[estado.operacion] : null;
      if (op && op.mercado !== mercado) continue;
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.propuesta, texto: 'CERRAR', destacada,
        descripcion: `Propuesta CERRAR ${vista} · ${estado?.etiqueta ?? 'Sin cierre registrado'} · línea ${d.linea}`,
      });
    } else if (d.accion === 'ESPERAR') {
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.espera, texto: '', destacada,
        descripcion: `Codex decidió esperar ${vista} · línea ${d.linea}`,
      });
    }
  }
  for (const o of ej.operaciones) {
    if (o.mercado !== mercado) continue;
    if (o.entrada && o.entrada.t !== null) {
      marcas.push({
        id: `${MARCA_PLATAFORMA}e${o.id}`, t: minuto(o.entrada.t), forma: o.accion === 'SHORT' ? 'arrowDown' : 'arrowUp',
        posicion: 'belowBar', color: COLOR.ejecucion, texto: `Entrada ${o.accion ?? ''}`.trim(),
        descripcion: `Entrada ${o.accion ?? ''} ejecutada en la plataforma a ${o.entrada.precio ?? 'precio sin dato'} · línea ${o.entrada.linea}`,
      });
    }
    if (o.cierre?.confirmado && o.cierre.t !== null) {
      marcas.push({
        id: `${MARCA_PLATAFORMA}c${o.id}`, t: minuto(o.cierre.t), forma: 'square', posicion: 'belowBar',
        color: COLOR.ejecucion, texto: 'Cierre',
        descripcion: `Cierre confirmado por la plataforma · ${nombreMotivoCierre(o.cierre.motivo)} · línea ${o.cierre.linea}`,
      });
    }
  }
  return marcas;
}

/** Operación de ejecución que se dibuja por defecto: la última con exposición sin cierre confirmado. */
export function operacionAbierta(ej: ModeloEjecucion): OperacionEjecucion | null {
  return [...ej.operaciones].reverse().find((o) => o.entrada !== null && !o.cierre?.confirmado) ?? null;
}

/** Niveles de una operación en la plataforma: precio de entrada informado y protecciones enviadas. */
export function lineasDeEjecucion(o: OperacionEjecucion | null, mercado: string | null): LineaPrecio[] {
  if (!o || !mercado || o.mercado !== mercado) return [];
  const lista: LineaPrecio[] = [];
  const agregar = (crudo: string | null | undefined, titulo: string, color: string, punteada: boolean): void => {
    const p = numero(crudo);
    if (p !== null) lista.push({ precio: p, titulo, color, punteada });
  };
  agregar(o.entrada?.precio, 'Entrada', '#c9d1dc', false);
  agregar(o.envio?.stop, 'Stop', COLOR.baja, true);
  agregar(o.envio?.objetivo, 'Objetivo', COLOR.alza, true);
  return lista;
}

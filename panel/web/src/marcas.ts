// Símbolos y líneas del gráfico de velas. Compartido por la vista de sesión y la del escáner.

import { COLOR, type LineaPrecio, type MarcaGrafico } from './componentes/GraficoVelas';
import type { Seleccion } from './componentes/Detalle';
import { horaDeSegundos, numero } from './formato';
import { ACCIONES_ENTRADA, etiquetaEstado, type Decision, type ModeloSesion, type Operacion } from './modelo';

/** Símbolos del gráfico: círculo para propuestas, flecha para entradas, cuadrado para salidas. */
export function marcasDe(m: ModeloSesion, mercado: string | null, seleccion: Seleccion | null): MarcaGrafico[] {
  if (!mercado) return [];
  const marcas: MarcaGrafico[] = [];
  const elegida = seleccion?.tipo === 'decision' ? seleccion.id : null;
  // Orden de escritura: permite saber qué posición estaba abierta cuando se propuso CERRAR.
  type Paso = { linea: number; d?: Decision; abre?: Operacion; cierra?: boolean };
  const pasos: Paso[] = m.decisiones.map((d) => ({ linea: d.linea, d }));
  for (const o of m.operaciones) {
    if (o.entrada) pasos.push({ linea: o.entrada.linea, abre: o });
    if (o.salida) pasos.push({ linea: o.salida.linea, cierra: true });
  }
  pasos.sort((x, y) => x.linea - y.linea);
  let abierta: Operacion | null = null;
  for (const paso of pasos) {
    if (paso.abre) abierta = paso.abre;
    else if (paso.cierra) abierta = null;
    const d = paso.d;
    if (!d || d.t === null) continue;
    const destacada = elegida === d.id;
    // La referencia de una decisión es el cierre de la última vela que vio el modelo.
    const t = d.t - 60;
    const vista = `al cierre de la vela de ${horaDeSegundos(t, false)}`;
    if (d.accion && ACCIONES_ENTRADA.has(d.accion)) {
      if (d.mercado !== mercado) continue;
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.propuesta, texto: d.accion, destacada,
        descripcion: `Propuesta ${d.accion} en ${mercado} ${vista} · ${etiquetaEstado(d)} · línea ${d.linea}`,
      });
    } else if (d.accion === 'CERRAR') {
      if (abierta && abierta.mercado !== mercado) continue;
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.propuesta, texto: 'CERRAR', destacada,
        descripcion: `Propuesta CERRAR ${vista} · ${etiquetaEstado(d)} · línea ${d.linea}`,
      });
    } else if (d.accion === 'ESPERAR') {
      marcas.push({
        id: `d${d.id}`, t, forma: 'circle', posicion: 'aboveBar', color: COLOR.espera, texto: '', destacada,
        descripcion: `Codex decidió esperar ${vista} · línea ${d.linea}`,
      });
    }
  }
  for (const o of m.operaciones) {
    if (o.mercado !== mercado) continue;
    if (o.entrada && o.entrada.t !== null) {
      const larga = o.lado === 'LONG';
      marcas.push({
        id: `e${o.id}`, t: o.entrada.t, forma: larga ? 'arrowUp' : 'arrowDown', posicion: 'belowBar',
        color: COLOR.ejecucion, texto: `Entrada ${o.lado ?? ''}`.trim(),
        descripcion: `Entrada simulada ${o.lado ?? ''} a ${o.entrada.precio ?? 'precio sin dato'} · línea ${o.entrada.linea}`,
      });
    }
    if (o.salida && o.salida.t !== null) {
      marcas.push({
        id: `s${o.id}`, t: o.salida.t, forma: 'square', posicion: 'belowBar',
        color: COLOR.ejecucion, texto: `Salida ${o.salida.motivo ?? ''}`.trim(),
        descripcion: `Salida simulada por ${o.salida.motivo ?? 'motivo sin dato'} a ${o.salida.precio ?? 'precio sin dato'} · línea ${o.salida.linea}`,
      });
    }
  }
  return marcas;
}

/** Niveles de una operación, solo con los precios que registró el motor. */
export function lineasDe(o: Operacion | null, mercado: string | null): LineaPrecio[] {
  if (!o || !mercado || o.mercado !== mercado) return [];
  const lista: LineaPrecio[] = [];
  const agregar = (crudo: string | null | undefined, titulo: string, color: string, punteada: boolean): void => {
    const p = numero(crudo);
    if (p !== null) lista.push({ precio: p, titulo, color, punteada });
  };
  agregar(o.entrada?.precio, 'Entrada', '#c9d1dc', false);
  agregar(o.entrada?.stop, 'Stop', COLOR.baja, true);
  agregar(o.entrada?.objetivo, 'Objetivo', COLOR.alza, true);
  agregar(o.salida?.precio, 'Salida', '#c9d1dc', true);
  return lista;
}

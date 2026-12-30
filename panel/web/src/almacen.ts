// Estado del diario en el navegador. Función pura: fácil de probar sin red ni React.
//
// Garantías: una respuesta de otra sesión se ignora, una línea ya aplicada no se repite
// aunque la respuesta llegue dos veces, y un archivo reemplazado descarta lo anterior.

import type { Advertencia, Linea, Origen, RespuestaEventos } from './tipos';

export interface MetaDiario {
  tamano: number;
  lineasArchivo: number;
  bytesParciales: number;
  modificadoUtc: string;
  segundosSinCambios: number;
  horaServidorUtc: string;
}

export interface EstadoDiario {
  clave: string;
  origen: Origen;
  sesion: string;
  lineas: Linea[];
  ultimaLinea: number;
  cursor: string | null;
  advertencias: Advertencia[];
  reinicios: number;
  motivoReinicio: string | null;
  /** Verdadero cuando ya se aplicó la instantánea completa del archivo. */
  cargado: boolean;
  meta: MetaDiario | null;
}

export function claveDe(origen: Origen, sesion: string): string {
  return `${origen}:${sesion}`;
}

export function estadoInicial(origen: Origen, sesion: string): EstadoDiario {
  return {
    clave: claveDe(origen, sesion), origen, sesion, lineas: [], ultimaLinea: 0, cursor: null,
    advertencias: [], reinicios: 0, motivoReinicio: null, cargado: false, meta: null,
  };
}

/** Cuántos RANKING conservan sus filas en memoria. El panel solo muestra el último. */
export const RANKINGS_COMPLETOS = 3;

/**
 * Una sesión de 24 horas escribe un ranking por minuto. Las filas de los cortes viejos se
 * sueltan de la memoria del navegador: el diario en disco no cambia y la lista exacta de
 * cada consulta sigue completa en su evento CONSULTA.
 */
export function compactar(lineas: Linea[]): Linea[] {
  let completos = 0;
  let salida = lineas;
  for (let i = lineas.length - 1; i >= 0; i--) {
    const e = lineas[i].evento;
    if (e.tipo !== 'RANKING') continue;
    if (!Array.isArray(e.filas)) break;              // de acá hacia atrás ya está compactado
    if (++completos <= RANKINGS_COMPLETOS) continue;
    if (salida === lineas) salida = [...lineas];
    salida[i] = { linea: lineas[i].linea, evento: { ...e, filas: null, compactado: true } };
  }
  return salida;
}

export function aplicar(estado: EstadoDiario, r: RespuestaEventos): EstadoDiario {
  if (claveDe(r.origen, r.sesion) !== estado.clave) return estado;

  const meta: MetaDiario = {
    tamano: r.tamano, lineasArchivo: r.lineas, bytesParciales: r.bytes_parciales,
    modificadoUtc: r.modificado_utc, segundosSinCambios: r.segundos_sin_cambios,
    horaServidorUtc: r.hora_servidor_utc,
  };
  const base = r.reinicio
    ? { lineas: [] as Linea[], ultimaLinea: 0, advertencias: [] as Advertencia[] }
    : estado;

  let ultima = base.ultimaLinea;
  const nuevas: Linea[] = [];
  for (const item of [...r.eventos].sort((a, b) => a.linea - b.linea)) {
    if (item.linea > ultima) {
      nuevas.push(item);
      ultima = item.linea;
    }
  }
  const vistas = new Set(base.advertencias.map((a) => a.linea));
  const avisos = r.advertencias.filter((a) => !vistas.has(a.linea));

  return {
    ...estado,
    // Sin eventos nuevos se conserva la misma lista: el modelo no se recalcula en vano.
    lineas: nuevas.length || r.reinicio ? compactar([...base.lineas, ...nuevas]) : estado.lineas,
    ultimaLinea: ultima,
    advertencias: avisos.length || r.reinicio ? [...base.advertencias, ...avisos] : estado.advertencias,
    cursor: r.cursor,
    reinicios: estado.reinicios + (r.reinicio ? 1 : 0),
    motivoReinicio: r.reinicio ? r.motivo_reinicio : estado.motivoReinicio,
    cargado: estado.cargado && !r.reinicio ? true : !r.hay_mas,
    meta,
  };
}

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Evento, Linea, Reglas, RespuestaEventos } from '../tipos';

const AQUI = dirname(fileURLToPath(import.meta.url));

/** Mismos valores que `motor.py`. La prueba de Python `test_reglas_salen_del_motor` los vigila. */
export const REGLAS: Reglas = {
  fuente: 'motor.py', inicio: '5000', piso: '4750',
  objetivos: ['250', '400', '500', '750', '950'],
  premios: ['0', '112.50', '337.50', '1350', '6525'],
  ventana: 30, plazo_dias: 30, riesgo_usd: '10', reserva_usd: '25', corte_dia_usd: '30',
  nocional_max_usd: '2500',
};

/** Escenarios escritos por el motor real con `panel/herramientas/generar_escenarios.py`. */
export function escenario(nombre: string): Linea[] {
  return readFileSync(join(AQUI, 'escenarios', `${nombre}.jsonl`), 'utf-8')
    .split('\n').filter(Boolean)
    .map((texto, i) => ({ linea: i + 1, evento: JSON.parse(texto) as Evento }));
}

export function lineas(...eventos: Evento[]): Linea[] {
  return eventos.map((evento, i) => ({ linea: i + 1, evento }));
}

export function respuesta(sesion: string, eventos: Linea[], extra: Partial<RespuestaEventos> = {}): RespuestaEventos {
  const ultima = eventos.length ? eventos[eventos.length - 1].linea : 0;
  return {
    sesion, origen: 'real', reinicio: false, motivo_reinicio: null, eventos, advertencias: [],
    cursor: `c${ultima}`, lineas: ultima, tamano: ultima * 100, bytes_parciales: 0, hay_mas: false,
    modificado_utc: '2026-12-24T12:46:51Z', segundos_sin_cambios: 3,
    hora_servidor_utc: '2026-12-24T12:46:54Z', ...extra,
  };
}

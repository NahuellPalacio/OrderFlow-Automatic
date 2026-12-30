// Cuánta evidencia hay en los diarios para pensar en operar de verdad.
// Cuenta hechos registrados (consultas, entradas, cierres). Nunca suma dinero de sesiones distintas:
// cada sesión es una cartera aparte y su resultado se muestra por separado.

import { numero, segundos } from './formato';
import type { FichaSesion } from './tipos';

/** Criterio sugerido para juzgar una estrategia. No es una regla del motor. */
export const OBJETIVO_CERRADAS = 100;

export type EstadoPaso = 'hecho' | 'parcial' | 'pendiente';

export interface Paso { clave: string; titulo: string; estado: EstadoPaso; evidencia: string }

export interface SesionEvidencia {
  id: string;
  t: number | null;
  utc: string | null;
  escaner: boolean;
  consultas: number;
  cerradas: number;
  /** Equity final menos la inicial. Null si no cerró operaciones o el diario no la trae. */
  resultado: number | null;
}

export interface Camino {
  sesiones: SesionEvidencia[];
  consultas: number;
  entradas: number | null;
  cerradas: number;
  conGanancia: number;
  conPerdida: number;
  pasos: Paso[];
  titular: string;
  /** El monitor abierto es anterior y no informa entradas ni ejecución. */
  faltanDatos: boolean;
}

const plural = (n: number, uno: string, varios: string): string => `${n} ${n === 1 ? uno : varios}`;

export function construirCamino(fichas: readonly FichaSesion[], inicioUsd: number | null): Camino {
  const reales = fichas.filter((f) => f.origen === 'real');
  const faltanDatos = reales.length > 0 && reales.every((f) => f.entradas === undefined);
  // Simulación local con Codex: sesiones con COMIENZO y sin ejecución externa. Los replays no cuentan.
  const simuladas = reales.filter((f) => f.comienzo !== null && !f.ejecucion);
  const sesiones: SesionEvidencia[] = simuladas.map((f) => {
    const cerradas = f.resumen?.operaciones_cerradas ?? f.salidas ?? 0;
    const equity = numero(f.resumen?.equity_usd ?? null);
    return {
      id: f.id,
      utc: f.comienzo?.utc ?? f.creada_utc,
      t: segundos(f.comienzo?.utc ?? f.creada_utc),
      escaner: f.comienzo?.modo === 'escaner',
      consultas: f.resumen?.consultas ?? f.interrumpido?.consultas_iniciadas ?? f.decisiones,
      cerradas,
      resultado: cerradas > 0 && equity !== null && inicioUsd !== null ? equity - inicioUsd : null,
    };
  });
  sesiones.sort((a, b) => (b.t ?? 0) - (a.t ?? 0));

  const suma = (fn: (s: SesionEvidencia) => number): number => sesiones.reduce((n, s) => n + fn(s), 0);
  const consultas = suma((s) => s.consultas);
  const cerradas = suma((s) => s.cerradas);
  const entradas = faltanDatos ? null : simuladas.reduce((n, f) => n + (f.entradas ?? 0), 0);
  const conEscaner = sesiones.filter((s) => s.escaner).length;
  const sandbox = reales.filter((f) => f.ejecucion === 'SANDBOX').length;
  const lectura = reales.filter((f) => f.ejecucion === 'LIVE_READ_ONLY').length;
  const sinDatoEjecucion = 'El monitor abierto no informa este dato. Cerralo y volvé a abrir ABRIR-PANEL.cmd.';

  const pasos: Paso[] = [
    {
      clave: 'escaner', titulo: 'Escáner funcionando con mercado real',
      estado: conEscaner ? 'hecho' : 'pendiente',
      evidencia: conEscaner ? `${plural(conEscaner, 'sesión', 'sesiones')} con escáner en los diarios.` : 'Todavía no hay sesiones con escáner.',
    },
    {
      clave: 'codex', titulo: 'Codex decidiendo sobre esos datos',
      estado: consultas ? 'hecho' : 'pendiente',
      evidencia: consultas ? `${plural(consultas, 'consulta registrada', 'consultas registradas')}.` : 'Sin consultas registradas.',
    },
    {
      clave: 'operacion', titulo: 'Primera operación simulada, abierta y cerrada',
      estado: cerradas ? 'hecho' : entradas ? 'parcial' : 'pendiente',
      evidencia: cerradas ? `${plural(cerradas, 'operación cerrada', 'operaciones cerradas')}.`
        : entradas ? `${plural(entradas, 'entrada', 'entradas')} sin cierre registrado.` : 'Todavía no se abrió ninguna posición.',
    },
    {
      clave: 'muestra', titulo: `Muestra suficiente: ${OBJETIVO_CERRADAS} operaciones cerradas`,
      estado: cerradas >= OBJETIVO_CERRADAS ? 'hecho' : cerradas ? 'parcial' : 'pendiente',
      evidencia: `${cerradas} de ${OBJETIVO_CERRADAS}. Criterio sugerido, no una regla del motor.`,
    },
    {
      clave: 'sandbox', titulo: 'Envío de órdenes probado en sandbox',
      estado: sandbox ? 'parcial' : 'pendiente',
      evidencia: faltanDatos ? sinDatoEjecucion : sandbox
        ? `${plural(sandbox, 'sesión', 'sesiones')} en sandbox. Revisá en la pestaña Ejecución que haya terminado bien.`
        : 'No hay sesiones de sandbox en los diarios.',
    },
    {
      clave: 'lectura', titulo: 'Cuenta real en solo lectura',
      estado: lectura ? 'parcial' : 'pendiente',
      evidencia: faltanDatos ? sinDatoEjecucion : lectura
        ? `${plural(lectura, 'sesión', 'sesiones')} en solo lectura.` : 'No hay sesiones de cuenta real en los diarios.',
    },
    {
      clave: 'live', titulo: 'Operar en live', estado: 'pendiente',
      evidencia: 'Desactivado de fábrica. El panel no puede activarlo ni enviar órdenes.',
    },
  ];

  const titular = cerradas === 0
    ? 'Todavía no se puede saber si la estrategia gana dinero: no hay ninguna operación cerrada.'
    : cerradas < OBJETIVO_CERRADAS
      ? `Hay ${plural(cerradas, 'operación cerrada', 'operaciones cerradas')}. Es poca muestra para decidir.`
      : 'Ya hay muestra para evaluar. Mirá el resultado neto de cada sesión antes de dar el siguiente paso.';

  return {
    sesiones, consultas, entradas, cerradas,
    conGanancia: sesiones.filter((s) => (s.resultado ?? 0) > 0.004).length,
    conPerdida: sesiones.filter((s) => (s.resultado ?? 0) < -0.004).length,
    pasos, titular, faltanDatos,
  };
}

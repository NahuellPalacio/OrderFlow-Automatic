import { describe, expect, it } from 'vitest';
import { construirCamino } from '../camino';
import { construirEscaner } from '../escaner';
import { construirModelo } from '../modelo';
import type { FichaSesion } from '../tipos';
import { datosRelieve, datosTorres } from '../tres/datos';
import { escenario, REGLAS } from './util';

describe('datos de la escena 3D', () => {
  const lineas = escenario('escaner-piloto');
  const modelo = construirModelo(lineas, REGLAS);

  it('el relieve mide cada mercado contra su último cierre antes del inicio, sin inventar puntos', () => {
    const d = datosRelieve(modelo);
    expect(d.series.length).toBeGreaterThan(1);
    expect(new Set(d.series.map((s) => s.color)).size).toBe(d.series.length);
    const inicio = modelo.comienzo?.t ?? 0;
    for (const s of d.series) {
      const registrados = new Map(modelo.velas[s.mercado].map((v) => [v.t, v.c]));
      for (const p of s.puntos) expect(registrados.get(p.t)).toBe(p.precio);
      const base = s.puntos.filter((p) => p.t < inicio).pop() ?? s.puntos[0];
      expect(base.pb).toBeCloseTo(0, 9);
      expect(s.cambioPb).toBeCloseTo((s.puntos[s.puntos.length - 1].precio / base.precio - 1) * 10000, 6);
    }
    expect(d.operados.map((o) => o.tipo)).toEqual(expect.arrayContaining(['entrada', 'salida']));
    // Una espera no se ubica en ningún mercado; una propuesta de entrada sí.
    for (const h of d.hitos) expect(h.mercado === null).toBe(h.accion !== 'LONG' && h.accion !== 'SHORT');
  });

  it('si no entran todos los mercados, el que tuvo una operación se dibuja igual', () => {
    const d = datosRelieve(modelo);
    expect(d.omitidos.length).toBeGreaterThan(0);
    for (const o of modelo.operaciones) expect(d.series.map((s) => s.mercado)).toContain(o.mercado);
  });

  it('cada torre suma exactamente el puntaje que registró el escáner', () => {
    const e = construirEscaner(lineas, modelo);
    const d = datosTorres(e);
    expect(d.torres.length).toBeGreaterThan(0);
    expect(d.torres.map((t) => t.puesto)).toEqual([...d.torres.map((t) => t.puesto)].sort((a, b) => a - b));
    for (const t of d.torres) expect(t.partes[0] + t.partes[1] + t.partes[2]).toBeCloseTo(t.puntaje, 1);
    expect(d.apartados.length).toBeGreaterThan(0);
    for (const a of d.apartados) expect(a.motivo.length).toBeGreaterThan(0);
  });

  it('sin velas ni ranking no hay nada que dibujar', () => {
    const m = construirModelo(escenario('caso-real'), REGLAS);
    expect(datosRelieve(m).series).toEqual([]);
    expect(datosTorres(construirEscaner(escenario('caso-real'), m)).torres).toEqual([]);
  });
});

function ficha(id: string, extra: Partial<FichaSesion>): FichaSesion {
  return {
    id, origen: 'real', forma: 'carpeta', creada_utc: '2026-12-24T12:00:00Z', tamano: 1, modificado_utc: '2026-12-24T12:00:00Z',
    segundos_sin_cambios: 900, lineas: 1, advertencias: 0, decisiones: 0, primer_tipo: 'COMIENZO', ultimo_tipo: 'RESUMEN',
    ultimo_utc: null, modo: null, parcial: false, agentes: [], resumen: null, interrumpido: null, entradas: 0, salidas: 0, ejecucion: null,
    comienzo: { utc: '2026-12-24T12:00:00Z', modelo: 'auto', mercados: null, consultas_maximas: 6, objetivo_nivel: 4, modo: 'escaner' },
    ...extra,
  };
}
const resumen = (cerradas: number, equity: string, consultas: number): FichaSesion['resumen'] => ({
  estado: 'FIN_DE_PRUEBA', nivel: 1, equity_usd: equity, posicion_abierta: false, operaciones_cerradas: cerradas, consultas, mercados: null,
});

describe('camino a live', () => {
  it('cuenta hechos de las simulaciones reales y deja el dinero separado por sesión', () => {
    const c = construirCamino([
      ficha('a', { resumen: resumen(2, '5012.50', 6), entradas: 2, salidas: 2 }),
      ficha('b', { resumen: resumen(1, '4990.00', 4), entradas: 1, salidas: 1, creada_utc: '2026-12-25T12:00:00Z' }),
      ficha('cortada', { interrumpido: { clase: 'KeyboardInterrupt', consultas_iniciadas: 3 } }),
      ficha('demo', { origen: 'demo', resumen: resumen(50, '9000', 50) }),
      ficha('replay', { comienzo: null, resumen: resumen(40, '6000', 0) }),
      ficha('sandbox', { ejecucion: 'SANDBOX', entradas: 0 }),
    ], 5000);
    expect([c.sesiones.length, c.consultas, c.entradas, c.cerradas, c.conGanancia, c.conPerdida]).toEqual([3, 13, 3, 3, 1, 1]);
    expect(c.sesiones.map((s) => s.resultado).filter((x) => x !== null).sort()).toEqual([-10, 12.5]);
    const estado = Object.fromEntries(c.pasos.map((p) => [p.clave, p.estado]));
    expect(estado).toEqual({ escaner: 'hecho', codex: 'hecho', operacion: 'hecho', muestra: 'parcial', sandbox: 'parcial', lectura: 'pendiente', live: 'pendiente' });
    expect(c.titular).toContain('poca muestra');
  });

  it('sin cierres lo dice, y con un monitor anterior no inventa las entradas', () => {
    const viejo = ficha('a', { resumen: resumen(0, '5000', 6) });
    delete viejo.entradas;
    delete viejo.salidas;
    delete viejo.ejecucion;
    const c = construirCamino([viejo], 5000);
    expect(c.titular).toContain('no hay ninguna operación cerrada');
    expect([c.faltanDatos, c.entradas, c.sesiones[0].resultado]).toEqual([true, null, null]);
    expect(c.pasos.find((p) => p.clave === 'sandbox')?.evidencia).toContain('ABRIR-PANEL.cmd');
    expect(c.pasos.find((p) => p.clave === 'live')?.estado).toBe('pendiente');
  });
});

import { describe, expect, it } from 'vitest';
import { aplicar, estadoInicial } from '../almacen';
import { construirModelo } from '../modelo';
import { escenario, REGLAS, respuesta } from './util';

const completo = escenario('piloto-completo');

describe('almacén del diario', () => {
  it('carga la instantánea y después solo las líneas nuevas', () => {
    let e = estadoInicial('real', 's1');
    expect(e.cargado).toBe(false);
    e = aplicar(e, respuesta('s1', completo.slice(0, 5)));
    expect([e.lineas.length, e.cursor, e.cargado]).toEqual([5, 'c5', true]);
    e = aplicar(e, respuesta('s1', completo.slice(5, 9)));
    expect(e.lineas.map((l) => l.linea)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(e.cursor).toBe('c9');
  });

  it('no duplica eventos al reconectar', () => {
    let e = aplicar(estadoInicial('real', 's1'), respuesta('s1', completo.slice(0, 5)));
    const repetida = respuesta('s1', completo.slice(5, 9));
    e = aplicar(e, repetida);
    e = aplicar(e, repetida);
    e = aplicar(e, respuesta('s1', completo.slice(3, 12)));
    e = aplicar(e, respuesta('s1', completo.slice(0, 5)));
    expect(e.lineas.map((l) => l.linea)).toEqual(Array.from({ length: 12 }, (_, i) => i + 1));
    expect(new Set(e.lineas.map((l) => l.linea)).size).toBe(12);
  });

  it('no mezcla la sesión anterior al cambiar de selector', () => {
    const anterior = aplicar(estadoInicial('real', 's1'), respuesta('s1', completo.slice(0, 5)));
    let nueva = estadoInicial('real', 's2');
    // Llega tarde una respuesta pedida para la sesión anterior.
    const igual = aplicar(nueva, respuesta('s1', completo.slice(5, 9)));
    expect(igual).toBe(nueva);
    nueva = aplicar(nueva, respuesta('s2', escenario('caso-real')));
    expect(nueva.lineas).toHaveLength(3);
    expect(anterior.lineas).toHaveLength(5);
    expect(construirModelo(nueva.lineas, REGLAS).resumen?.estado).toBe('IA_VERIFICADA');
    // El mismo nombre en demostración tampoco se mezcla con la sesión real.
    expect(aplicar(nueva, respuesta('s2', completo.slice(3, 9), { origen: 'demo' }))).toBe(nueva);
  });

  it('descarta lo anterior si el archivo fue reemplazado', () => {
    let e = aplicar(estadoInicial('real', 's1'), respuesta('s1', completo.slice(0, 9), {
      advertencias: [{ linea: 4, motivo: 'JSON inválido' }],
    }));
    e = aplicar(e, respuesta('s1', escenario('caso-real'), { reinicio: true, motivo_reinicio: 'archivo reemplazado' }));
    expect(e.lineas.map((l) => l.evento.tipo)).toEqual(['COMIENZO', 'DECISION', 'RESUMEN']);
    expect([e.reinicios, e.motivoReinicio, e.advertencias]).toEqual([1, 'archivo reemplazado', []]);
  });

  it('conserva la misma lista si no hay novedades', () => {
    const e = aplicar(estadoInicial('real', 's1'), respuesta('s1', completo.slice(0, 5)));
    const quieto = aplicar(e, respuesta('s1', [], { cursor: 'c5', lineas: 5, segundos_sin_cambios: 40, bytes_parciales: 17 }));
    expect(quieto.lineas).toBe(e.lineas);
    expect(quieto.meta).toMatchObject({ segundosSinCambios: 40, bytesParciales: 17 });
  });

  it('espera el final de una instantánea por lotes y no repite advertencias', () => {
    let e = aplicar(estadoInicial('real', 's1'), respuesta('s1', completo.slice(0, 3), {
      hay_mas: true, advertencias: [{ linea: 2, motivo: 'JSON inválido' }],
    }));
    expect(e.cargado).toBe(false);
    e = aplicar(e, respuesta('s1', completo.slice(3, 6), { advertencias: [{ linea: 2, motivo: 'JSON inválido' }] }));
    expect(e.cargado).toBe(true);
    expect(e.advertencias).toHaveLength(1);
  });

  it('el modelo crece igual por partes que de una vez', () => {
    let e = estadoInicial('real', 's1');
    for (let i = 0; i < completo.length; i += 7) e = aplicar(e, respuesta('s1', completo.slice(i, i + 7)));
    const porPartes = construirModelo(e.lineas, REGLAS);
    const entero = construirModelo(completo, REGLAS);
    expect(porPartes.decisiones).toEqual(entero.decisiones);
    expect(porPartes.operaciones).toEqual(entero.operaciones);
    expect(porPartes.indicadores).toEqual(entero.indicadores);
  });
});

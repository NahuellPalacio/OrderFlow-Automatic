import { describe, expect, it } from 'vitest';
import {
  decimal, diaHora, duracion, hora, nombreEstado, nombreModelo, numero, precio, puntosBasicos, segundos, usd,
} from '../formato';

describe('formato', () => {
  it('escribe importes en USD con separadores rioplatenses', () => {
    expect(usd('5000')).toBe('USD 5.000,00');
    expect(usd('250.00')).toBe('USD 250,00');
    expect(usd('13.8177351515743344000000', true)).toBe('+USD 13,82');
    expect(usd('-1.7043199170489041360000', true)).toBe('−USD 1,70');
    expect(usd(0, true)).toBe('USD 0,00');
    expect(usd('-0.001', true)).toBe('USD 0,00');
    expect(usd(null)).toBe('Sin dato');
    expect(usd('NaN')).toBe('Sin dato');
  });

  it('conserva los decimales registrados de los precios', () => {
    expect(precio('27882.450')).toBe('27.882,450');
    expect(precio('48424.10')).toBe('48.424,10');
    expect(precio('27965.527128147500')).toBe('27.965,5271');
    expect(decimal('0.08960582')).toBe('0,08960582');
    expect(decimal('1350')).toBe('1.350');
    expect(decimal('abc')).toBe('Sin dato');
    expect(puntosBasicos(9)).toBe('9 pb');
  });

  it('muestra el reloj de Buenos Aires a partir de la hora UTC', () => {
    expect(hora('2026-12-24T12:46:50Z')).toBe('09:46:50');
    expect(hora('2026-12-24T12:46:00Z', false)).toBe('09:46');
    expect(diaHora('2026-12-25T01:30:00Z')).toBe('24/12 22:30');
    expect(hora('ayer')).toBe('Sin dato');
    expect(segundos('2026-12-24T12:46:00Z')).toBe(1798116360);
    expect(segundos('2026-12-24 12:46:00')).toBeNull();
  });

  it('describe duraciones y estados', () => {
    expect(duracion(50)).toBe('50 s');
    expect(duracion(63)).toBe('1 min 3 s');
    expect(duracion(7500)).toBe('2 h 05 min');
    expect(nombreModelo('auto')).toBe('Automático');
    expect(nombreModelo('modelo-x')).toBe('modelo-x');
    expect(nombreModelo(null)).toBe('Sin dato');
    expect(nombreEstado('IA_VERIFICADA')).toBe('IA verificada');
    expect(nombreEstado('ESTADO_NUEVO')).toBe('ESTADO_NUEVO');
    expect(numero('1e5')).toBeNull();
    expect(numero(true)).toBeNull();
  });
});

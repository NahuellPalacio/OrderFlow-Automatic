import { describe, expect, it } from 'vitest';
import { numero, segundos } from '../formato';
import { construirModelo, ETIQUETA_ESTADO, tituloDecision } from '../modelo';
import { escenario, lineas, REGLAS } from './util';

const T = '2026-12-24T12:48:00Z';
const T1 = '2026-12-24T12:49:00Z';
const T2 = '2026-12-24T12:50:00Z';
const COMIENZO = {
  tipo: 'COMIENZO', utc: T, modelo: 'auto', mercados: ['NAS100', 'BTCUSDT'], consultas_maximas: 6,
  objetivo_nivel: 4, solo_simulacion: true,
};
const decision = (accion: string, mercado = '', extra: object = {}) => ({
  tipo: 'DECISION', utc: T, recibida: '2026-12-24T12:48:40Z', nivel: 1, equity: '5000',
  decision: { accion, mercado, stop_pb: mercado ? 10 : 0, objetivo_pb: mercado ? 20 : 0, fundamento: 'Dato de prueba.' },
  solo_lectura: false, ...extra,
});
const marcas = (utc: string) => ({
  tipo: 'MARCAS', utc, precios: { NAS100: ['100.0', '100.5', '99.5', '100.2'], BTCUSDT: ['50', '51', '49', '50'] },
});
const entrada = (utc: string, mercado = 'NAS100', lado = 'LONG') => ({
  utc, nivel: 1, tipo: 'ENTRADA', mercado, lado, cantidad: '2', precio: '100.01', stop: '99.9', objetivo: '100.2',
  riesgo_estimado: '0.5',
});

describe('caso real de aceptación', () => {
  const m = construirModelo(escenario('caso-real'), REGLAS);
  const d = m.decisiones[0];

  it('muestra la propuesta sin convertirla en una operación', () => {
    expect(m.tipo).toBe('piloto');
    expect(tituloDecision(d)).toBe('SHORT propuesto en NAS100');
    expect(d.estado).toBe('solo_lectura');
    expect(ETIQUETA_ESTADO[d.estado]).toBe('Solo lectura');
    expect([d.stopPb, d.objetivoPb]).toEqual([9, 20]);
    expect(d.fundamento).toContain('máximos y mínimos descendentes');
    expect(d.operacion).toBeNull();
    expect(d.vinculados).toEqual([]);
    expect(m.operaciones).toEqual([]);
    expect(m.posicion).toBeNull();
    expect(m.cronologia.map((c) => c.tipo)).toEqual(['COMIENZO', 'DECISION', 'RESUMEN']);
    expect(m.cronologia.some((c) => c.categoria === 'ejecucion')).toBe(false);
  });

  it('toma las cifras de los eventos y del motor', () => {
    expect(m.resumen?.estado).toBe('IA_VERIFICADA');
    expect(m.indicadores.equity?.valor).toBe(5000);
    expect(m.indicadores.equity?.fuente).toBe('RESUMEN');
    expect(m.indicadores.margenPiso).toBe(250);
    expect(m.resumen?.menorDistancia).toBe('250.00');
    expect(m.consultas).toEqual({ valor: 1, fuente: 'RESUMEN', maximas: 1, decisiones: 1 });
    expect(m.resumen?.cerradas).toBe(0);
    expect(m.resumen?.posicionAbierta).toBe(false);
    expect(m.indicadores.nivel).toBe(1);
    expect(m.indicadores.meta).toEqual({ valor: 5250, fuente: 'motor' });
    expect(m.indicadores.progreso).toBe(0);
    expect([m.indicadores.objetivoNivel, m.indicadores.premioObjetivo]).toEqual([4, '1350']);
    expect(m.comienzo?.modelo).toBe('auto');
  });

  it('no dibuja velas que el diario no trae', () => {
    expect(m.mercados).toEqual(['NAS100', 'BTCUSDT', 'ETHUSDT']);
    expect(m.velas).toEqual({});
    expect(m.contexto.estado).toBe('ausente');
  });

  it('informa el desfase respecto de la referencia', () => {
    expect(d.desfase).toBe(50);
    expect(d.tAplicacion).toBe((d.t as number) + 60);
  });
});

describe('piloto con apertura, cierre, veto, descarte y espera', () => {
  const m = construirModelo(escenario('piloto-completo'), REGLAS);
  const [larga, espera, tardia, vetada, corta, cerrar] = m.decisiones;

  it('confirma la apertura solo con ENTRADA en el minuto de aplicación', () => {
    expect(larga.estado).toBe('entrada');
    const op = m.operaciones[larga.operacion as number];
    expect(op.entrada?.t).toBe(larga.tAplicacion);
    expect([op.mercado, op.lado, op.decisionEntrada]).toEqual(['NAS100', 'LONG', larga.id]);
    expect(op.salida?.motivo).toBe('OBJETIVO');
    expect(op.decisionCierre).toBeNull();
  });

  it('confirma el cierre pedido solo con SALIDA', () => {
    expect(corta.estado).toBe('entrada');
    expect(cerrar.conPosicion).toBe(true);
    expect(cerrar.estado).toBe('cierre');
    expect(cerrar.motivo).toBe('MODELO');
    const op = m.operaciones[cerrar.operacion as number];
    expect(op.id).toBe(corta.operacion);
    expect(op.salida?.t).toBe(cerrar.tAplicacion);
    expect(op.swaps).toHaveLength(1);
    expect(m.posicion).toBeNull();
  });

  it('conserva el motivo del veto', () => {
    expect(vetada.estado).toBe('vetada');
    expect(vetada.motivo).toBe('objetivo insuficiente tras costos');
    expect(vetada.operacion).toBeNull();
  });

  it('conserva el motivo del descarte tardío y no le atribuye una entrada', () => {
    expect(tardia.estado).toBe('descartada');
    expect(tardia.motivo).toBe('Respuesta fuera de plazo');
    expect(tardia.operacion).toBeNull();
    expect((tardia.desfase as number) >= 59).toBe(true);
    expect(m.operaciones.some((o) => o.mercado === 'BTCUSDT')).toBe(false);
  });

  it('muestra la espera como una decisión completa', () => {
    expect(espera.estado).toBe('espera');
    expect(tituloDecision(espera)).toBe('ESPERAR · sin entrada');
    expect(espera.fundamento).toContain('laterales');
  });

  it('no descuenta dos veces comisiones ni fricción', () => {
    const cerradas = m.operaciones.filter((o) => o.salida);
    const suma = cerradas.reduce((s, o) => s + (numero(o.salida?.pnl) as number), 0);
    const saldoFinal = numero(cerradas[cerradas.length - 1].salida?.saldo) as number;
    expect(suma).toBeCloseTo(saldoFinal - 5000, 9);
    expect(m.indicadores.pnlRealizado).toBeCloseTo(suma, 9);
    expect(m.indicadores.saldo?.valor).toBeCloseTo(saldoFinal, 9);
    expect(m.indicadores.equity?.crudo).toBe('5010.55');
    expect(m.resumen?.costos).toEqual({ comision: '0.25', swap: '0.02', friccion: '0.75' });
  });

  it('arma las velas con el contexto reconstruido y las marcas', () => {
    const serie = m.velas.NAS100;
    expect(m.contexto).toMatchObject({ estado: 'reconstruido', velas: 30 });
    expect(serie).toHaveLength(121);
    expect(serie[29].t).toBe((m.comienzo?.t as number) - 60);
    expect(serie[29].origen).toBe('contexto');
    expect(serie[30]).toMatchObject({ t: m.comienzo?.t, origen: 'marcas' });
    expect(serie.every((v, i) => i === 0 || v.t === serie[i - 1].t + 60)).toBe(true);
    expect(m.decimales).toMatchObject({ NAS100: 2, BTCUSDT: 1, ETHUSDT: 2 });
  });

  it('acepta que el orden de escritura difiera del tiempo de mercado', () => {
    expect((m.niveles[0].linea as number) > larga.linea).toBe(true);
    expect(m.niveles[0].t).toBe(larga.t);
    const tiempos = m.equity.map((p) => p.t as number);
    expect([...tiempos].sort((a, b) => a - b)).toEqual(tiempos);
  });

  it('cuenta las consultas del resumen sobre el máximo', () => {
    expect(m.consultas).toMatchObject({ valor: 6, fuente: 'RESUMEN', maximas: 6 });
    expect(m.resumen?.estado).toBe('FIN_DE_PRUEBA');
  });
});

describe('sesión interrumpida', () => {
  const m = construirModelo(escenario('piloto-interrumpido'), REGLAS);

  it('queda sin resumen y con la posición simulada pendiente', () => {
    expect(m.resumen).toBeNull();
    expect(m.interrumpido).toMatchObject({ clase: 'KeyboardInterrupt', consultasIniciadas: 2 });
    expect(m.posicion).toMatchObject({ mercado: 'BTCUSDT', lado: 'LONG', salida: null });
    expect(m.posicion?.entrada?.riesgo).toBeTruthy();
    expect(m.consultas).toMatchObject({ valor: 2, fuente: 'INTERRUMPIDO', maximas: 6 });
  });

  it('marca el flotante como una estimación aparte de la equity observada', () => {
    expect(m.indicadores.equity?.fuente).toBe('DECISION');
    expect(m.indicadores.equity?.valor).toBe(5000);
    expect(m.indicadores.flotante).not.toBeNull();
    expect(m.indicadores.saldo).toEqual({ valor: 5000, fuente: 'motor', linea: null });
  });
});

describe('reinicio por nivel', () => {
  it('separa los niveles del piloto y no arrastra el PnL', () => {
    const m = construirModelo(escenario('piloto-nivel'), REGLAS);
    expect(m.niveles.map((n) => [n.nivel, n.superado])).toEqual([[1, true], [2, false]]);
    expect(m.niveles[0].pnlRealizado).toBeGreaterThan(249);
    expect(m.niveles[0].premioDisponible).toBe('0');
    expect(m.indicadores.nivel).toBe(2);
    expect(m.indicadores.pnlRealizado).toBe(0);
    expect(m.indicadores.cerradasNivel).toBe(0);
    expect(m.indicadores.equity?.valor).toBe(5000);
    expect(m.indicadores.meta).toEqual({ valor: 5400, fuente: 'evento' });
    expect(m.indicadores.progreso).toBe(0);
    const delNivel2 = m.equity.filter((p) => p.nivel === 2);
    expect(delNivel2.every((p) => p.valor === 5000)).toBe(true);
    expect(m.equity.filter((p) => p.nivel === 1).some((p) => p.valor > 5249)).toBe(true);
  });

  it('recorre los cuatro niveles del replay hasta el cobro simulado', () => {
    const m = construirModelo(escenario('replay-niveles'), REGLAS);
    expect(m.tipo).toBe('replay');
    expect(m.config?.modo).toBe('DEMO FICTICIA');
    expect(m.niveles.map((n) => n.superado)).toEqual([true, true, true, true]);
    expect(m.niveles.map((n) => n.premioDisponible)).toEqual(['0', '112.50', '337.50', '1350']);
    expect(m.finalMotor).toMatchObject({ tipo: 'COBRO_SIMULADO', premio: '1350' });
    expect([m.indicadores.objetivoNivel, m.indicadores.premioObjetivo]).toEqual([4, '1350']);
    expect(m.indicadores.nivel).toBe(4);
    expect(m.indicadores.pnlRealizado).toBeCloseTo(748.3748, 3);
    const entradas = m.decisiones.filter((d) => d.estado === 'entrada');
    expect(entradas).toHaveLength(4);
    expect(entradas.every((d) => !d.prospectiva && d.tAplicacion === d.t)).toBe(true);
    expect(m.velas).toEqual({});
    expect(m.consultas).toMatchObject({ valor: 13, fuente: 'decisiones', maximas: null });
  });
});

describe('vínculo entre propuesta y ejecución', () => {
  it('no enlaza por cercanía una entrada de otro minuto o de otro mercado', () => {
    const tarde = construirModelo(lineas(COMIENZO, decision('LONG', 'NAS100'), marcas(T), marcas(T1), marcas(T2),
      entrada(T2)), REGLAS);
    expect(tarde.decisiones[0].estado).toBe('sin_confirmacion');
    expect(tarde.operaciones[0].decisionEntrada).toBeNull();
    const otro = construirModelo(lineas(COMIENZO, decision('LONG', 'NAS100'), marcas(T), marcas(T1),
      entrada(T1, 'BTCUSDT')), REGLAS);
    expect(otro.decisiones[0].estado).toBe('sin_confirmacion');
    const lado = construirModelo(lineas(COMIENZO, decision('LONG', 'NAS100'), marcas(T), marcas(T1),
      entrada(T1, 'NAS100', 'SHORT')), REGLAS);
    expect(lado.decisiones[0].estado).toBe('sin_confirmacion');
  });

  it('no enlaza una entrada con la decisión siguiente', () => {
    const m = construirModelo(lineas(COMIENZO, decision('LONG', 'NAS100'), marcas(T), marcas(T1), entrada(T1),
      decision('LONG', 'NAS100', { utc: T })), REGLAS);
    // La segunda decisión repite la referencia: la ENTRADA anterior a ella no le pertenece.
    expect(m.decisiones.map((d) => d.estado)).toEqual(['entrada', 'sin_confirmacion']);
    expect(m.operaciones[0].decisionEntrada).toBe(0);
    expect(m.decisiones[1].operacion).toBeNull();
  });

  it('una instrucción CERRAR no demuestra un cierre', () => {
    const m = construirModelo(lineas(COMIENZO, marcas(T), entrada(T), decision('CERRAR'), marcas(T1), marcas(T2)), REGLAS);
    expect(m.decisiones[0].estado).toBe('sin_confirmacion');
    expect(m.posicion).not.toBeNull();
    expect(m.operaciones[0].decisionCierre).toBeNull();
  });

  it('distingue pendiente de sin confirmación', () => {
    const viva = construirModelo(lineas(COMIENZO, decision('SHORT', 'NAS100'), marcas(T)), REGLAS);
    expect(viva.decisiones[0].estado).toBe('pendiente');
    const cerrada = construirModelo(lineas(COMIENZO, decision('SHORT', 'NAS100'), marcas(T),
      { tipo: 'INTERRUMPIDO', clase: 'ValueError', consultas_iniciadas: 1 }), REGLAS);
    expect(cerrada.decisiones[0].estado).toBe('sin_confirmacion');
    expect(ETIQUETA_ESTADO.pendiente).toBe('Sin ejecución confirmada');
    expect(ETIQUETA_ESTADO.sin_confirmacion).toBe('Sin ejecución confirmada');
  });

  it('una propuesta SHORT de solo lectura jamás abre una posición', () => {
    const m = construirModelo(lineas(COMIENZO, decision('SHORT', 'NAS100', { solo_lectura: true }), marcas(T),
      marcas(T1)), REGLAS);
    expect(m.decisiones[0].estado).toBe('solo_lectura');
    expect(m.posicion).toBeNull();
    expect(m.operaciones).toHaveLength(0);
  });

  it('adjunta swap y vela ambigua a la operación abierta, sin tocar el PnL', () => {
    const m = construirModelo(lineas(COMIENZO, marcas(T), entrada(T),
      { utc: T1, nivel: 1, tipo: 'SWAP', importe: '0.02' },
      { utc: T1, nivel: 1, tipo: 'AMBIGUA', politica: 'adversa primero' },
      { utc: T1, nivel: 1, tipo: 'SALIDA', mercado: 'NAS100', motivo: 'STOP', precio: '99.9', pnl: '-0.5', saldo: '4999.5' }), REGLAS);
    const op = m.operaciones[0];
    expect(op.swaps.map((s) => s.importe)).toEqual(['0.02']);
    expect(op.ambiguas).toHaveLength(1);
    expect(m.indicadores.pnlRealizado).toBeCloseTo(-0.5, 9);
    expect(m.indicadores.saldo?.valor).toBe(4999.5);
    expect(m.cronologia.map((c) => c.categoria)).toEqual(['sistema', 'marcas', 'ejecucion', 'costo', 'ejecucion', 'ejecucion']);
    expect(m.cronologia[4]).toMatchObject({ titulo: 'Vela ambigua', tono: 'alerta', operacion: 0 });
  });

  it('registra el cierre aunque el motivo no sea el pedido del modelo', () => {
    const m = construirModelo(lineas(COMIENZO, marcas(T), entrada(T), decision('CERRAR'), marcas(T1),
      { utc: T1, nivel: 1, tipo: 'SALIDA', mercado: 'NAS100', motivo: 'STOP', precio: '99.9', pnl: '-0.3', saldo: '4999.7' }), REGLAS);
    expect(m.decisiones[0]).toMatchObject({ estado: 'cierre', motivo: 'STOP' });
    expect(m.indicadores.pnlRealizado).toBeCloseTo(-0.3, 9);
  });
});

describe('diarios incompletos o distintos', () => {
  it('reconstruye el contexto inicial solo si es consistente', () => {
    const vela = ['100', '101', '99', '100'];
    const ok = construirModelo(lineas(COMIENZO, { tipo: 'CONTEXTO_INICIAL', mercados: { NAS100: [vela, vela, vela] } }), REGLAS);
    expect(ok.velas.NAS100.map((v) => v.t)).toEqual([-180, -120, -60].map((d) => (segundos(T) as number) + d));
    const desparejo = construirModelo(lineas(COMIENZO,
      { tipo: 'CONTEXTO_INICIAL', mercados: { NAS100: [vela, vela], BTCUSDT: [vela] } }), REGLAS);
    expect(desparejo.velas).toEqual({});
    expect(desparejo.contexto.estado).toBe('inconsistente');
    expect(desparejo.avisos.join(' ')).toContain('Contexto inicial no graficado');
    const sinHora = construirModelo(lineas({ tipo: 'CONTEXTO_INICIAL', mercados: { NAS100: [vela] } }), REGLAS);
    expect(sinHora.velas).toEqual({});
    const invalida = construirModelo(lineas(COMIENZO,
      { tipo: 'CONTEXTO_INICIAL', mercados: { NAS100: [vela, ['100', '99', '101', '100']] } }), REGLAS);
    expect(invalida.contexto.estado).toBe('inconsistente');
  });

  it('tolera eventos desconocidos y campos ausentes', () => {
    const m = construirModelo(lineas(COMIENZO, { tipo: 'TELEMETRIA_FUTURA', x: 1 }, { sin_tipo: true },
      { tipo: 'DECISION' }, { tipo: 'MARCAS', utc: 'ayer', precios: 7 }, { tipo: 'SALIDA' }), REGLAS);
    expect(m.desconocidos).toBe(2);
    expect(m.cronologia[1]).toMatchObject({ categoria: 'desconocido', titulo: 'Evento desconocido «TELEMETRIA_FUTURA»' });
    expect(m.decisiones[0]).toMatchObject({ accion: null, mercado: null, fundamento: null, t: null });
    expect(m.operaciones[0]).toMatchObject({ entrada: null, mercado: null });
    expect(m.avisos.length).toBeGreaterThan(0);
  });

  it('una comprobación DATOS_OK solo trae un resumen', () => {
    const m = construirModelo(lineas({ tipo: 'RESUMEN', estado: 'DATOS_OK', hasta_utc: T, mercados: ['NAS100', 'SP500'], consultas: 0 }), REGLAS);
    expect(m.tipo).toBe('comprobacion');
    expect(m.mercados).toEqual(['NAS100', 'SP500']);
    expect(m.indicadores).toMatchObject({ equity: null, saldo: null, margenPiso: null, nivel: null });
    expect(m.consultas).toMatchObject({ valor: 0, maximas: null });
    expect(m.velas).toEqual({});
  });

  it('una sesión finalizada puede tener una posición pendiente', () => {
    const m = construirModelo(lineas(COMIENZO, decision('LONG', 'NAS100'), marcas(T), marcas(T1), entrada(T1),
      { tipo: 'RESUMEN', estado: 'FIN_DE_PRUEBA', nivel: 1, equity_usd: '5001.20', posicion_abierta: true, consultas: 6 }), REGLAS);
    expect(m.posicion).not.toBeNull();
    expect(m.resumen?.posicionAbierta).toBe(true);
    expect(m.indicadores.equity).toMatchObject({ valor: 5001.2, conPosicion: true, horaInferida: true });
    expect(m.avisos).toEqual([]);
  });

  it('sin reglas del motor no inventa margen ni meta', () => {
    const m = construirModelo(escenario('caso-real'), null);
    expect(m.indicadores).toMatchObject({ margenPiso: null, meta: null, progreso: null, premioObjetivo: null });
    expect(m.indicadores.equity?.valor).toBe(5000);
  });

  it('detecta agentes solo cuando el diario los identifica', () => {
    expect(construirModelo(escenario('piloto-completo'), REGLAS).agentes).toEqual([]);
    const m = construirModelo(lineas(COMIENZO, decision('ESPERAR', '', { agente: 'alfa' }),
      decision('ESPERAR', '', { agente: 'beta' })), REGLAS);
    expect(m.agentes).toEqual(['alfa', 'beta']);
    expect(m.cronologia[1].agente).toBe('alfa');
  });
});

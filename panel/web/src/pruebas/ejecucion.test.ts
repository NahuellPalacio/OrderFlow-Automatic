import { describe, expect, it } from 'vitest';
import {
  construirEjecucion, decisionExterna, estadoPosicionExterna, etiquetaModo, NOMBRE_ETAPA, type ModeloEjecucion,
} from '../ejecucion';
import { construirEscaner } from '../escaner';
import { construirModelo } from '../modelo';
import type { Evento, Linea } from '../tipos';
import { escenario, lineas, REGLAS } from './util';

function armar(l: Linea[]) {
  const modelo = construirModelo(l, REGLAS);
  return { modelo, ej: construirEjecucion(l, modelo) };
}

function exigir(ej: ModeloEjecucion | null): ModeloEjecucion {
  if (!ej) throw new Error('Se esperaba un modelo de ejecución');
  return ej;
}

const clases = (ej: ModeloEjecucion, i: number): string[] => ej.operaciones[i].etapas.map((e) => e.clase);

describe('sesión externa en Sandbox: de la propuesta al cierre confirmado', () => {
  const { modelo, ej: crudo } = armar(escenario('ejecucion-sandbox'));
  const ej = exigir(crudo);

  it('reconoce el modo, la cuenta enmascarada y el último estado', () => {
    expect(ej.modo).toBe('SANDBOX');
    expect(ej.cuenta).toBe('····0001');
    expect(etiquetaModo(ej.modo)).toBe('SANDBOX · CUENTA DE PRUEBA');
    expect(ej.sesion?.limites).toEqual({ riesgo: '10', nocional: '2500', perdidaDiaria: '30', reserva: '25', racha: 3 });
    expect(ej.estado?.alTerminar).toBe(true);
    expect(ej.estado?.causas).toEqual(['PAUSA_OPERADOR']);
    expect(ej.bloqueos.map((b) => [b.causa, b.persistente])).toEqual([['PAUSA_OPERADOR', true]]);
    expect(ej.estado?.posicion).toBeNull();
    expect(ej.estado?.nivel).toBe(1);
    expect(ej.estado?.meta).toBe('5250');
  });

  it('separa la cuenta de prueba de la referencia Ascent', () => {
    expect(ej.estado?.cuentaPrueba?.saldoInicial).toBe('100000');
    expect(Number(ej.estado?.cuentaPrueba?.equity)).toBeGreaterThan(99000);
    expect(Number(ej.estado?.equity)).toBeLessThan(5001);
    expect(Number(ej.estado?.margenPiso)).toBeLessThan(251);
    expect(ej.referencia?.puntoPartida).toBe('100000');
  });

  it('diferencia cada etapa de la operación y no confunde aceptación con ejecución', () => {
    expect(ej.operaciones).toHaveLength(2);
    expect(clases(ej, 0)).toEqual([
      'propuesta', 'envio', 'aceptacion', 'fill_total', 'proteccion_confirmada',
      'cierre_enviado', 'cierre_aceptado', 'cierre_fill', 'cierre_confirmado',
    ]);
    const op = ej.operaciones[0];
    expect(op.resultado).toBe('cerrada');
    const aceptacion = op.etapas.find((e) => e.clase === 'aceptacion');
    expect(aceptacion?.detalle).toContain('aceptación no es ejecución');
    expect(op.etapas.find((e) => e.clase === 'propuesta')?.detalle).toContain('una propuesta no es una orden');
    expect(new Set(op.etapas.map((e) => NOMBRE_ETAPA[e.clase])).size).toBe(op.etapas.length);
    expect(op.proteccion?.completa).toBe(true);
    expect(op.proteccion?.sl).toMatchObject({ precio: '99500', cantidad: '0.01297', completa: true });
    expect(op.cierre).toMatchObject({ confirmado: true, motivo: 'MODELO', pnlNeto: '-1.0376' });
    expect(op.entrada).toMatchObject({ precio: '100010', cantidad: '0.01297' });
    expect(op.envio).toMatchObject({ stop: '99500', objetivo: '101000', precioEsperado: '100000' });
  });

  it('vincula por identificadores: propuesta_id con la DECISION e intencion_id con el resto', () => {
    const op = ej.operaciones[0];
    const decision = modelo.decisiones[0];
    expect(decision.propuestaId).toBeTruthy();
    expect(op.propuestaId).toBe(decision.propuestaId);
    expect(op.decision).toBe(decision.id);
    expect(op.intencionId).toMatch(/^int-/);
    expect(op.clientOrderId).toMatch(/^al-[0-9a-f]+$/);
    expect(op.orderId).toBe('ord-0001');
    for (const etapa of op.etapas) expect(ej.porLinea.get(etapa.linea)).toBe(op.id);
    // En la cronología la propuesta y el veto abren la decisión que tiene el mismo identificador.
    const propuesta = modelo.cronologia.find((c) => c.tipo === 'EJ_PROPUESTA');
    expect(propuesta?.decision).toBe(decision.id);
    const veto = modelo.cronologia.find((c) => c.tipo === 'EJ_VETO');
    expect(veto?.decision).toBe(modelo.decisiones[2].id);
  });

  it('un veto queda como veto, con su motivo, y sin envío', () => {
    const op = ej.operaciones[1];
    expect(clases(ej, 1)).toEqual(['propuesta', 'veto']);
    expect(op.resultado).toBe('vetada');
    expect(op.veto?.motivo).toBe('entradas bloqueadas: PAUSA_OPERADOR');
    expect(op.envio).toBeNull();
    expect(op.entrada).toBeNull();
    expect(op.intencionId).toBeNull();
  });

  it('explica cada decisión con lo que informó la plataforma', () => {
    const [entrada, cerrar, vetada] = [0, 1, 2].map((i) => decisionExterna(ej, modelo, i));
    expect(entrada).toMatchObject({ etiqueta: 'Cierre confirmado', operacion: 0 });
    expect(cerrar).toMatchObject({ etiqueta: 'Cierre confirmado', tono: 'positivo', operacion: 0 });
    expect(cerrar?.explicacion).toContain('pedido por el modelo');
    expect(vetada).toMatchObject({ etiqueta: 'Vetada antes de enviar', tono: 'alerta', operacion: 1 });
    expect(vetada?.explicacion).toContain('PAUSA_OPERADOR');
  });

  it('suma solo cierres confirmados y con el PnL neto informado', () => {
    expect(ej.cerradas.map((o) => o.id)).toEqual([0]);
    expect(ej.pnlNeto).toBeCloseTo(-1.0376, 6);
    expect(estadoPosicionExterna(ej).titulo).toBe('Sin posición gestionada');
  });

  it('los eventos EJ_ no cuentan como desconocidos y tienen título y categoría', () => {
    expect(modelo.desconocidos).toBe(0);
    expect(modelo.avisos.join(' ')).not.toContain('desconocido');
    const propios = modelo.cronologia.filter((c) => c.tipo.startsWith('EJ_'));
    expect(propios.length).toBe(ej.eventos);
    expect(propios.every((c) => c.categoria !== 'desconocido' && c.titulo !== c.tipo && !c.titulo.includes('desconocido'))).toBe(true);
    const categoria = (tipo: string) => modelo.cronologia.find((c) => c.tipo === tipo)?.categoria;
    expect([categoria('EJ_PROPUESTA'), categoria('EJ_VETO'), categoria('EJ_ENVIO'), categoria('EJ_CIERRE'),
      categoria('EJ_ESTADO'), categoria('EJ_OPERADOR')]).toEqual(['decision', 'rechazo', 'ejecucion', 'ejecucion', 'estado', 'sistema']);
    expect(modelo.cronologia.find((c) => c.tipo === 'EJ_ACEPTACION')?.titulo).toBe('Aceptación · sin ejecución');
  });

  it('no genera operaciones simuladas para una sesión externa', () => {
    expect(modelo.comienzo?.soloSimulacion).toBe(false);
    expect(modelo.operaciones).toEqual([]);
    expect(modelo.posicion).toBeNull();
  });
});

describe('vínculo por identificador y nunca por cercanía', () => {
  const ev = (tipo: string, utc: string, extra: Evento): Evento => ({ tipo, utc, v: 1, modo: 'SANDBOX', cuenta: '····0001', ...extra });

  it('dos operaciones intercaladas no se mezclan', () => {
    const { ej: crudo } = armar(lineas(
      ev('EJ_PROPUESTA', '2027-01-01T12:00:00Z', { propuesta_id: 'prop-a', mercado: 'BTCUSDT', accion: 'LONG', stop_pb: 50, objetivo_pb: 100 }),
      ev('EJ_PROPUESTA', '2027-01-01T12:00:00Z', { propuesta_id: 'prop-b', mercado: 'NAS100', accion: 'SHORT', stop_pb: 40, objetivo_pb: 90 }),
      ev('EJ_ENVIO', '2027-01-01T12:01:00Z', { operacion: 'ENTRADA', propuesta_id: 'prop-b', intencion_id: 'int-b', client_order_id: 'al-b', lado: 'sell' }),
      ev('EJ_VETO', '2027-01-01T12:01:00Z', { propuesta_id: 'prop-a', motivo: 'ya existe una posición', etapa: 'local' }),
      ev('EJ_ACEPTACION', '2027-01-01T12:01:00Z', { intencion_id: 'int-b', order_id: 'ord-b', estado_plataforma: 'pending' }),
      ev('EJ_ACEPTACION', '2027-01-01T12:01:00Z', { intencion_id: 'int-desconocida', order_id: 'ord-z', estado_plataforma: 'pending' }),
      ev('EJ_ESTADO', '2027-01-01T12:01:00Z', { estado: 'ARMADO', causas: [] }),
    ));
    const ej = exigir(crudo);
    expect(ej.operaciones.map((o) => [o.propuestaId, o.intencionId, o.resultado])).toEqual([
      ['prop-a', null, 'vetada'], ['prop-b', 'int-b', 'aceptada'], [null, 'int-desconocida', 'aceptada'],
    ]);
    expect(clases(ej, 0)).toEqual(['propuesta', 'veto']);
    expect(clases(ej, 1)).toEqual(['propuesta', 'envio', 'aceptacion']);
    expect(clases(ej, 2)).toEqual(['aceptacion']);       // identificador desconocido: no se pega a la más cercana
    expect(ej.operaciones[1].orderId).toBe('ord-b');
  });

  it('el mismo fill total informado dos veces es una sola etapa', () => {
    const base = { intencion_id: 'int-a', papel: 'ENTRADA', mercado: 'BTCUSDT', cantidad: '0.01', precio: '100', acumulado: '0.01', pedida: '0.01' };
    const { ej: crudo } = armar(lineas(
      ev('EJ_PROPUESTA', '2027-01-01T12:00:00Z', { propuesta_id: 'prop-a', mercado: 'BTCUSDT', accion: 'LONG' }),
      ev('EJ_ENVIO', '2027-01-01T12:01:00Z', { operacion: 'ENTRADA', propuesta_id: 'prop-a', intencion_id: 'int-a', client_order_id: 'al-a' }),
      ev('EJ_FILL_PARCIAL', '2027-01-01T12:01:00Z', { ...base, fill_id: 'f1', cantidad: '0.004', acumulado: '0.004' }),
      ev('EJ_FILL_TOTAL', '2027-01-01T12:01:01Z', { ...base, origen: 'plataforma' }),
      ev('EJ_FILL_TOTAL', '2027-01-01T12:01:01Z', { ...base, fill_id: 'f2', origen: 'rest' }),
    ));
    const ej = exigir(crudo);
    expect(clases(ej, 0)).toEqual(['propuesta', 'envio', 'fill_parcial', 'fill_total']);
    expect(ej.operaciones[0].resultado).toBe('llena');
    expect(ej.operaciones[0].fills.filter((f) => f.total).map((f) => f.fillId)).toEqual(['f2']);
  });

  it('una respuesta incierta y su recuperación son etapas propias', () => {
    const { ej: crudo } = armar(lineas(
      ev('EJ_PROPUESTA', '2027-01-01T12:00:00Z', { propuesta_id: 'prop-a', mercado: 'BTCUSDT', accion: 'LONG' }),
      ev('EJ_ENVIO', '2027-01-01T12:01:00Z', { operacion: 'ENTRADA', propuesta_id: 'prop-a', intencion_id: 'int-a', client_order_id: 'al-a' }),
      ev('EJ_INCIERTA', '2027-01-01T12:01:15Z', { propuesta_id: 'prop-a', intencion_id: 'int-a', client_order_id: 'al-a', motivo: 'Tiempo de espera agotado' }),
      ev('EJ_RECUPERADA', '2027-01-01T12:01:20Z', { propuesta_id: 'prop-a', intencion_id: 'int-a', order_id: 'ord-9' }),
    ));
    const ej = exigir(crudo);
    expect(clases(ej, 0)).toEqual(['propuesta', 'envio', 'incierta', 'recuperada']);
    expect(ej.operaciones[0]).toMatchObject({ resultado: 'aceptada', orderId: 'ord-9' });
  });
});

describe('incidente de protección y cierre sin confirmar', () => {
  const { ej: crudo } = armar(escenario('ejecucion-incidente'));
  const ej = exigir(crudo);

  it('muestra la protección faltante, la emergencia y el restablecimiento como etapas distintas', () => {
    expect(clases(ej, 0)).toEqual([
      'propuesta', 'envio', 'aceptacion', 'fill_total', 'proteccion_faltante', 'emergencia',
      'proteccion_restablecida', 'cierre_enviado', 'cierre_sin_confirmar',
    ]);
    expect(ej.operaciones[0].resultado).toBe('cierre_sin_confirmar');
    expect(ej.operaciones[0].cierre?.confirmado).toBe(false);
    expect(ej.cerradas).toEqual([]);
    expect(ej.pnlNeto).toBe(0);
  });

  it('deja la alerta «Cierre sin confirmar», los incidentes y los bloqueos del operador', () => {
    const alerta = ej.avisos.find((a) => a.clase === 'cierre_sin_confirmar');
    expect(alerta).toMatchObject({ titulo: 'Cierre sin confirmar', tono: 'negativo' });
    expect(alerta?.texto).toContain('Cierre sin confirmar');
    expect(ej.avisos.filter((a) => a.clase === 'cierre_sin_confirmar')).toHaveLength(1);
    expect(ej.avisos.some((a) => a.clase === 'pendiente')).toBe(true);
    expect(ej.estado?.incidentes).toEqual(['CIERRE_SIN_CONFIRMAR']);
    expect(ej.bloqueos.map((b) => b.causa).sort()).toEqual(['CIERRE_SIN_CONFIRMAR', 'CIERRE_Y_BLOQUEO', 'INCIDENTE_PROTECCION']);
    expect(ej.bloqueos.every((b) => b.persistente === true)).toBe(true);
  });

  it('conserva la posición conciliada y su cobertura mientras hay exposición', () => {
    expect(ej.estado?.posicion).toMatchObject({ mercado: 'BTCUSDT', lado: 'LONG', cantidad: '0.01297', conciliada: true });
    expect(ej.estado?.cobertura).toMatchObject({ completa: true });
    expect(ej.estado?.cobertura?.tp).toMatchObject({ precio: '101000', completa: true });
    expect(estadoPosicionExterna(ej)).toMatchObject({ titulo: 'LONG BTCUSDT', breve: 'SL/TP confirmados' });
  });
});

describe('meta del nivel 4 en Live', () => {
  const { ej: crudo } = armar(escenario('ejecucion-meta-nivel-4'));
  const ej = exigir(crudo);

  it('avisa al titular que la decisión de cobro es suya', () => {
    expect(etiquetaModo(ej.modo)).toBe('LIVE');
    const aviso = ej.avisos.find((a) => a.clase === 'meta_nivel_4');
    expect(aviso?.titulo).toBe('Meta del nivel 4 alcanzada');
    expect(aviso?.texto).toContain('decisión de cobro');
    expect(aviso?.texto).toContain('AscentLab no la toma');
    expect(ej.estado?.causas).toContain('META_ALCANZADA');
    expect(ej.estado?.cuentaPrueba).toBeNull();
    expect(ej.operaciones).toEqual([]);
  });

  it('nombra cada modo sin llamarlo simulación', () => {
    expect(etiquetaModo('LIVE_READ_ONLY')).toBe('LIVE · SOLO LECTURA');
    expect(etiquetaModo(null)).toBe('EJECUCIÓN EXTERNA');
  });
});

describe('diarios anteriores y convivencia con el escáner', () => {
  it('un diario sin ejecución externa no tiene modelo de ejecución', () => {
    for (const nombre of ['caso-real', 'piloto-completo', 'piloto-interrumpido', 'piloto-nivel', 'replay-niveles', 'escaner-piloto']) {
      const { modelo, ej } = armar(escenario(nombre));
      expect(ej, nombre).toBeNull();
      expect(modelo.decisiones.every((d) => d.propuestaId === null), nombre).toBe(true);
      expect(modelo.cronologia.some((c) => c.categoria === 'estado'), nombre).toBe(false);
    }
  });

  it('el caso real de v0.3 se interpreta igual que antes', () => {
    const { modelo } = armar(escenario('caso-real'));
    expect(modelo.cronologia.map((c) => [c.tipo, c.categoria])).toEqual([
      ['COMIENZO', 'sistema'], ['DECISION', 'decision'], ['RESUMEN', 'sistema'],
    ]);
    expect(modelo.decisiones[0].estado).toBe('solo_lectura');
    expect(modelo.desconocidos).toBe(0);
    expect(modelo.avisos).toEqual([]);
  });

  it('un tipo que no es EJ_ sigue contando como desconocido', () => {
    const { modelo, ej } = armar(lineas({ tipo: 'ALGO_NUEVO', utc: '2027-01-01T12:00:00Z' }));
    expect(modelo.desconocidos).toBe(1);
    expect(ej).toBeNull();
  });

  it('escáner y ejecución conviven en el mismo diario', () => {
    const escaner = escenario('escaner-solo-lectura');
    const ejecucion = escenario('ejecucion-meta-nivel-4').map((l, i) => ({ linea: escaner.length + i + 1, evento: l.evento }));
    const juntos = [...escaner, ...ejecucion];
    const modelo = construirModelo(juntos, REGLAS);
    expect(construirEscaner(juntos, modelo).registrado).toBe(true);
    expect(construirEjecucion(juntos, modelo)?.avisos.some((a) => a.clase === 'meta_nivel_4')).toBe(true);
    expect(modelo.desconocidos).toBe(0);
  });
});

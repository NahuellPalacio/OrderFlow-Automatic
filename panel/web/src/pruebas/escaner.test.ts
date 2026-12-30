import { describe, expect, it } from 'vitest';
import { aplicar, compactar, estadoInicial, RANKINGS_COMPLETOS } from '../almacen';
import { construirEscaner, vistaFilas, type Filtro } from '../escaner';
import { construirModelo, ETIQUETA_ESTADO, etiquetaEstado } from '../modelo';
import type { Linea } from '../tipos';
import { escenario, REGLAS, respuesta } from './util';

const TODO: Filtro = { buscar: '', estado: 'todos', clase: '', marca: 'todas' };
const piloto = escenario('escaner-piloto');

function armar(lineas: Linea[]) {
  const modelo = construirModelo(lineas, REGLAS);
  return { modelo, escaner: construirEscaner(lineas, modelo) };
}

describe('ranking del escáner', () => {
  const { modelo, escaner: e } = armar(piloto);

  it('lee el último corte tal como lo escribió el escáner', () => {
    expect(e.registrado).toBe(true);
    expect(e.formula).toBe('escaner-2');
    expect(e.cortes).toBe(91);
    expect(e.ranking?.aptos).toBe(5);
    const aptos = e.filas.filter((f) => f.grupo === 'apto');
    expect(aptos.map((f) => f.puesto)).toEqual([1, 2, 3, 4, 5]);
    expect(aptos.map((f) => f.simbolo)).toEqual(e.ranking?.top);
    expect(aptos[0]).toMatchObject({ simbolo: 'SP500', puntaje: 75, clase: 'indice', top5: true });
    expect(e.conteo).toEqual({ publicados: 13, aptos: 5, excluidos: 4, liviana: 0, catalogo: 4 });
  });

  it('muestra el motivo concreto de cada exclusión', () => {
    const motivo = Object.fromEntries(e.filas.filter((f) => f.grupo !== 'apto').map((f) => [f.simbolo, f.motivo]));
    expect(motivo.BNB).toContain('libro vencido');
    expect(motivo.SIM001).toContain('mercado cerrado');
    expect(motivo.SIM002).toBe('sin profundidad para el nocional de referencia');
    expect(motivo.SOL).toContain('hueco en las velas');
    expect(motivo.XAU).toBe('clase no habilitada: sesión y fricción sin verificar');
    expect(motivo.EUR).toBe('clase sin verificar: el catálogo no la publica');
    expect(e.filas.find((f) => f.simbolo === 'EUR')).toMatchObject({ grupo: 'catalogo', clase: null, puesto: null, puntaje: null });
    expect(e.instrumentos.get('NAS100')).toMatchObject({ id: 'composite|XYZ100', codigo: 'XYZ100', clase: 'indice' });
  });

  it('conserva el conjunto exacto que vio Codex en cada consulta', () => {
    expect(e.consultas).toHaveLength(6);
    const listas = e.consultas.map((c) => c.enviados.map((x) => x.simbolo));
    expect(listas[0]).toEqual(['SOL', 'SP500', 'XRP', 'NAS100', 'SIM001']);
    expect(listas[1]).toEqual(['NAS100']);                 // con posición abierta, solo su instrumento
    expect(listas[4]).toEqual(['SOL', 'SP500', 'XRP', 'NAS100', 'ETH']);
    expect(new Set(listas.map((l) => l.join())).size).toBeGreaterThan(3);
    for (const c of e.consultas) {
      expect(c.decision?.consulta).toBe(c.consulta);
      expect(c.decision?.enviados).toEqual(c.enviados.map((x) => x.simbolo));
    }
    expect(e.consultas[1]).toMatchObject({ conPosicion: true });
    expect(e.consultas[1].top).toContain('SOL');           // el ranking siguió como referencia
    expect(e.consultas[0].enviados[0]).toMatchObject({ puesto: 1, simbolo: 'SOL' });
    expect(e.consultas[1].enviados[0]).toMatchObject({ puesto: 4, simbolo: 'NAS100' });   // sigue vigilado aunque baje
  });

  it('distingue el top actual de lo enviado y de lo elegido', () => {
    expect(e.ultimaConsulta?.enviados.map((x) => x.simbolo)).toEqual(['SP500', 'XRP', 'NAS100', 'ETH', 'BTC']);
    expect(e.ranking?.top).toEqual(['SP500', 'XRP', 'NAS100', 'ETH', 'BTC']);
    expect(e.diferencia).toEqual({ entraron: [], salieron: [], ordenDistinto: false, soloPosicion: false });
    const nas = e.filas.find((f) => f.simbolo === 'NAS100');
    expect(nas).toMatchObject({ top5: true, enviado: true, elegido: true, posicion: false });
    // Cuatro cortes después de la consulta 5 el ranking ya era otro: se ve la diferencia.
    const quinta = piloto.findIndex((l) => l.evento.tipo === 'DECISION' && l.evento.consulta === 5);
    const corte = piloto.findIndex((l, i) => i > quinta && l.evento.tipo === 'RANKING' && !(l.evento.top as string[]).includes('SOL'));
    const despues = armar(piloto.slice(0, corte + 1)).escaner;
    expect(despues.diferencia).toMatchObject({ salieron: ['SOL'], ordenDistinto: true, soloPosicion: false });
    expect(despues.diferencia?.entraron).toHaveLength(1);
    expect(despues.ultimaConsulta?.enviados.map((x) => x.simbolo)).toEqual(['SOL', 'SP500', 'XRP', 'NAS100', 'ETH']);
    expect(despues.filas.find((f) => f.simbolo === 'SOL')).toMatchObject({ grupo: 'excluido', enviado: true, elegido: true, top5: false });
    expect(e.filas.find((f) => f.simbolo === 'SP500')).toMatchObject({ top5: true, enviado: true, elegido: false });
    expect(e.filas.find((f) => f.simbolo === 'SOL')).toMatchObject({ top5: false, enviado: false });
  });

  it('enlaza cada propuesta con lo que hizo el simulador', () => {
    const estados = modelo.decisiones.map((d) => [d.accion, d.mercado, d.estado]);
    expect(estados).toEqual([
      ['LONG', 'NAS100', 'entrada'], ['ESPERAR', null, 'espera'], ['CERRAR', null, 'cierre'],
      ['ESPERAR', null, 'espera'], ['SHORT', 'SOL', 'vetada'], ['LONG', 'NAS100', 'descartada'],
    ]);
    expect(modelo.decisiones[4].motivo).toContain('dejó de ser apto antes de aplicar');
    expect(modelo.decisiones[4].origenVeto).toBe('escaner');
    expect(etiquetaEstado(modelo.decisiones[4])).toBe('Vetada por el escáner');
    expect(modelo.cronologia.find((c) => c.tipo === 'VETO')?.titulo).toBe('Veto del escáner');
    expect(modelo.operaciones).toHaveLength(1);
    expect(modelo.operaciones[0]).toMatchObject({ mercado: 'NAS100', lado: 'LONG', decisionEntrada: 0, decisionCierre: 2 });
    expect(modelo.operaciones[0].swaps).toHaveLength(1);
    expect(modelo.posicion).toBeNull();
    expect(modelo.desconocidos).toBe(0);
    expect(modelo.avisos).toEqual([]);
    expect(modelo.comienzo?.modo).toBe('escaner');
    expect(ETIQUETA_ESTADO[modelo.decisiones[5].estado]).toBe('Descartada');
  });

  it('dibuja velas solo de lo registrado, con las ventanas ubicadas en su hora', () => {
    expect(modelo.contexto.estado).toBe('reconstruido');
    const xrp = modelo.velas.XRP;
    expect(xrp.every((v, i) => i === 0 || v.t === xrp[i - 1].t + 60)).toBe(true);
    expect(xrp).toHaveLength(120);
    expect(modelo.velas.XAU).toBeUndefined();              // fuera por catálogo: sin datos
    expect(new Set(modelo.velas.ETH.map((v) => v.origen))).toEqual(new Set(['contexto', 'marcas']));
  });

  it('estima la próxima consulta solo mientras la sesión sigue', () => {
    expect(e.proxima).toEqual({ t: null, restantes: 0, texto: 'Sesión finalizada' });
    const corte = piloto.findIndex((l) => l.evento.tipo === 'CONSULTA' && l.evento.consulta === 3);
    const enCurso = armar(piloto.slice(0, corte + 2)).escaner;
    const inicio = armar(piloto).modelo.comienzo?.t as number;
    expect(enCurso.proxima).toMatchObject({ t: inicio + 3 * 900, restantes: 3, texto: 'Estimada' });
    expect(enCurso.consultas).toHaveLength(3);
  });

  it('con posición abierta la fija y avisa que la consulta llevó solo su instrumento', () => {
    const hasta = piloto.findIndex((l) => l.evento.tipo === 'DECISION' && l.evento.consulta === 2);
    const { modelo: m, escaner: x } = armar(piloto.slice(0, hasta + 1));
    expect(m.posicion?.mercado).toBe('NAS100');
    expect(x.diferencia).toMatchObject({ soloPosicion: true });
    const fijada = x.filas.find((f) => f.posicion);
    expect(fijada).toMatchObject({ simbolo: 'NAS100', enviado: true, elegido: false, puesto: 4 });
    const filtrada = vistaFilas(x.filas, { ...TODO, buscar: 'SP5' }, 'puesto', false);
    expect(filtrada.map((f) => f.simbolo)).toEqual(['NAS100', 'SP500']);   // la posición no se pierde al filtrar
    expect(vistaFilas(x.filas, { ...TODO, estado: 'excluidos', clase: 'accion' }, 'puntaje', true).map((f) => f.simbolo)).toEqual(['NAS100', 'NVDA']);
  });
});

describe('vista de la tabla', () => {
  const { escaner: e } = armar(piloto);

  it('buscar, ordenar y filtrar no cambia el puesto del escáner', () => {
    const porCosto = vistaFilas(e.filas, TODO, 'costoPb', false);
    expect(porCosto[0].simbolo).toBe('NAS100');
    expect(porCosto.find((f) => f.simbolo === 'NAS100')?.puesto).toBe(3);
    expect(e.filas.filter((f) => f.grupo === 'apto').map((f) => f.simbolo)).toEqual(e.ranking?.top);
    const sinDato = vistaFilas(e.filas, TODO, 'puntaje', true);
    expect(sinDato[0].puntaje).toBe(75);
    expect(sinDato[sinDato.length - 1].puntaje).toBeNull();                 // sin dato siempre al final
    expect(vistaFilas(e.filas, { ...TODO, estado: 'aptos' }, 'puesto', false)).toHaveLength(5);
    expect(vistaFilas(e.filas, { ...TODO, estado: 'excluidos' }, 'puesto', false)).toHaveLength(8);
    expect(vistaFilas(e.filas, { ...TODO, marca: 'enviados' }, 'simbolo', false).map((f) => f.simbolo)).toEqual(['BTC', 'ETH', 'NAS100', 'SP500', 'XRP']);
    expect(vistaFilas(e.filas, { ...TODO, clase: 'indice' }, 'puesto', false).map((f) => f.simbolo)).toEqual(['SP500', 'NAS100']);
    expect(vistaFilas(e.filas, { ...TODO, buscar: 'zzz' }, 'puesto', false)).toEqual([]);
  });
});

describe('diarios sin escáner o incompletos', () => {
  it('una sesión anterior queda como ranking no registrado', () => {
    for (const nombre of ['caso-real', 'piloto-completo', 'replay-niveles']) {
      const { modelo, escaner } = armar(escenario(nombre));
      expect(escaner.registrado).toBe(false);
      expect(escaner.filas).toEqual([]);
      expect(escaner.ranking).toBeNull();
      expect(escaner.consultas).toEqual([]);
      expect(modelo.decisiones.every((d) => d.consulta === null && d.enviados === null)).toBe(true);
    }
  });

  it('una decisión de solo lectura nunca figura como entrada', () => {
    const { modelo, escaner } = armar(escenario('escaner-solo-lectura'));
    const d = modelo.decisiones[0];
    expect(d).toMatchObject({ accion: 'SHORT', soloLectura: true, estado: 'solo_lectura', operacion: null });
    expect(modelo.operaciones).toEqual([]);
    expect(modelo.posicion).toBeNull();
    expect(escaner.consultas[0].enviados).toHaveLength(5);
    expect(escaner.filas.find((f) => f.elegido)?.simbolo).toBe(d.mercado);
    expect(escaner.filas.some((f) => f.posicion)).toBe(false);
    expect(modelo.resumen?.estado).toBe('IA_VERIFICADA');
  });

  it('sin candidatos registra la abstención y ninguna consulta', () => {
    const { modelo, escaner } = armar(escenario('escaner-sin-candidatos'));
    expect(escaner.consultas).toEqual([]);
    expect(escaner.abstenciones[0].motivo).toContain('sin candidatos aptos');
    expect(escaner.conteo.aptos).toBe(0);
    expect(modelo.decisiones).toEqual([]);
    expect(modelo.resumen?.estado).toBe('ESCANER_SIN_CANDIDATOS');
    expect(modelo.consultas).toMatchObject({ valor: 0, maximas: 1 });
  });

  it('con el diario a medio escribir muestra lo que hay sin inventar', () => {
    const { escaner } = armar(piloto.slice(0, 3));           // COMIENZO, ESCANER y CONTEXTO_INICIAL
    expect(escaner.registrado).toBe(true);
    expect(escaner.ranking).toBeNull();
    expect(escaner.filas.map((f) => f.grupo)).toEqual(['catalogo', 'catalogo', 'catalogo', 'catalogo']);
    expect(escaner.proxima).toMatchObject({ restantes: 6, texto: 'Estimada' });
    const roto = armar([...piloto.slice(0, 5), { linea: 6, evento: { tipo: 'RANKING', filas: 'x', top: 7 } },
      { linea: 7, evento: { tipo: 'CONSULTA', enviados: [1, { sin: 'simbolo' }] } }]).escaner;
    expect(roto.filas.length).toBeGreaterThan(0);
    expect(roto.consultas).toEqual([]);
  });
});

describe('memoria de una sesión larga', () => {
  it('suelta las filas de los rankings viejos y conserva lo que vio Codex', () => {
    let estado = estadoInicial('real', 's1');
    for (let i = 0; i < piloto.length; i += 9) estado = aplicar(estado, respuesta('s1', piloto.slice(i, i + 9)));
    const rankings = estado.lineas.filter((l) => l.evento.tipo === 'RANKING');
    expect(rankings).toHaveLength(91);
    expect(rankings.filter((l) => Array.isArray(l.evento.filas))).toHaveLength(RANKINGS_COMPLETOS);
    expect(rankings.slice(-RANKINGS_COMPLETOS).every((l) => Array.isArray(l.evento.filas))).toBe(true);
    expect(rankings[0].evento).toMatchObject({ filas: null, compactado: true, aptos: 8 });
    expect(Array.isArray(piloto.find((l) => l.evento.tipo === 'RANKING')?.evento.filas)).toBe(true);   // el original no se toca
    const directo = armar(piloto);
    const porPartes = armar(estado.lineas);
    expect(porPartes.escaner.filas).toEqual(directo.escaner.filas);
    expect(porPartes.escaner.consultas.map((c) => c.enviados)).toEqual(directo.escaner.consultas.map((c) => c.enviados));
    expect(porPartes.modelo.decisiones).toEqual(directo.modelo.decisiones);
    expect(compactar(estado.lineas)).toBe(estado.lineas);     // ya compactado: no copia de nuevo
  });

  it('aísla las sesiones aunque las dos tengan escáner', () => {
    const otra = escenario('escaner-solo-lectura');
    let a = aplicar(estadoInicial('real', 'a'), respuesta('a', piloto));
    const b = aplicar(estadoInicial('real', 'b'), respuesta('b', otra));
    a = aplicar(a, respuesta('b', otra));                     // respuesta ajena: se ignora
    expect(armar(a.lineas).escaner.consultas).toHaveLength(6);
    expect(armar(b.lineas).escaner.consultas).toHaveLength(1);
    expect(armar(b.lineas).escaner.conteo.publicados).toBe(8);
  });
});

// Lectura de los eventos del escáner automático. Solo muestra lo que el diario registró:
// el puesto, el puntaje y la lista enviada a Codex se toman tal cual, nunca se recalculan.
// Un diario sin estos eventos queda como «Ranking no registrado».

import { entero, numero, segundos, texto } from './formato';
import { ACCIONES_ENTRADA, type Decision, type ModeloSesion } from './modelo';
import type { Evento, Json, Linea } from './tipos';

export const COLUMNAS_BASE = [
  'simbolo', 'estado', 'motivo', 'etapa', 'puesto', 'puntaje', 'p_mov', 'p_liq', 'p_costo', 'mov_pb',
  'prof_usd', 'spread_pb', 'costo_pb', 'cruce_pb', 'marca', 'edad_libro_s',
];
const INTERVALO_S = 900;

export interface Instrumento {
  id: string | null;
  simbolo: string;
  proveedor: string | null;
  codigo: string | null;
  clase: string | null;
  categoria: string | null;
  comisionPb: number | null;
  swapDiarioPb: number | null;
  friccionPb: number | null;
  minimo: string | null;
  paso: string | null;
  nocionalMinimo: string | null;
  motivo: string | null;
}

/** apto: tiene puesto. excluido: evaluado con libro pero sin aptitud. liviana: sin libro. catalogo: fuera por catálogo. */
export type Grupo = 'apto' | 'excluido' | 'liviana' | 'catalogo';

export interface Fila {
  simbolo: string;
  clase: string | null;
  grupo: Grupo;
  estado: string;
  motivo: string | null;
  puesto: number | null;
  puntaje: number | null;
  pMov: number | null;
  pLiq: number | null;
  pCosto: number | null;
  movPb: number | null;
  profUsd: number | null;
  spreadPb: number | null;
  costoPb: number | null;
  crucePb: number | null;
  marca: string | null;
  edadLibroS: number | null;
  top5: boolean;
  enviado: boolean;
  elegido: boolean;
  posicion: boolean;
}

export interface Enviado {
  simbolo: string;
  puesto: number | null;
  puntaje: number | null;
  movPb: number | null;
  profUsd: number | null;
  spreadPb: number | null;
  costoPb: number | null;
  motorPb: number | null;
  marca: string | null;
}

export interface Consulta {
  linea: number;
  consulta: number;
  corte: string | null;
  t: number | null;
  conPosicion: boolean;
  /** Lista exacta que recibió Codex, en su orden, con los valores de ese corte. */
  enviados: Enviado[];
  /** Top del ranking en ese mismo corte. Difiere de `enviados` si había posición abierta. */
  top: string[];
  inicioS: number | null;
  decision: Decision | null;
  invalida: string | null;
}

export interface Cobertura {
  linea: number;
  publicados: number | null;
  aptosCatalogo: number | null;
  etapa1: number | null;
  etapa2: number | null;
  cupoLibros: number | null;
  historialPendiente: number | null;
  reconexiones: number | null;
  sinCobertura: Record<string, string>;
  sinHistorial: Record<string, string>;
}

export interface RankingActual {
  linea: number;
  corte: string | null;
  t: number | null;
  aptos: number | null;
  evaluados: number | null;
  top: string[];
  posicion: string | null;
  datosS: number | null;
  rankingMs: number | null;
}

export interface ModeloEscaner {
  registrado: boolean;
  formula: string | null;
  ajustes: Record<string, Json>;
  origenCatalogo: string | null;
  avisosCatalogo: string[];
  arranqueFrioS: number | null;
  instrumentos: Map<string, Instrumento>;
  ranking: RankingActual | null;
  cortes: number;
  filas: Fila[];
  cobertura: Cobertura | null;
  conteo: { publicados: number; aptos: number; excluidos: number; liviana: number; catalogo: number };
  consultas: Consulta[];
  ultimaConsulta: Consulta | null;
  abstenciones: { linea: number; corte: string | null; motivo: string | null }[];
  incidentes: { linea: number; utc: string | null; mercado: string | null; clase: string | null; detalle: string | null }[];
  /** Top 5 actual contra lo enviado en la última consulta. Null si no hay con qué comparar. */
  diferencia: { entraron: string[]; salieron: string[]; ordenDistinto: boolean; soloPosicion: boolean } | null;
  proxima: { t: number | null; restantes: number | null; texto: string };
}

function objeto(valor: Json | undefined): { [clave: string]: Json } | null {
  return valor !== null && typeof valor === 'object' && !Array.isArray(valor) ? valor : null;
}

function textos(valor: Json | undefined): string[] {
  return Array.isArray(valor) ? valor.filter((x): x is string => typeof x === 'string') : [];
}

function mapaTextos(valor: Json | undefined): Record<string, string> {
  const salida: Record<string, string> = {};
  for (const [k, v] of Object.entries(objeto(valor) ?? {})) if (typeof v === 'string') salida[k] = v;
  return salida;
}

function leerInstrumento(crudo: Json): Instrumento | null {
  const o = objeto(crudo);
  const simbolo = texto(o?.simbolo);
  if (!o || !simbolo) return null;
  return {
    id: texto(o.id), simbolo, proveedor: texto(o.proveedor), codigo: texto(o.codigo), clase: texto(o.clase),
    categoria: texto(o.categoria), comisionPb: numero(o.comision_pb), swapDiarioPb: numero(o.swap_diario_pb),
    friccionPb: numero(o.friccion_pb), minimo: texto(o.minimo), paso: texto(o.paso),
    nocionalMinimo: texto(o.nocional_minimo), motivo: texto(o.motivo),
  };
}

function leerEnviado(crudo: Json): Enviado | null {
  const o = objeto(crudo);
  const simbolo = texto(o?.simbolo);
  if (!o || !simbolo) return null;
  return {
    simbolo, puesto: entero(o.puesto), puntaje: numero(o.puntaje), movPb: numero(o.mov_pb),
    profUsd: numero(o.prof_usd), spreadPb: numero(o.spread_pb), costoPb: numero(o.costo_pb),
    motorPb: numero(o.motor_pb), marca: texto(o.marca),
  };
}

export function construirEscaner(lineas: readonly Linea[], modelo: ModeloSesion): ModeloEscaner {
  let escaner: Evento | null = null;
  let ultimoRanking: { linea: number; e: Evento } | null = null;
  let ultimaCobertura: { linea: number; e: Evento } | null = null;
  let cortes = 0;
  const consultas: Consulta[] = [];
  const abstenciones: ModeloEscaner['abstenciones'] = [];
  const incidentes: ModeloEscaner['incidentes'] = [];
  const invalidas = new Map<number, string>();

  for (const { linea, evento: e } of lineas) {
    switch (e.tipo) {
      case 'ESCANER':
        escaner ??= e;
        break;
      case 'RANKING':
        cortes++;
        // Las filas de cortes viejos pueden estar compactadas en memoria: vale el último completo.
        if (Array.isArray(e.filas)) ultimoRanking = { linea, e };
        break;
      case 'COBERTURA':
        ultimaCobertura = { linea, e };
        break;
      case 'CONSULTA': {
        const n = entero(e.consulta);
        if (n === null) break;
        consultas.push({
          linea, consulta: n, corte: texto(e.corte) ?? texto(e.utc), t: segundos(e.corte ?? e.utc),
          conPosicion: e.con_posicion === true,
          enviados: Array.isArray(e.enviados) ? e.enviados.map(leerEnviado).filter((x): x is Enviado => x !== null) : [],
          top: textos(e.top), inicioS: numero(e.inicio_s), decision: null, invalida: null,
        });
        break;
      }
      case 'ABSTENCION':
        abstenciones.push({ linea, corte: texto(e.corte) ?? texto(e.utc), motivo: texto(e.motivo) });
        break;
      case 'INCIDENTE':
        incidentes.push({ linea, utc: texto(e.utc), mercado: texto(e.mercado), clase: texto(e.clase), detalle: texto(e.detalle) });
        break;
      case 'DECISION_INVALIDA': {
        const n = entero(e.consulta);
        if (n !== null) invalidas.set(n, texto(e.motivo) ?? 'Respuesta inválida');
        break;
      }
      default:
    }
  }

  for (const c of consultas) {
    c.decision = modelo.decisiones.find((d) => d.consulta === c.consulta) ?? null;
    c.invalida = invalidas.get(c.consulta) ?? null;
  }
  const ultimaConsulta = consultas[consultas.length - 1] ?? null;
  const registrado = escaner !== null || cortes > 0;

  const instrumentos = new Map<string, Instrumento>();
  for (const crudo of Array.isArray(escaner?.instrumentos) ? escaner.instrumentos : []) {
    const i = leerInstrumento(crudo);
    if (i) instrumentos.set(i.simbolo, i);
  }
  const catalogo = objeto(escaner?.catalogo);

  // ── Filas de la tabla ────────────────────────────────────────────────────────────────
  const columnas = textos(escaner?.columnas);
  const indice = new Map((columnas.length ? columnas : COLUMNAS_BASE).map((c, i) => [c, i]));
  const enviados = new Set(ultimaConsulta?.enviados.map((x) => x.simbolo) ?? []);
  const d = ultimaConsulta?.decision ?? null;
  const elegido = d && d.accion !== null && ACCIONES_ENTRADA.has(d.accion) ? d.mercado : null;
  const posicion = modelo.posicion?.mercado ?? null;
  const filas: Fila[] = [];
  const vistos = new Set<string>();
  const top = textos(ultimoRanking?.e.top);
  const marcar = (simbolo: string) => ({
    top5: top.includes(simbolo), enviado: enviados.has(simbolo), elegido: elegido === simbolo, posicion: posicion === simbolo,
  });
  const vacia = { puesto: null, puntaje: null, pMov: null, pLiq: null, pCosto: null, movPb: null, profUsd: null,
    spreadPb: null, costoPb: null, crucePb: null, marca: null, edadLibroS: null };

  for (const fila of Array.isArray(ultimoRanking?.e.filas) ? ultimoRanking.e.filas : []) {
    if (!Array.isArray(fila)) continue;
    const en = (c: string): Json | undefined => fila[indice.get(c) ?? -1];
    const simbolo = texto(en('simbolo'));
    if (!simbolo || vistos.has(simbolo)) continue;
    vistos.add(simbolo);
    const estado = texto(en('estado')) ?? 'sin_dato';
    filas.push({
      simbolo, clase: instrumentos.get(simbolo)?.clase ?? null, estado, motivo: texto(en('motivo')),
      grupo: estado === 'apto' ? 'apto' : entero(en('etapa')) === 1 ? 'liviana' : 'excluido',
      puesto: entero(en('puesto')), puntaje: numero(en('puntaje')), pMov: numero(en('p_mov')),
      pLiq: numero(en('p_liq')), pCosto: numero(en('p_costo')), movPb: numero(en('mov_pb')),
      profUsd: numero(en('prof_usd')), spreadPb: numero(en('spread_pb')), costoPb: numero(en('costo_pb')),
      crucePb: numero(en('cruce_pb')), marca: texto(en('marca')), edadLibroS: numero(en('edad_libro_s')),
      ...marcar(simbolo),
    });
  }
  // Observación liviana: sin libro en esta rotación. Sale de la última cobertura escrita.
  for (const fila of Array.isArray(ultimaCobertura?.e.liviana) ? ultimaCobertura.e.liviana : []) {
    const simbolo = Array.isArray(fila) ? texto(fila[0]) : null;
    if (!Array.isArray(fila) || !simbolo || vistos.has(simbolo)) continue;
    vistos.add(simbolo);
    filas.push({
      ...vacia, simbolo, clase: instrumentos.get(simbolo)?.clase ?? null, grupo: 'liviana', estado: 'observacion_liviana',
      motivo: texto(fila[3]) ?? 'en observación liviana: sin libro en esta rotación',
      movPb: numero(fila[1]), marca: texto(fila[2]), ...marcar(simbolo),
    });
  }
  for (const i of instrumentos.values()) {
    if (vistos.has(i.simbolo) || !i.motivo) continue;
    vistos.add(i.simbolo);
    filas.push({ ...vacia, simbolo: i.simbolo, clase: i.clase, grupo: 'catalogo', estado: 'catalogo', motivo: i.motivo, ...marcar(i.simbolo) });
  }
  const orden: Record<Grupo, number> = { apto: 0, excluido: 1, liviana: 2, catalogo: 3 };
  filas.sort((a, b) => orden[a.grupo] - orden[b.grupo] || (a.puesto ?? 1e9) - (b.puesto ?? 1e9) || a.simbolo.localeCompare(b.simbolo));

  // ── Top actual contra lo enviado ─────────────────────────────────────────────────────
  let diferencia: ModeloEscaner['diferencia'] = null;
  if (ultimoRanking && ultimaConsulta) {
    const lista = ultimaConsulta.enviados.map((x) => x.simbolo);
    diferencia = {
      entraron: top.filter((s) => !lista.includes(s)), salieron: lista.filter((s) => !top.includes(s)),
      ordenDistinto: top.join('|') !== lista.join('|'), soloPosicion: ultimaConsulta.conPosicion,
    };
  }

  // ── Próxima consulta, estimada con el ciclo de 15 minutos ────────────────────────────
  const maximas = modelo.comienzo?.consultasMaximas ?? null;
  const ciclos = consultas.length + abstenciones.length;
  const terminada = modelo.resumen !== null || modelo.interrumpido !== null || modelo.finalMotor !== null;
  let proxima: ModeloEscaner['proxima'] = { t: null, restantes: null, texto: 'Sin dato' };
  if (terminada) proxima = { t: null, restantes: 0, texto: 'Sesión finalizada' };
  else if (maximas === 0) proxima = { t: null, restantes: 0, texto: 'Reconocimiento sin IA' };
  else if (maximas !== null && modelo.comienzo?.t != null) {
    const restantes = Math.max(0, maximas - ciclos);
    proxima = restantes === 0
      ? { t: null, restantes: 0, texto: 'Sin consultas restantes' }
      : { t: modelo.comienzo.t + INTERVALO_S * ciclos, restantes, texto: 'Estimada' };
  }

  const cob = ultimaCobertura?.e ?? null;
  return {
    registrado, formula: texto(escaner?.formula) ?? texto(ultimoRanking?.e.formula),
    ajustes: objeto(escaner?.ajustes) ?? {}, origenCatalogo: texto(catalogo?.origen),
    avisosCatalogo: textos(catalogo?.avisos), arranqueFrioS: numero(escaner?.arranque_en_frio_s),
    instrumentos, cortes, filas, consultas, ultimaConsulta, abstenciones, incidentes, diferencia, proxima,
    ranking: ultimoRanking ? {
      linea: ultimoRanking.linea, corte: texto(ultimoRanking.e.corte) ?? texto(ultimoRanking.e.utc),
      t: segundos(ultimoRanking.e.corte ?? ultimoRanking.e.utc), aptos: entero(ultimoRanking.e.aptos),
      evaluados: entero(ultimoRanking.e.evaluados), top, posicion: texto(ultimoRanking.e.posicion),
      datosS: numero(ultimoRanking.e.datos_s), rankingMs: numero(ultimoRanking.e.ranking_ms),
    } : null,
    cobertura: cob && ultimaCobertura ? {
      linea: ultimaCobertura.linea, publicados: entero(cob.publicados), aptosCatalogo: entero(cob.aptos_catalogo),
      etapa1: entero(cob.etapa1), etapa2: entero(cob.etapa2), cupoLibros: entero(cob.cupo_libros),
      historialPendiente: entero(cob.historial_pendiente), reconexiones: entero(cob.reconexiones),
      sinCobertura: mapaTextos(cob.sin_cobertura), sinHistorial: mapaTextos(cob.sin_historial),
    } : null,
    conteo: {
      publicados: instrumentos.size || filas.length, aptos: filas.filter((f) => f.grupo === 'apto').length,
      excluidos: filas.filter((f) => f.grupo === 'excluido').length,
      liviana: filas.filter((f) => f.grupo === 'liviana').length,
      catalogo: filas.filter((f) => f.grupo === 'catalogo').length,
    },
  };
}

/** Qué columnas se pueden ordenar en la vista. El orden nunca cambia el puesto del escáner. */
export type Orden = 'puesto' | 'simbolo' | 'movPb' | 'profUsd' | 'spreadPb' | 'costoPb' | 'puntaje';

export interface Filtro {
  buscar: string;
  estado: 'todos' | 'aptos' | 'excluidos';
  clase: string;
  marca: 'todas' | 'top5' | 'enviados';
}

/** Filtra y ordena solo la vista. La posición abierta queda fijada arriba pase lo que pase. */
export function vistaFilas(filas: readonly Fila[], filtro: Filtro, orden: Orden, descendente: boolean): Fila[] {
  const buscar = filtro.buscar.trim().toUpperCase();
  const pasa = (f: Fila): boolean =>
    (!buscar || f.simbolo.toUpperCase().includes(buscar))
    && (filtro.estado === 'todos' || (filtro.estado === 'aptos') === (f.grupo === 'apto'))
    && (!filtro.clase || f.clase === filtro.clase)
    && (filtro.marca === 'todas' || (filtro.marca === 'top5' ? f.top5 : f.enviado));
  const visibles = filas.filter((f) => !f.posicion && pasa(f));
  if (orden !== 'puesto' || descendente) {
    const signo = descendente ? -1 : 1;
    visibles.sort((a, b) => {
      if (orden === 'simbolo') return signo * a.simbolo.localeCompare(b.simbolo);
      const x = a[orden];
      const y = b[orden];
      if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;     // sin dato siempre al final
      return signo * (x - y);
    });
  }
  return [...filas.filter((f) => f.posicion), ...visibles];
}

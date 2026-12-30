// Interpreta un diario de AscentLab sin inventar nada que no esté registrado.
//
// Reglas que este archivo sostiene:
//  · Una DECISION es una propuesta. Solo ENTRADA confirma una apertura y solo SALIDA un cierre.
//  · Los eventos se vinculan por el minuto exacto de aplicación y por su contenido, no por
//    cercanía. En el piloto la decisión se aplica en la apertura del minuto siguiente a su
//    referencia. En el replay, en el mismo minuto.
//  · Cada nivel empieza de nuevo. Nada se suma entre niveles ni entre sesiones.
//  · Lo que el diario no trae queda en null y la interfaz muestra «Sin dato».

import { describirEjecucion, esDeEjecucion } from './ejecucion';
import { entero, numero, segundos, texto } from './formato';
import type { Evento, Json, Linea, Reglas } from './tipos';

export type TipoSesion = 'piloto' | 'replay' | 'comprobacion' | 'desconocido';
export type Tono = 'neutro' | 'acento' | 'positivo' | 'negativo' | 'alerta';
export type Categoria =
  | 'decision' | 'ejecucion' | 'rechazo' | 'nivel' | 'costo' | 'sistema' | 'marcas' | 'escaner' | 'estado' | 'desconocido';

export type EstadoEjecucion =
  | 'solo_lectura'       // solo_lectura=true: nunca se aplica a la cartera
  | 'descartada'         // DESCARTADA con la misma hora de referencia
  | 'entrada'            // ENTRADA registrada en el minuto de aplicación
  | 'vetada'             // VETO registrado en el minuto de aplicación
  | 'cierre'             // SALIDA registrada en el minuto de aplicación de un CERRAR
  | 'espera'             // ESPERAR: no hay nada que ejecutar
  | 'pendiente'          // el minuto de aplicación todavía no figura en el diario
  | 'sin_confirmacion';  // falta evidencia de ejecución

export interface Vela {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  origen: 'contexto' | 'historial' | 'marcas';
  linea: number;
  crudo: string[];
}

export interface Decision {
  id: number;
  linea: number;
  utc: string | null;
  t: number | null;
  recibida: string | null;
  tRecibida: number | null;
  /** recibida − utc. Desfase respecto de la referencia, no duración de la inferencia. */
  desfase: number | null;
  nivel: number | null;
  equity: string | null;
  accion: string | null;
  mercado: string | null;
  stopPb: number | null;
  objetivoPb: number | null;
  fundamento: string | null;
  soloLectura: boolean | null;
  prospectiva: boolean;
  tAplicacion: number | null;
  /** Había una posición abierta en el diario al escribirse la decisión. */
  conPosicion: boolean;
  estado: EstadoEjecucion;
  /** Motivo registrado del veto, del descarte o de la salida. */
  motivo: string | null;
  /** Quién vetó: el motor al validar el riesgo o el escáner al revalidar el mercado. */
  origenVeto: 'motor' | 'escaner' | null;
  vinculados: number[];
  operacion: number | null;
  agente: string | null;
  /** Identificador de la consulta del escáner, si el diario lo trae. */
  consulta: number | null;
  /** Lista exacta de mercados que recibió Codex en esa consulta, si el diario la trae. */
  enviados: string[] | null;
  /** Identificador que une la DECISION con su EJ_PROPUESTA en una sesión con ejecución externa. */
  propuestaId: string | null;
}

export interface Tramo {
  linea: number;
  utc: string | null;
  t: number | null;
}

export interface Operacion {
  id: number;
  nivel: number | null;
  mercado: string | null;
  lado: string | null;
  entrada: (Tramo & {
    precio: string | null;
    cantidad: string | null;
    stop: string | null;
    objetivo: string | null;
    riesgo: string | null;
  }) | null;
  salida: (Tramo & {
    motivo: string | null;
    precio: string | null;
    pnl: string | null;
    saldo: string | null;
  }) | null;
  swaps: (Tramo & { importe: string | null })[];
  ambiguas: number[];
  decisionEntrada: number | null;
  decisionCierre: number | null;
}

export interface Nivel {
  nivel: number;
  linea: number | null;
  utc: string | null;
  t: number | null;
  meta: string | null;
  vence: string | null;
  superado: boolean;
  lineaSuperado: number | null;
  premioDisponible: string | null;
  cerradas: number;
  pnlRealizado: number;
  /** Saldo realizado tras el último cierre del nivel. */
  saldo: string | null;
}

export type FuenteEquity = 'INICIO_NIVEL' | 'DECISION' | 'SALIDA' | 'RESUMEN';

export interface PuntoEquity {
  t: number | null;
  utc: string | null;
  valor: number;
  crudo: string;
  nivel: number | null;
  fuente: FuenteEquity;
  linea: number;
  /** El evento no trae hora propia: se ubica en la última hora registrada. */
  horaInferida: boolean;
  /** Había posición abierta: la equity observada incluye el flotante. */
  conPosicion: boolean;
}

export interface ItemCronologia {
  linea: number;
  tipo: string;
  categoria: Categoria;
  utc: string | null;
  t: number | null;
  nivel: number | null;
  titulo: string;
  detalle: string;
  tono: Tono;
  mercado: string | null;
  decision: number | null;
  operacion: number | null;
  agente: string | null;
}

export interface Comienzo {
  linea: number;
  utc: string | null;
  t: number | null;
  modelo: string | null;
  mercados: string[];
  consultasMaximas: number | null;
  objetivoNivel: number | null;
  soloSimulacion: boolean | null;
  /** «escaner» en las sesiones con escáner automático. Ausente en las sesiones 0.3. */
  modo: string | null;
}

export interface Resumen {
  linea: number;
  estado: string | null;
  nivel: number | null;
  premio: string | null;
  equity: string | null;
  posicionAbierta: boolean | null;
  menorDistancia: string | null;
  cerradas: number | null;
  vetos: number | null;
  ambiguos: number | null;
  costos: { comision: string | null; swap: string | null; friccion: string | null } | null;
  consultas: number | null;
  consultasCodex: number | null;
  modo: string | null;
  hastaUtc: string | null;
}

export interface Consultas {
  /** Cantidad a mostrar y de dónde sale. Nunca se estima. */
  valor: number;
  fuente: 'RESUMEN' | 'INTERRUMPIDO' | 'decisiones';
  maximas: number | null;
  decisiones: number;
}

export interface Indicadores {
  nivel: number | null;
  equity: PuntoEquity | null;
  saldo: { valor: number; fuente: 'SALIDA' | 'motor'; linea: number | null } | null;
  pnlRealizado: number;
  cerradasNivel: number;
  margenPiso: number | null;
  meta: { valor: number; fuente: 'evento' | 'motor' } | null;
  gananciaNivel: number | null;
  progreso: number | null;
  objetivoNivel: number | null;
  premioObjetivo: string | null;
  /** Estimación con el último cierre de marca. El motor no registra el flotante por minuto. */
  flotante: { valor: number; t: number; cierre: string } | null;
}

export interface ContextoInicial {
  estado: 'ausente' | 'reconstruido' | 'inconsistente';
  velas: number;
  motivo: string | null;
  linea: number | null;
}

export interface ModeloSesion {
  tipo: TipoSesion;
  comienzo: Comienzo | null;
  config: { linea: number; modo: string | null; opciones: Json } | null;
  mercados: string[];
  velas: Record<string, Vela[]>;
  decimales: Record<string, number>;
  contexto: ContextoInicial;
  decisiones: Decision[];
  operaciones: Operacion[];
  posicion: Operacion | null;
  niveles: Nivel[];
  equity: PuntoEquity[];
  resumen: Resumen | null;
  finalMotor: { linea: number; tipo: string; utc: string | null; premio: string | null } | null;
  interrumpido: { linea: number; clase: string | null; consultasIniciadas: number | null } | null;
  errores: { linea: number; tipo: string; detalle: string | null }[];
  cronologia: ItemCronologia[];
  consultas: Consultas | null;
  indicadores: Indicadores;
  agentes: string[];
  avisos: string[];
  desconocidos: number;
  ultimaHora: { t: number; utc: string; linea: number; campo: string } | null;
  ultimaLinea: { linea: number; tipo: string } | null;
  porLinea: Map<number, Evento>;
  total: number;
}

const CLAVES_AGENTE = ['agente', 'agente_id', 'id_agente', 'agent', 'agent_id'];
const FINALES_MOTOR = new Set([
  'PISO', 'VENCIMIENTO', 'CORTE_INTERNO', 'COBRO_SIMULADO', 'META_FINAL', 'DECISIONES_AGOTADAS',
]);
/** Eventos del escáner automático. Los interpreta escaner.ts; acá solo se reconocen. */
const DEL_ESCANER = new Set([
  'ESCANER', 'RANKING', 'COBERTURA', 'CONSULTA', 'ABSTENCION', 'INCIDENTE', 'RECUPERACION', 'DECISION_INVALIDA',
]);

function objeto(valor: Json | undefined): { [clave: string]: Json } | null {
  return valor !== null && typeof valor === 'object' && !Array.isArray(valor) ? valor : null;
}

function agenteDe(e: Evento): string | null {
  for (const clave of CLAVES_AGENTE) {
    const v = e[clave];
    if (typeof v === 'string' && v.trim()) return v.trim();
    if (typeof v === 'number' && Number.isFinite(v)) return String(v);
  }
  return null;
}

function decimalesDe(crudo: string): number {
  const i = crudo.indexOf('.');
  return i < 0 ? 0 : Math.min(8, crudo.length - i - 1);
}

/** [apertura, máximo, mínimo, cierre] válido o null. No corrige ni completa valores. */
function leerVela(dato: Json | undefined): { n: number[]; crudo: string[] } | null {
  if (!Array.isArray(dato) || dato.length !== 4) return null;
  const n = dato.map((x) => numero(x));
  if (n.some((x) => x === null || x <= 0)) return null;
  const [o, h, l, c] = n as number[];
  if (!(l <= Math.min(o, c) && Math.max(o, c) <= h)) return null;
  return { n: [o, h, l, c], crudo: dato.map((x) => String(x)) };
}

function reconstruirContexto(
  crudo: { linea: number; mercados: Json | undefined } | null,
  comienzo: Comienzo | null,
  primeraMarca: number | null,
): { contexto: ContextoInicial; velas: Record<string, Vela[]> } {
  const ausente = (estado: ContextoInicial['estado'], motivo: string | null): {
    contexto: ContextoInicial; velas: Record<string, Vela[]>;
  } => ({ contexto: { estado, velas: 0, motivo, linea: crudo?.linea ?? null }, velas: {} });

  if (!crudo) return ausente('ausente', null);
  const mercados = objeto(crudo.mercados);
  if (!mercados || Object.keys(mercados).length === 0) {
    return ausente('inconsistente', 'El contexto inicial no trae mercados.');
  }
  const t0 = comienzo?.t ?? null;
  if (t0 === null || t0 % 60 !== 0) {
    return ausente('inconsistente', 'Falta una hora de COMIENZO alineada al minuto para ubicar las velas.');
  }
  if (primeraMarca !== null && primeraMarca < t0) {
    return ausente('inconsistente', 'Hay MARCAS anteriores a COMIENZO: la secuencia no se puede ubicar.');
  }
  const velas: Record<string, Vela[]> = {};
  let largo: number | null = null;
  for (const [mercado, serie] of Object.entries(mercados)) {
    if (!Array.isArray(serie) || serie.length === 0) {
      return ausente('inconsistente', `El contexto de ${mercado} está vacío o no es una lista.`);
    }
    if (largo !== null && serie.length !== largo) {
      return ausente('inconsistente', 'Los mercados del contexto tienen distinta cantidad de velas.');
    }
    largo = serie.length;
    const lista: Vela[] = [];
    for (let i = 0; i < serie.length; i++) {
      const v = leerVela(serie[i]);
      if (!v) return ausente('inconsistente', `El contexto de ${mercado} tiene una vela inválida.`);
      lista.push({
        t: t0 - (serie.length - i) * 60, o: v.n[0], h: v.n[1], l: v.n[2], c: v.n[3],
        origen: 'contexto', linea: crudo.linea, crudo: v.crudo,
      });
    }
    velas[mercado] = lista;
  }
  return {
    contexto: { estado: 'reconstruido', velas: largo ?? 0, motivo: null, linea: crudo.linea },
    velas,
  };
}

export const ACCIONES_ENTRADA = new Set(['LONG', 'SHORT']);

/** Título de una decisión. Una propuesta nunca se describe como una orden ejecutada. */
export function tituloDecision(d: Pick<Decision, 'accion' | 'mercado' | 'conPosicion'>): string {
  switch (d.accion) {
    case 'LONG':
    case 'SHORT':
      return `${d.accion} propuesto en ${d.mercado ?? 'mercado sin dato'}`;
    case 'CERRAR':
      return 'CERRAR propuesto';
    case 'ESPERAR':
      return d.conPosicion ? 'ESPERAR · mantener la posición' : 'ESPERAR · sin entrada';
    default:
      return d.accion ? `Acción «${d.accion}»` : 'Decisión sin acción registrada';
  }
}

export const ETIQUETA_ESTADO: Record<EstadoEjecucion, string> = {
  solo_lectura: 'Solo lectura',
  descartada: 'Descartada',
  entrada: 'Entrada confirmada',
  vetada: 'Vetada por el motor',
  cierre: 'Cierre confirmado',
  espera: 'Sin orden que ejecutar',
  pendiente: 'Sin ejecución confirmada',
  sin_confirmacion: 'Sin ejecución confirmada',
};

/** Texto del estado de una decisión. Distingue el veto del motor del veto del escáner. */
export function etiquetaEstado(d: Pick<Decision, 'estado' | 'origenVeto'>): string {
  return d.estado === 'vetada' && d.origenVeto === 'escaner' ? 'Vetada por el escáner' : ETIQUETA_ESTADO[d.estado];
}

export function construirModelo(lineas: readonly Linea[], reglas: Reglas | null): ModeloSesion {
  const porLinea = new Map<number, Evento>();
  const avisos: string[] = [];
  const agentes = new Set<string>();
  const mercadosVistos: string[] = [];
  const verMercado = (m: unknown): void => {
    if (typeof m === 'string' && m && !mercadosVistos.includes(m)) mercadosVistos.push(m);
  };

  let comienzo: Comienzo | null = null;
  let config: ModeloSesion['config'] = null;
  let contextoCrudo: { linea: number; mercados: Json | undefined } | null = null;
  let resumen: Resumen | null = null;
  let finalMotor: ModeloSesion['finalMotor'] = null;
  let interrumpido: ModeloSesion['interrumpido'] = null;
  let ultimaHora: ModeloSesion['ultimaHora'] = null;
  let ultimaLinea: ModeloSesion['ultimaLinea'] = null;
  let ultimoTMercado: number | null = null;
  let primeraMarca: number | null = null;
  let nivelVisto: number | null = null;
  let desconocidos = 0;
  let velasInvalidas = 0;

  const marcas: Record<string, Map<number, Vela>> = {};
  const decimales: Record<string, number> = {};
  const decisiones: Decision[] = [];
  const operaciones: Operacion[] = [];
  const niveles: Nivel[] = [];
  const equity: PuntoEquity[] = [];
  const errores: ModeloSesion['errores'] = [];
  const descartadas: { linea: number; t: number | null; utc: string | null; motivo: string | null }[] = [];
  const vetos: { linea: number; t: number | null; motivo: string | null; consulta: number | null; mercado: string | null; escaner: boolean }[] = [];
  const entradas: { linea: number; t: number | null; op: Operacion; consulta: number | null }[] = [];
  const salidas: { linea: number; t: number | null; op: Operacion; consulta: number | null }[] = [];
  const historial: Record<string, Map<number, Vela>> = {};
  const lineaConsulta = new Map<number, number>();
  let abierta: Operacion | null = null;

  const nivelDe = (n: number | null): Nivel | null =>
    n === null ? null : niveles.find((x) => x.nivel === n) ?? null;
  const asegurarNivel = (n: number): Nivel => {
    let nivel = nivelDe(n);
    if (!nivel) {
      nivel = {
        nivel: n, linea: null, utc: null, t: null, meta: null, vence: null, superado: false,
        lineaSuperado: null, premioDisponible: null, cerradas: 0, pnlRealizado: 0, saldo: null,
      };
      niveles.push(nivel);
    }
    return nivel;
  };

  for (const { linea, evento: e } of lineas) {
    porLinea.set(linea, e);
    const tipo = texto(e.tipo) ?? '(sin tipo)';
    ultimaLinea = { linea, tipo };
    const agente = agenteDe(e);
    if (agente) agentes.add(agente);
    for (const campo of ['utc', 'recibida', 'hasta_utc']) {
      const t = segundos(e[campo]);
      if (t !== null && (ultimaHora === null || t >= ultimaHora.t)) {
        ultimaHora = { t, utc: e[campo] as string, linea, campo };
      }
    }
    const utc = texto(e.utc);
    const t = segundos(e.utc);
    const nivel = entero(e.nivel);
    if (nivel !== null && tipo !== 'RESUMEN') nivelVisto = nivel;
    const delMotor = t !== null && nivel !== null && tipo !== 'DECISION';
    if (delMotor && (ultimoTMercado === null || t > ultimoTMercado)) ultimoTMercado = t;

    switch (tipo) {
      case 'COMIENZO': {
        if (!comienzo) {
          const lista = Array.isArray(e.mercados)
            ? e.mercados.filter((m): m is string => typeof m === 'string')
            : [];
          lista.forEach(verMercado);
          comienzo = {
            linea, utc, t, modelo: texto(e.modelo), mercados: lista,
            consultasMaximas: entero(e.consultas_maximas),
            objetivoNivel: entero(e.objetivo_nivel),
            soloSimulacion: typeof e.solo_simulacion === 'boolean' ? e.solo_simulacion : null,
            modo: texto(e.modo),
          };
        }
        break;
      }
      case 'CONFIG':
        config = { linea, modo: texto(e.modo), opciones: e.opciones ?? null };
        break;
      case 'CONTEXTO_INICIAL':
        if (!contextoCrudo) contextoCrudo = { linea, mercados: e.mercados };
        Object.keys(objeto(e.mercados) ?? {}).forEach(verMercado);
        break;
      case 'MARCAS': {
        const precios = objeto(e.precios);
        if (t === null || !precios) {
          velasInvalidas++;
          break;
        }
        if (primeraMarca === null || t < primeraMarca) primeraMarca = t;
        if (ultimoTMercado === null || t > ultimoTMercado) ultimoTMercado = t;
        for (const [mercado, dato] of Object.entries(precios)) {
          const v = leerVela(dato);
          if (!v) {
            velasInvalidas++;
            continue;
          }
          verMercado(mercado);
          (marcas[mercado] ??= new Map()).set(t, {
            t, o: v.n[0], h: v.n[1], l: v.n[2], c: v.n[3], origen: 'marcas', linea, crudo: v.crudo,
          });
        }
        break;
      }
      case 'DECISION': {
        const d = objeto(e.decision) ?? {};
        const tRecibida = segundos(e.recibida);
        const prospectiva = 'recibida' in e || 'solo_lectura' in e || comienzo !== null;
        const mercado = texto(d.mercado);
        verMercado(mercado);
        const equityCruda = typeof e.equity === 'string' || typeof e.equity === 'number'
          ? String(e.equity) : null;
        decisiones.push({
          id: decisiones.length, linea, utc, t,
          recibida: texto(e.recibida), tRecibida,
          desfase: t !== null && tRecibida !== null ? tRecibida - t : null,
          nivel, equity: equityCruda,
          accion: texto(d.accion), mercado,
          stopPb: numero(d.stop_pb), objetivoPb: numero(d.objetivo_pb),
          fundamento: texto(d.fundamento),
          soloLectura: typeof e.solo_lectura === 'boolean' ? e.solo_lectura : null,
          prospectiva,
          tAplicacion: t === null ? null : prospectiva ? t + 60 : t,
          conPosicion: abierta !== null,
          estado: 'sin_confirmacion', motivo: null, origenVeto: null, vinculados: [], operacion: null, agente,
          consulta: entero(e.consulta),
          enviados: Array.isArray(e.enviados) ? e.enviados.filter((x): x is string => typeof x === 'string') : null,
          propuestaId: texto(e.propuesta_id),
        });
        const valor = numero(equityCruda);
        if (valor !== null && equityCruda !== null) {
          equity.push({
            t, utc, valor, crudo: equityCruda, nivel, fuente: 'DECISION', linea,
            horaInferida: false, conPosicion: abierta !== null,
          });
        }
        break;
      }
      case 'DESCARTADA':
        descartadas.push({ linea, t, utc, motivo: texto(e.motivo) });
        break;
      case 'VETO':
        vetos.push({ linea, t, motivo: texto(e.motivo), consulta: entero(e.consulta), mercado: texto(e.mercado), escaner: e.origen === 'escaner' });
        break;
      case 'HISTORIAL': {
        // Ventana con hora explícita: cada vela ocupa un minuto consecutivo desde `desde`.
        const desde = segundos(e.desde);
        const mercados = objeto(e.mercados);
        if (desde === null || !mercados) break;
        for (const [mercado, serie] of Object.entries(mercados)) {
          if (!Array.isArray(serie)) continue;
          verMercado(mercado);
          serie.forEach((dato, i) => {
            const v = leerVela(dato);
            if (v) {
              (historial[mercado] ??= new Map()).set(desde + 60 * i, {
                t: desde + 60 * i, o: v.n[0], h: v.n[1], l: v.n[2], c: v.n[3], origen: 'historial', linea, crudo: v.crudo,
              });
            } else velasInvalidas++;
          });
        }
        break;
      }
      case 'CONSULTA': {
        const n = entero(e.consulta);
        if (n !== null) lineaConsulta.set(n, linea);
        break;
      }
      case 'INICIO_NIVEL': {
        if (nivel !== null) {
          const n = asegurarNivel(nivel);
          n.linea = linea;
          n.utc = utc;
          n.t = t;
          n.meta = texto(e.meta);
          n.vence = texto(e.vence);
          const inicio = numero(reglas?.inicio);
          if (inicio !== null && reglas) {
            equity.push({
              t, utc, valor: inicio, crudo: reglas.inicio, nivel, fuente: 'INICIO_NIVEL', linea,
              horaInferida: false, conPosicion: false,
            });
          }
        }
        abierta = null;
        break;
      }
      case 'ENTRADA': {
        const mercado = texto(e.mercado);
        verMercado(mercado);
        const op: Operacion = {
          id: operaciones.length, nivel, mercado, lado: texto(e.lado),
          entrada: {
            linea, utc, t, precio: texto(e.precio), cantidad: texto(e.cantidad),
            stop: texto(e.stop), objetivo: texto(e.objetivo), riesgo: texto(e.riesgo_estimado),
          },
          salida: null, swaps: [], ambiguas: [], decisionEntrada: null, decisionCierre: null,
        };
        operaciones.push(op);
        entradas.push({ linea, t, op, consulta: entero(e.consulta) });
        abierta = op;
        break;
      }
      case 'SALIDA': {
        const mercado = texto(e.mercado);
        verMercado(mercado);
        let op: Operacion | null = abierta;
        if (!op || (op.mercado !== null && mercado !== null && op.mercado !== mercado)) {
          // Salida sin entrada registrada: se conserva tal cual, sin completar la apertura.
          op = {
            id: operaciones.length, nivel, mercado, lado: null, entrada: null, salida: null,
            swaps: [], ambiguas: [], decisionEntrada: null, decisionCierre: null,
          };
          operaciones.push(op);
        } else {
          abierta = null;
        }
        op.salida = {
          linea, utc, t, motivo: texto(e.motivo), precio: texto(e.precio),
          pnl: texto(e.pnl), saldo: texto(e.saldo),
        };
        salidas.push({ linea, t, op, consulta: entero(e.consulta) });
        const n = nivel !== null ? asegurarNivel(nivel) : null;
        if (n) {
          n.cerradas++;
          n.pnlRealizado += numero(e.pnl) ?? 0;
          n.saldo = texto(e.saldo) ?? n.saldo;
        }
        const saldo = numero(e.saldo);
        if (saldo !== null) {
          equity.push({
            t, utc, valor: saldo, crudo: String(e.saldo), nivel, fuente: 'SALIDA', linea,
            horaInferida: false, conPosicion: false,
          });
        }
        break;
      }
      case 'SWAP':
        if (abierta) abierta.swaps.push({ linea, utc, t, importe: texto(e.importe) });
        break;
      case 'AMBIGUA':
        if (abierta) abierta.ambiguas.push(linea);
        break;
      case 'NIVEL_SUPERADO':
        if (nivel !== null) {
          const n = asegurarNivel(nivel);
          n.superado = true;
          n.lineaSuperado = linea;
          n.premioDisponible = texto(e.premio_disponible);
        }
        break;
      case 'ERROR_CODEX':
      case 'ERROR_MODELO':
        errores.push({ linea, tipo, detalle: texto(e.motivo) ?? texto(e.clase) });
        break;
      case 'RESUMEN': {
        const costos = objeto(e.costos_usd);
        const lista = Array.isArray(e.mercados) ? e.mercados : [];
        lista.forEach(verMercado);
        resumen = {
          linea, estado: texto(e.estado), nivel: entero(e.nivel),
          premio: texto(e.premio_simulado_usd), equity: texto(e.equity_usd),
          posicionAbierta: typeof e.posicion_abierta === 'boolean' ? e.posicion_abierta : null,
          menorDistancia: texto(e.menor_distancia_al_piso_usd),
          cerradas: entero(e.operaciones_cerradas), vetos: entero(e.vetos),
          ambiguos: entero(e.minutos_ambiguos),
          costos: costos
            ? { comision: texto(costos.comision), swap: texto(costos.swap), friccion: texto(costos.friccion) }
            : null,
          consultas: entero(e.consultas), consultasCodex: entero(e.consultas_codex),
          modo: texto(e.modo), hastaUtc: texto(e.hasta_utc),
        };
        break;
      }
      case 'INTERRUMPIDO':
        if ('clase' in e || !('utc' in e)) {
          interrumpido = { linea, clase: texto(e.clase), consultasIniciadas: entero(e.consultas_iniciadas) };
        } else {
          finalMotor = { linea, tipo, utc, premio: texto(e.premio) };
        }
        break;
      default:
        if (FINALES_MOTOR.has(tipo)) finalMotor = { linea, tipo, utc, premio: texto(e.premio) };
        else if (!DEL_ESCANER.has(tipo) && !esDeEjecucion(tipo)) desconocidos++;
    }
  }

  // ── Tipo de sesión ────────────────────────────────────────────────────────────────────
  let tipo: TipoSesion = 'desconocido';
  if (comienzo) tipo = 'piloto';
  else if (config || decisiones.some((d) => !d.prospectiva)) tipo = 'replay';
  else if (resumen?.estado === 'DATOS_OK') tipo = 'comprobacion';

  const terminada = resumen !== null || interrumpido !== null || finalMotor !== null;

  // ── Vínculo de cada decisión con su ejecución ─────────────────────────────────────────
  for (let i = 0; i < decisiones.length; i++) {
    const d = decisiones[i];
    const hasta = i + 1 < decisiones.length ? decisiones[i + 1].linea : Infinity;
    const enVentana = (linea: number): boolean => linea > d.linea && linea < hasta;
    // Si el diario trae identificadores de consulta, no se enlazan eventos de otra consulta.
    const misma = (consulta: number | null): boolean => consulta === null || d.consulta === null || consulta === d.consulta;

    if (d.soloLectura === true) {
      d.estado = 'solo_lectura';
      continue;
    }
    const descarte = d.t === null
      ? undefined
      : descartadas.find((x) => enVentana(x.linea) && x.t === d.t);
    if (descarte) {
      d.estado = 'descartada';
      d.motivo = descarte.motivo;
      d.vinculados.push(descarte.linea);
      continue;
    }
    if (d.accion === 'ESPERAR') {
      d.estado = 'espera';
      continue;
    }
    const ta = d.tAplicacion;
    if (ta !== null && d.accion !== null && ACCIONES_ENTRADA.has(d.accion)) {
      const entrada = entradas.find((x) => enVentana(x.linea) && x.t === ta && misma(x.consulta)
        && x.op.mercado === d.mercado && x.op.lado === d.accion);
      if (entrada) {
        d.estado = 'entrada';
        d.operacion = entrada.op.id;
        d.vinculados.push(entrada.linea);
        entrada.op.decisionEntrada = d.id;
        continue;
      }
      const veto = vetos.find((x) => enVentana(x.linea) && x.t === ta && misma(x.consulta)
        && (x.mercado === null || x.mercado === d.mercado));
      if (veto) {
        d.estado = 'vetada';
        d.motivo = veto.motivo;
        d.origenVeto = veto.escaner ? 'escaner' : 'motor';
        d.vinculados.push(veto.linea);
        continue;
      }
    } else if (ta !== null && d.accion === 'CERRAR') {
      const salida = salidas.find((x) => enVentana(x.linea) && x.t === ta && misma(x.consulta));
      if (salida) {
        d.estado = 'cierre';
        d.motivo = salida.op.salida?.motivo ?? null;
        d.operacion = salida.op.id;
        d.vinculados.push(salida.linea);
        salida.op.decisionCierre = d.id;
        continue;
      }
    }
    const sinObservar = ta !== null && (ultimoTMercado === null || ultimoTMercado < ta);
    d.estado = !terminada && sinObservar ? 'pendiente' : 'sin_confirmacion';
  }

  // ── Velas por mercado ─────────────────────────────────────────────────────────────────
  const reconstruido = reconstruirContexto(contextoCrudo, comienzo, primeraMarca);
  const velas: Record<string, Vela[]> = {};
  for (const mercado of mercadosVistos) {
    const mapa = new Map<number, Vela>();
    for (const v of reconstruido.velas[mercado] ?? []) mapa.set(v.t, v);
    for (const v of historial[mercado]?.values() ?? []) mapa.set(v.t, v);
    for (const v of marcas[mercado]?.values() ?? []) mapa.set(v.t, v);
    if (mapa.size === 0) continue;
    const lista = [...mapa.values()].sort((a, b) => a.t - b.t);
    velas[mercado] = lista;
    decimales[mercado] = lista.reduce((m, v) => Math.max(m, ...v.crudo.map(decimalesDe)), 0);
  }
  if (reconstruido.contexto.estado === 'inconsistente' && reconstruido.contexto.motivo) {
    avisos.push(`Contexto inicial no graficado. ${reconstruido.contexto.motivo}`);
  }
  if (velasInvalidas > 0) {
    avisos.push(`${velasInvalidas} vela(s) de MARCAS con formato inválido no se graficaron.`);
  }

  // ── Resumen final como observación de equity ──────────────────────────────────────────
  if (resumen) {
    const valor = numero(resumen.equity);
    if (valor !== null && resumen.equity !== null) {
      equity.push({
        t: ultimaHora?.t ?? null, utc: ultimaHora?.utc ?? null, valor, crudo: resumen.equity,
        nivel: resumen.nivel, fuente: 'RESUMEN', linea: resumen.linea, horaInferida: true,
        conPosicion: resumen.posicionAbierta === true,
      });
    }
    if (interrumpido && interrumpido.linea > resumen.linea) {
      avisos.push('El diario registra INTERRUMPIDO después del RESUMEN.');
    }
  }

  // ── Posición ──────────────────────────────────────────────────────────────────────────
  const posicion: Operacion | null = abierta;
  if (resumen?.posicionAbierta === false && posicion) {
    avisos.push('El RESUMEN indica que no hay posición abierta, pero falta la SALIDA en el diario.');
  }
  if (resumen?.posicionAbierta === true && !posicion) {
    avisos.push('El RESUMEN indica una posición abierta, pero el diario no trae su ENTRADA.');
  }
  if (desconocidos > 0) {
    avisos.push(`${desconocidos} evento(s) de tipo desconocido. Se muestran sin interpretar.`);
  }

  // ── Consultas ─────────────────────────────────────────────────────────────────────────
  let consultas: Consultas | null = null;
  const maximas = comienzo?.consultasMaximas ?? null;
  if (resumen?.consultas !== null && resumen?.consultas !== undefined) {
    consultas = { valor: resumen.consultas, fuente: 'RESUMEN', maximas, decisiones: decisiones.length };
  } else if (resumen?.consultasCodex !== null && resumen?.consultasCodex !== undefined) {
    consultas = { valor: resumen.consultasCodex, fuente: 'RESUMEN', maximas, decisiones: decisiones.length };
  } else if (interrumpido?.consultasIniciadas !== null && interrumpido?.consultasIniciadas !== undefined) {
    consultas = {
      valor: interrumpido.consultasIniciadas, fuente: 'INTERRUMPIDO', maximas,
      decisiones: decisiones.length,
    };
  } else if (tipo === 'piloto' || tipo === 'replay' || decisiones.length > 0) {
    consultas = { valor: decisiones.length, fuente: 'decisiones', maximas, decisiones: decisiones.length };
  }

  // ── Indicadores del nivel actual ──────────────────────────────────────────────────────
  const nivelActual = resumen?.nivel ?? nivelVisto ?? (niveles.length ? niveles[niveles.length - 1].nivel : null);
  const fichaNivel = nivelDe(nivelActual);
  const inicio = numero(reglas?.inicio);
  const piso = numero(reglas?.piso);
  const ultimaEquity = equity.reduce<PuntoEquity | null>(
    (m, p) => (m === null || p.linea >= m.linea ? p : m), null);
  const equityActual = ultimaEquity && (ultimaEquity.nivel === null || ultimaEquity.nivel === nivelActual)
    ? ultimaEquity : null;

  let meta: Indicadores['meta'] = null;
  const metaEvento = numero(fichaNivel?.meta);
  if (metaEvento !== null) meta = { valor: metaEvento, fuente: 'evento' };
  else if (nivelActual !== null && inicio !== null) {
    const objetivo = numero(reglas?.objetivos[nivelActual - 1]);
    if (objetivo !== null) meta = { valor: inicio + objetivo, fuente: 'motor' };
  }

  let saldo: Indicadores['saldo'] = null;
  const ultimaSalidaNivel = [...operaciones].reverse()
    .find((o) => o.salida && o.nivel === nivelActual && numero(o.salida.saldo) !== null);
  if (ultimaSalidaNivel?.salida) {
    saldo = { valor: numero(ultimaSalidaNivel.salida.saldo) as number, fuente: 'SALIDA', linea: ultimaSalidaNivel.salida.linea };
  } else if (inicio !== null && tipo !== 'comprobacion' && (nivelActual !== null || comienzo)) {
    saldo = { valor: inicio, fuente: 'motor', linea: null };
  }

  const gananciaNivel = equityActual && inicio !== null ? equityActual.valor - inicio : null;
  let flotante: Indicadores['flotante'] = null;
  if (posicion?.entrada && posicion.mercado) {
    const serie = velas[posicion.mercado];
    const ultima = serie?.[serie.length - 1];
    const q = numero(posicion.entrada.cantidad);
    const px = numero(posicion.entrada.precio);
    const signo = posicion.lado === 'LONG' ? 1 : posicion.lado === 'SHORT' ? -1 : null;
    if (ultima && ultima.origen === 'marcas' && q !== null && px !== null && signo !== null
        && posicion.entrada.t !== null && ultima.t >= posicion.entrada.t) {
      flotante = { valor: signo * q * (ultima.c - px), t: ultima.t, cierre: ultima.crudo[3] };
    }
  }
  const objetivoNivel = comienzo?.objetivoNivel
    ?? entero(objeto(config?.opciones ?? null)?.hasta ?? null);
  const indicadores: Indicadores = {
    nivel: nivelActual,
    equity: equityActual,
    saldo,
    pnlRealizado: fichaNivel?.pnlRealizado ?? 0,
    cerradasNivel: fichaNivel?.cerradas ?? 0,
    margenPiso: equityActual && piso !== null ? equityActual.valor - piso : null,
    meta,
    gananciaNivel,
    progreso: gananciaNivel !== null && meta && inicio !== null && meta.valor > inicio
      ? gananciaNivel / (meta.valor - inicio) : null,
    objetivoNivel,
    premioObjetivo: objetivoNivel !== null ? reglas?.premios[objetivoNivel - 1] ?? null : null,
    flotante,
  };

  // ── Cronología ────────────────────────────────────────────────────────────────────────
  const decisionPorLinea = new Map<number, Decision>();
  for (const d of decisiones) {
    decisionPorLinea.set(d.linea, d);
    for (const l of d.vinculados) decisionPorLinea.set(l, d);
    const consulta = d.consulta === null ? undefined : lineaConsulta.get(d.consulta);
    if (consulta !== undefined) decisionPorLinea.set(consulta, d);
  }
  // Propuesta y veto de ejecución llevan el `propuesta_id` de su DECISION: se enlazan por ese identificador.
  const porPropuesta = new Map<string, Decision>();
  for (const d of decisiones) if (d.propuestaId) porPropuesta.set(d.propuestaId, d);
  if (porPropuesta.size) {
    for (const { linea, evento } of lineas) {
      const tipoEvento = texto(evento.tipo);
      if (tipoEvento !== 'EJ_PROPUESTA' && tipoEvento !== 'EJ_VETO') continue;
      const d = porPropuesta.get(texto(evento.propuesta_id) ?? '');
      if (d) decisionPorLinea.set(linea, d);
    }
  }
  const operacionPorLinea = new Map<number, Operacion>();
  for (const o of operaciones) {
    if (o.entrada) operacionPorLinea.set(o.entrada.linea, o);
    if (o.salida) operacionPorLinea.set(o.salida.linea, o);
    for (const s of o.swaps) operacionPorLinea.set(s.linea, o);
    for (const l of o.ambiguas) operacionPorLinea.set(l, o);
  }
  const cronologia: ItemCronologia[] = lineas.map(({ linea, evento }) =>
    describir(linea, evento, decisionPorLinea.get(linea) ?? null, operacionPorLinea.get(linea) ?? null));

  niveles.sort((a, b) => a.nivel - b.nivel);
  equity.sort((a, b) => (a.t ?? Infinity) - (b.t ?? Infinity) || a.linea - b.linea);

  return {
    tipo, comienzo, config, mercados: mercadosVistos, velas, decimales,
    contexto: reconstruido.contexto, decisiones, operaciones, posicion, niveles, equity, resumen,
    finalMotor, interrumpido, errores, cronologia, consultas, indicadores,
    agentes: [...agentes].sort(), avisos, desconocidos, ultimaHora, ultimaLinea, porLinea,
    total: lineas.length,
  };
}

const usdCorto = (valor: unknown): string => {
  const n = numero(valor);
  if (n === null) return 'Sin dato';
  const abs = Math.abs(n).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (n < 0 ? '−USD ' : 'USD ') + abs;
};

const NOMBRES_FINAL: Record<string, string> = {
  PISO: 'Piso alcanzado', VENCIMIENTO: 'Plazo vencido', CORTE_INTERNO: 'Corte interno',
  COBRO_SIMULADO: 'Cobro simulado', META_FINAL: 'Meta final', DECISIONES_AGOTADAS: 'Decisiones agotadas',
  INTERRUMPIDO: 'Interrumpido',
};

function describir(linea: number, e: Evento, d: Decision | null, o: Operacion | null): ItemCronologia {
  const tipo = texto(e.tipo) ?? '(sin tipo)';
  const base: ItemCronologia = {
    linea, tipo, categoria: 'sistema', utc: texto(e.utc), t: segundos(e.utc), nivel: entero(e.nivel),
    titulo: tipo, detalle: '', tono: 'neutro', mercado: texto(e.mercado),
    decision: d?.id ?? null, operacion: o?.id ?? null, agente: agenteDe(e),
  };
  switch (tipo) {
    case 'COMIENZO': {
      const mercados = Array.isArray(e.mercados) ? e.mercados.filter((m) => typeof m === 'string').join(', ') : '';
      const max = entero(e.consultas_maximas);
      return {
        ...base, titulo: 'Comienzo de la sesión',
        detalle: [mercados, max !== null ? `hasta ${max} consulta${max === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · '),
      };
    }
    case 'CONFIG':
      return { ...base, titulo: 'Configuración del replay', detalle: texto(e.modo) ?? '' };
    case 'CONTEXTO_INICIAL': {
      const mercados = objeto(e.mercados) ?? {};
      const claves = Object.keys(mercados);
      const primero = mercados[claves[0]];
      const n = Array.isArray(primero) ? primero.length : 0;
      return {
        ...base, categoria: 'marcas', titulo: 'Contexto inicial',
        detalle: `${n} velas previas por mercado · ${claves.join(', ')}`,
      };
    }
    case 'MARCAS': {
      const precios = objeto(e.precios) ?? {};
      const cierres = Object.entries(precios)
        .map(([m, v]) => `${m} ${Array.isArray(v) && v.length === 4 ? String(v[3]) : 'sin dato'}`).join(' · ');
      return { ...base, categoria: 'marcas', titulo: 'Marcas de 1 minuto', detalle: `Cierres: ${cierres}` };
    }
    case 'DECISION': {
      if (!d) return { ...base, categoria: 'decision', titulo: 'Decisión', tono: 'acento' };
      const pb = d.accion && ACCIONES_ENTRADA.has(d.accion)
        ? ` · stop ${d.stopPb ?? 'sin dato'} pb · objetivo ${d.objetivoPb ?? 'sin dato'} pb` : '';
      return {
        ...base, categoria: 'decision', tono: 'acento', mercado: d.mercado,
        titulo: tituloDecision(d), detalle: `${etiquetaEstado(d)}${pb}`,
      };
    }
    case 'DESCARTADA':
      return {
        ...base, categoria: 'rechazo', tono: 'alerta', titulo: 'Decisión descartada',
        detalle: texto(e.motivo) ?? 'Motivo sin dato', mercado: d?.mercado ?? null,
      };
    case 'VETO':
      return {
        ...base, categoria: 'rechazo', tono: 'alerta', titulo: e.origen === 'escaner' ? 'Veto del escáner' : 'Veto del motor',
        detalle: texto(e.motivo) ?? 'Motivo sin dato', mercado: d?.mercado ?? null,
      };
    case 'INICIO_NIVEL':
      return {
        ...base, categoria: 'nivel', titulo: `Inicio del nivel ${base.nivel ?? '?'}`,
        detalle: `Meta ${usdCorto(e.meta)} · la cuenta simulada empieza de nuevo`,
      };
    case 'NIVEL_SUPERADO':
      return {
        ...base, categoria: 'nivel', tono: 'positivo', titulo: `Nivel ${base.nivel ?? '?'} superado`,
        detalle: `Premio simulado disponible ${usdCorto(e.premio_disponible)}`,
      };
    case 'ENTRADA':
      return {
        ...base, categoria: 'ejecucion', titulo: `Entrada ${texto(e.lado) ?? ''} ${texto(e.mercado) ?? ''}`.trim(),
        detalle: `Precio ${texto(e.precio) ?? 'sin dato'} · cantidad ${texto(e.cantidad) ?? 'sin dato'}`,
      };
    case 'SALIDA': {
      const pnl = numero(e.pnl);
      return {
        ...base, categoria: 'ejecucion', tono: pnl === null ? 'neutro' : pnl < 0 ? 'negativo' : 'positivo',
        titulo: `Salida ${texto(e.mercado) ?? ''} · ${texto(e.motivo) ?? 'motivo sin dato'}`.trim(),
        detalle: `PnL ${pnl === null ? 'sin dato' : (pnl > 0 ? '+' : '') + usdCorto(pnl)} · saldo ${usdCorto(e.saldo)}`,
      };
    }
    case 'SWAP':
      return {
        ...base, categoria: 'costo', titulo: 'Swap horario', mercado: o?.mercado ?? null,
        detalle: `${usdCorto(e.importe)} · ya descontado del saldo`,
      };
    case 'AMBIGUA':
      return {
        ...base, categoria: 'ejecucion', tono: 'alerta', titulo: 'Vela ambigua', mercado: o?.mercado ?? null,
        detalle: `Stop y objetivo en la misma vela · política ${texto(e.politica) ?? 'sin dato'}`,
      };
    case 'ESCANER': {
      const n = Array.isArray(e.instrumentos) ? e.instrumentos.length : 0;
      return { ...base, categoria: 'escaner', titulo: 'Escáner automático', detalle: `Fórmula ${texto(e.formula) ?? 'sin dato'} · ${n} instrumentos publicados` };
    }
    case 'RANKING': {
      const top = Array.isArray(e.top) ? e.top.filter((x) => typeof x === 'string').join(', ') : '';
      return {
        ...base, categoria: 'escaner', titulo: 'Ranking del corte',
        detalle: `${entero(e.aptos) ?? 'Sin dato'} aptos de ${entero(e.evaluados) ?? 'sin dato'} evaluados · Top ${top || 'sin candidatos'}`,
      };
    }
    case 'COBERTURA':
      return {
        ...base, categoria: 'escaner', titulo: 'Cobertura del escáner',
        detalle: `${entero(e.etapa2) ?? 'Sin dato'} con libro · ${entero(e.etapa1) ?? 'sin dato'} en observación liviana · ${entero(e.reconexiones) ?? 0} reconexiones`,
      };
    case 'HISTORIAL':
      return { ...base, categoria: 'marcas', titulo: 'Ventana de velas', detalle: Object.keys(objeto(e.mercados) ?? {}).join(', ') };
    case 'CONSULTA': {
      const lista = Array.isArray(e.enviados)
        ? e.enviados.map((x) => texto(objeto(x)?.simbolo)).filter(Boolean).join(', ') : '';
      return {
        ...base, categoria: 'decision', tono: 'acento', titulo: `Consulta ${entero(e.consulta) ?? ''} a Codex`.replace('  ', ' '),
        detalle: `Lista enviada: ${lista || 'sin dato'}${e.con_posicion === true ? ' · con posición abierta' : ''}`,
      };
    }
    case 'ABSTENCION':
      return { ...base, categoria: 'decision', tono: 'alerta', titulo: 'Abstención del escáner', detalle: texto(e.motivo) ?? 'Motivo sin dato' };
    case 'INCIDENTE':
      return {
        ...base, tono: e.clase === 'sin_recuperacion' ? 'negativo' : 'alerta', titulo: 'Incidente de datos',
        detalle: texto(e.detalle) ?? texto(e.clase) ?? '',
      };
    case 'RECUPERACION':
      return { ...base, tono: 'positivo', titulo: 'Dato recuperado', detalle: texto(e.detalle) ?? '' };
    case 'DECISION_INVALIDA':
      return { ...base, categoria: 'rechazo', tono: 'negativo', titulo: 'Respuesta inválida de Codex', detalle: texto(e.motivo) ?? 'Motivo sin dato' };
    case 'ERROR_CODEX':
    case 'ERROR_MODELO':
      return {
        ...base, tono: 'negativo', titulo: tipo === 'ERROR_CODEX' ? 'Error de Codex' : 'Error del modelo',
        detalle: texto(e.motivo) ?? texto(e.clase) ?? '',
      };
    case 'RESUMEN': {
      const estado = texto(e.estado);
      const partes = [estado ?? 'Estado sin dato'];
      if (texto(e.equity_usd)) partes.push(`equity ${usdCorto(e.equity_usd)}`);
      if (entero(e.operaciones_cerradas) !== null) partes.push(`${e.operaciones_cerradas} operaciones cerradas`);
      return { ...base, titulo: 'Resumen de la sesión', detalle: partes.join(' · ') };
    }
    case 'INTERRUMPIDO':
      if ('clase' in e || !('utc' in e)) {
        return {
          ...base, tono: 'alerta', titulo: 'Sesión interrumpida',
          detalle: [texto(e.clase), entero(e.consultas_iniciadas) !== null
            ? `${e.consultas_iniciadas} consultas iniciadas` : null].filter(Boolean).join(' · '),
        };
      }
      return { ...base, tono: 'alerta', titulo: 'Final del motor · Interrumpido', detalle: '' };
    default:
      if (esDeEjecucion(tipo)) return describirEjecucion(base, e);
      if (FINALES_MOTOR.has(tipo)) {
        const bueno = tipo === 'COBRO_SIMULADO' || tipo === 'META_FINAL';
        return {
          ...base, categoria: 'nivel', tono: bueno ? 'positivo' : tipo === 'DECISIONES_AGOTADAS' ? 'alerta' : 'negativo',
          titulo: `Final del motor · ${NOMBRES_FINAL[tipo] ?? tipo}`,
          detalle: texto(e.premio) ? `Premio simulado ${usdCorto(e.premio)}` : '',
        };
      }
      return { ...base, categoria: 'desconocido', titulo: `Evento desconocido «${tipo}»`, detalle: 'Se muestra sin interpretar' };
  }
}

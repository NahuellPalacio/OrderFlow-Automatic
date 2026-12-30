// Ejecución en la plataforma, reconstruida solo con los eventos EJ_* del diario.
//
// Reglas que este archivo sostiene:
//  · Una propuesta no es una orden. Una aceptación no es una ejecución. Un fill no es
//    una protección. Una cancelación o un envío de cierre no es un cierre confirmado.
//  · Los eventos se vinculan por identificador: `propuesta_id` une DECISION y EJ_PROPUESTA,
//    `intencion_id` une el resto. Nada se enlaza por cercanía en el tiempo.
//  · El panel solo lee. Lo que el diario no trae queda en null y se muestra «Sin dato».
//  · Un diario sin eventos EJ_ y sin `solo_simulacion: false` no tiene ejecución: null.

import { entero, horaDeSegundos, numero, segundos, texto } from './formato';
import type { Categoria, ItemCronologia, ModeloSesion, Tono } from './modelo';
import type { Evento, Json, Linea } from './tipos';

export const PREFIJO_EJ = 'EJ_';

export function esDeEjecucion(tipo: string): boolean {
  return tipo.startsWith(PREFIJO_EJ);
}

/** Etiqueta fija de la cabecera para una sesión externa. */
export function etiquetaModo(modo: string | null): string {
  switch (modo) {
    case 'SANDBOX': return 'SANDBOX · CUENTA DE PRUEBA';
    case 'LIVE_READ_ONLY': return 'LIVE · SOLO LECTURA';
    case 'LIVE': return 'LIVE';
    default: return modo ? `EJECUCIÓN · ${modo}` : 'EJECUCIÓN EXTERNA';
  }
}

export function ayudaModo(modo: string | null): string {
  switch (modo) {
    case 'SANDBOX': return 'Cuenta de prueba de la plataforma. Demuestra integración técnica, no rendimiento.';
    case 'LIVE_READ_ONLY': return 'Cuenta del desafío en solo lectura. Este modo no puede enviar órdenes.';
    case 'LIVE': return 'Cuenta del desafío. Las órdenes las envía la consola de operador, nunca este panel.';
    default: return 'Sesión con ejecución externa registrada en el diario.';
  }
}

export type ClaseEtapa =
  | 'propuesta' | 'veto' | 'envio' | 'aceptacion' | 'incierta' | 'recuperada' | 'sin_efecto'
  | 'fill_parcial' | 'fill_total' | 'proteccion_confirmada' | 'proteccion_faltante' | 'proteccion_restablecida'
  | 'emergencia' | 'salida_nativa' | 'salida_fill' | 'cancelacion' | 'cierre_enviado' | 'cierre_aceptado'
  | 'cierre_rechazado' | 'cierre_fill' | 'cierre_confirmado' | 'cierre_sin_confirmar';

/** Nombre corto y fijo de cada etapa. Es lo que distingue una de otra además del color. */
export const NOMBRE_ETAPA: Record<ClaseEtapa, string> = {
  propuesta: 'Propuesta', veto: 'Veto', envio: 'Envío', aceptacion: 'Aceptación', incierta: 'Respuesta incierta',
  recuperada: 'Orden recuperada', sin_efecto: 'Sin efecto', fill_parcial: 'Fill parcial', fill_total: 'Fill total',
  proteccion_confirmada: 'Protección confirmada', proteccion_faltante: 'Protección faltante',
  proteccion_restablecida: 'Protección restablecida', emergencia: 'Emergencia', salida_nativa: 'Salida nativa',
  salida_fill: 'Salida ejecutada', cancelacion: 'Cancelación', cierre_enviado: 'Cierre enviado',
  cierre_aceptado: 'Cierre aceptado', cierre_rechazado: 'Cierre no aceptado', cierre_fill: 'Fill del cierre',
  cierre_confirmado: 'Cierre confirmado', cierre_sin_confirmar: 'Cierre sin confirmar',
};

export interface Etapa {
  clase: ClaseEtapa;
  linea: number;
  utc: string | null;
  t: number | null;
  detalle: string;
  tono: Tono;
}

export type ResultadoOperacion =
  | 'propuesta' | 'vetada' | 'vencida' | 'rechazada' | 'enviada' | 'aceptada' | 'incierta' | 'parcial' | 'llena'
  | 'protegida' | 'sin_proteccion' | 'cerrando' | 'cerrada' | 'cierre_sin_confirmar' | 'sin_efecto';

export const ETIQUETA_RESULTADO: Record<ResultadoOperacion, string> = {
  propuesta: 'Propuesta registrada · sin enviar',
  vetada: 'Vetada antes de enviar',
  vencida: 'Vencida · no se envió',
  rechazada: 'Rechazada por la plataforma',
  enviada: 'Enviada · sin acuse',
  aceptada: 'Aceptada · sin ejecución',
  incierta: 'Respuesta incierta',
  parcial: 'Fill parcial',
  llena: 'Fill total · protección sin confirmar',
  protegida: 'Fill total · protección confirmada',
  sin_proteccion: 'Exposición sin protección confirmada',
  cerrando: 'Cierre en curso · sin confirmar',
  cerrada: 'Cierre confirmado',
  cierre_sin_confirmar: 'Cierre sin confirmar',
  sin_efecto: 'Sin efecto en la plataforma',
};

export const TONO_RESULTADO: Record<ResultadoOperacion, Tono> = {
  propuesta: 'acento', vetada: 'alerta', vencida: 'alerta', rechazada: 'negativo', enviada: 'neutro',
  aceptada: 'neutro', incierta: 'alerta', parcial: 'alerta', llena: 'alerta', protegida: 'positivo',
  sin_proteccion: 'negativo', cerrando: 'alerta', cerrada: 'positivo', cierre_sin_confirmar: 'negativo',
  sin_efecto: 'neutro',
};

export interface Pata {
  orderId: string | null;
  precio: string | null;
  cantidad: string | null;
  estado: string | null;
  completa: boolean;
}

export interface Cobertura {
  estado: string | null;
  completa: boolean;
  sl: Pata | null;
  tp: Pata | null;
}

export interface FillEjecucion {
  linea: number;
  utc: string | null;
  t: number | null;
  fillId: string | null;
  papel: string | null;
  rol: string | null;
  total: boolean;
  precio: string | null;
  cantidad: string | null;
  comision: string | null;
}

export interface OperacionEjecucion {
  id: number;
  propuestaId: string | null;
  intencionId: string | null;
  clientOrderId: string | null;
  orderId: string | null;
  /** Índice en `modelo.decisiones` de la DECISION con el mismo `propuesta_id`. */
  decision: number | null;
  mercado: string | null;
  accion: string | null;
  stopPb: number | null;
  objetivoPb: number | null;
  nivel: number | null;
  plazoUtc: string | null;
  fundamento: string | null;
  lineaInicio: number;
  utcInicio: string | null;
  resultado: ResultadoOperacion;
  etapas: Etapa[];
  /** Lo que se envió: sale del EJ_ENVIO de la entrada. */
  envio: {
    linea: number; utc: string | null; cantidad: string | null; precioEsperado: string | null;
    stop: string | null; objetivo: string | null; riesgo: string | null; nocional: string | null;
    fuenteDisparo: string | null;
  } | null;
  fills: FillEjecucion[];
  /** Cantidad y precio que informó la plataforma para la entrada. */
  entrada: { linea: number; utc: string | null; t: number | null; cantidad: string | null; precio: string | null } | null;
  proteccion: (Cobertura & { linea: number; utc: string | null }) | null;
  veto: { linea: number; utc: string | null; motivo: string | null; etapa: string | null; codigo: string | null } | null;
  cierre: {
    linea: number; utc: string | null; t: number | null; confirmado: boolean; motivo: string | null;
    pnlNeto: string | null; saldo: string | null; equityReferencia: string | null; aviso: string | null;
  } | null;
  /** Hubo un envío de cierre pedido por el modelo (motivo MODELO en el EJ_ENVIO). */
  lineaCierreModelo: number | null;
}

export interface EstadoPlataforma {
  linea: number;
  utc: string | null;
  /** El dato sale del cierre de la sesión (EJ_FIN_SESION) y no de un EJ_ESTADO. */
  alTerminar: boolean;
  estado: string | null;
  autorizacion: string | null;
  causas: string[];
  ultimaSync: string | null;
  nivel: number | null;
  meta: string | null;
  equity: string | null;
  equityOrigen: string | null;
  margenPiso: string | null;
  cuentaPrueba: { equity: string | null; saldo: string | null; saldoInicial: string | null } | null;
  riesgo: { baseDia: string | null; racha: number | null; pausa: boolean | null; corte: boolean | null } | null;
  ordenPendiente: { estado: string | null; mercado: string | null; clientOrderId: string | null; orderId: string | null } | null;
  posicion: {
    mercado: string | null; lado: string | null; cantidad: string | null; entrada: string | null;
    estado: string | null; conciliada: boolean | null; positionId: string | null;
  } | null;
  cobertura: Cobertura | null;
  incidentes: string[];
  flujo: string | null;
}

export interface Bloqueo {
  causa: string;
  detalle: string | null;
  persistente: boolean | null;
  linea: number | null;
  utc: string | null;
}

export type ClaseAviso = 'meta_nivel_4' | 'meta' | 'nivel' | 'incidente' | 'cierre_sin_confirmar' | 'emergencia' | 'modelo' | 'ajeno' | 'pendiente';

export interface AvisoEjecucion {
  clase: ClaseAviso;
  titulo: string;
  texto: string;
  tono: Tono;
  linea: number | null;
  utc: string | null;
}

export interface ModeloEjecucion {
  modo: string | null;
  cuenta: string | null;
  sesion: {
    linea: number; utc: string | null; entorno: string | null; version: string | null;
    nivelDeclarado: number | null; venceDeclarado: string | null;
    limites: { riesgo: string | null; nocional: string | null; perdidaDiaria: string | null; reserva: string | null; racha: number | null } | null;
  } | null;
  estado: EstadoPlataforma | null;
  operaciones: OperacionEjecucion[];
  bloqueos: Bloqueo[];
  avisos: AvisoEjecucion[];
  operador: { linea: number; utc: string | null; accion: string | null; origen: string | null; resultado: string | null }[];
  referencia: { linea: number; puntoPartida: string | null; equityReferencia: string | null } | null;
  fin: { linea: number; utc: string | null; nota: string | null } | null;
  /** Operaciones con cierre confirmado, la más reciente primero. */
  cerradas: OperacionEjecucion[];
  /** Suma de los `pnl_neto` de los cierres confirmados. */
  pnlNeto: number;
  /** Línea del diario → operación de ejecución a la que pertenece. */
  porLinea: Map<number, number>;
  eventos: number;
}

function objeto(valor: Json | undefined): { [clave: string]: Json } | null {
  return valor !== null && valor !== undefined && typeof valor === 'object' && !Array.isArray(valor) ? valor : null;
}

/** Decimal o texto del diario, tal cual. Un número se pasa a texto sin redondear. */
function crudo(valor: Json | undefined): string | null {
  if (typeof valor === 'number' && Number.isFinite(valor)) return String(valor);
  return texto(valor);
}

function booleano(valor: Json | undefined): boolean | null {
  return typeof valor === 'boolean' ? valor : null;
}

function lista(valor: Json | undefined): string[] {
  return Array.isArray(valor) ? valor.filter((x): x is string => typeof x === 'string' && x !== '') : [];
}

function pata(valor: Json | undefined): Pata | null {
  const o = objeto(valor);
  if (!o) return null;
  return {
    orderId: texto(o.order_id), precio: crudo(o.precio), cantidad: crudo(o.cantidad), estado: texto(o.estado),
    completa: o.completa === true,
  };
}

function cobertura(valor: Json | undefined): Cobertura | null {
  const o = objeto(valor);
  if (!o) return null;
  return { estado: texto(o.estado), completa: o.completa === true, sl: pata(o.sl), tp: pata(o.tp) };
}

const LADO: Record<string, string> = { buy: 'compra', sell: 'venta' };

export function nombreLado(lado: string | null): string {
  return lado ? LADO[lado] ?? lado : 'lado sin dato';
}

const CAUSAS: Record<string, string> = {
  PAUSA_OPERADOR: 'Entradas pausadas por el operador',
  CIERRE_Y_BLOQUEO: 'Cerrar y bloquear pedido por el operador',
  INCIDENTE_PROTECCION: 'Incidente: exposición sin protección confirmada',
  CIERRE_SIN_CONFIRMAR: 'Cierre sin confirmar',
  TRANSICION_NIVEL: 'Cambio de nivel o de estado de la cuenta',
  ACTIVIDAD_EXTERNA: 'Actividad externa sin conciliar',
  CORTE_INTERNO: 'Corte interno: equity en la reserva sobre el piso',
  META_ALCANZADA: 'Meta del nivel alcanzada',
  CREDENCIAL: 'La plataforma rechazó la credencial o el permiso',
  SIN_MODELO: 'Codex no disponible',
  FILLS_INCOMPLETOS: 'Histórico de fills incompleto',
  DESTINO: 'Destino no permitido',
  RESPUESTA_INCIERTA: 'Respuesta incierta de una entrada',
  SIN_SINCRONIZAR: 'Sin estado conciliado con la plataforma',
  CUENTA_INACTIVA: 'La cuenta no está activa',
  NEGOCIACION_BLOQUEADA: 'La plataforma bloquea la negociación',
  APERTURA_RESTRINGIDA: 'La plataforma restringe abrir exposición',
  SOLO_REDUCCION: 'Cuenta en modo de solo reducción',
  COPIA_ACTIVA: 'Grupo de copia activo',
  PAGO_PENDIENTE: 'Pago pendiente en la cuenta',
  PLATAFORMA_DETENIDA: 'Negociación detenida por la plataforma',
  COMPETENCIA: 'Restricción de competencia',
  NIVEL_INCIERTO: 'Nivel incierto',
  REGLAS_DISTINTAS: 'La cuenta no coincide con las reglas publicadas',
  INFORMACION_CRITICA: 'Falta información crítica',
  FLUJO: 'Flujo de cuenta sin coherencia',
  PAUSA_DIARIA: 'Pausa diaria por pérdida o racha',
  VENCIMIENTO: 'Vencimiento del nivel',
};

/** Nombre legible de una causa de bloqueo. Una causa nueva se muestra con su código. */
export function nombreCausa(causa: string): string {
  return CAUSAS[causa] ?? causa;
}

const INCIDENTES: Record<string, string> = {
  EXPOSICION_SIN_PROTECCION: 'Exposición sin protección confirmada',
  CIERRE_SIN_CONFIRMAR: 'Cierre sin confirmar',
};

export function nombreIncidente(clase: string): string {
  return INCIDENTES[clase] ?? clase;
}

const MOTIVOS_CIERRE: Record<string, string> = {
  MODELO: 'Cierre pedido por el modelo',
  OPERADOR: 'Cierre pedido por el operador',
  STOP: 'Stop nativo',
  OBJETIVO: 'Objetivo nativo',
  EMERGENCIA_SIN_PROTECCION: 'Emergencia: sin protección',
  CIERRE_MANUAL_EXTERNO: 'Cierre manual fuera del ejecutor',
  LIQUIDACION: 'Liquidación',
  SISTEMA: 'Cierre del sistema de la plataforma',
  REVERSION_EXTERNA: 'Reversión externa',
  PLATAFORMA: 'Informado por la plataforma',
  RESERVA: 'Reserva interna',
  CORTE_DIA: 'Corte diario',
  PISO: 'Piso',
};

export function nombreMotivoCierre(motivo: string | null): string {
  return motivo === null ? 'Motivo sin dato' : MOTIVOS_CIERRE[motivo] ?? motivo;
}

const usdCorto = (valor: unknown, signo = false): string => {
  const n = numero(valor);
  if (n === null) return 'sin dato';
  const abs = Math.abs(n).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (n < 0 ? '−USD ' : signo && n > 0 ? '+USD ' : 'USD ') + abs;
};

function estadoDe(linea: number, e: Evento, alTerminar: boolean, previo: EstadoPlataforma | null): EstadoPlataforma {
  const prueba = objeto(e.cuenta_prueba);
  const riesgo = objeto(e.riesgo);
  const pendiente = objeto(e.orden_pendiente);
  const pos = objeto(e.posicion);
  // El cierre de la sesión no repite las cifras de la cuenta: se conservan las del último estado.
  const base = alTerminar ? previo : null;
  // El cierre de la sesión trae las causas pero no el rótulo: con causas, las entradas están bloqueadas.
  const rotulo = texto(e.estado)
    ?? (base?.estado && base.estado !== 'OBSERVANDO' && lista(e.causas).length ? 'BLOQUEADO' : base?.estado ?? null);
  return {
    linea, utc: texto(e.utc), alTerminar,
    estado: rotulo,
    autorizacion: texto(e.autorizacion) ?? base?.autorizacion ?? null,
    causas: lista(e.causas),
    ultimaSync: texto(e.ultima_sync) ?? base?.ultimaSync ?? null,
    nivel: entero(e.nivel) ?? base?.nivel ?? null,
    meta: crudo(e.meta) ?? base?.meta ?? null,
    equity: crudo(e.equity) ?? base?.equity ?? null,
    equityOrigen: texto(e.equity_origen) ?? base?.equityOrigen ?? null,
    margenPiso: crudo(e.margen_piso) ?? base?.margenPiso ?? null,
    cuentaPrueba: prueba
      ? { equity: crudo(prueba.equity), saldo: crudo(prueba.saldo), saldoInicial: crudo(prueba.saldo_inicial) }
      : base?.cuentaPrueba ?? null,
    riesgo: riesgo
      ? { baseDia: crudo(riesgo.base_dia), racha: entero(riesgo.racha), pausa: booleano(riesgo.pausa), corte: booleano(riesgo.corte) }
      : base?.riesgo ?? null,
    ordenPendiente: pendiente
      ? { estado: texto(pendiente.estado), mercado: texto(pendiente.mercado), clientOrderId: texto(pendiente.client_order_id), orderId: texto(pendiente.order_id) }
      : null,
    posicion: pos
      ? {
        mercado: texto(pos.mercado), lado: texto(pos.lado), cantidad: crudo(pos.cantidad), entrada: crudo(pos.entrada),
        estado: texto(pos.estado), conciliada: booleano(pos.conciliada), positionId: texto(pos.position_id),
      }
      : null,
    cobertura: cobertura(e.cobertura),
    incidentes: lista(e.incidentes),
    flujo: texto(e.flujo) ?? base?.flujo ?? null,
  };
}

/**
 * Modelo de ejecución de una sesión. Devuelve null si el diario no registra ejecución
 * externa: ni un evento EJ_ ni un COMIENZO con `solo_simulacion: false`.
 */
export function construirEjecucion(lineas: readonly Linea[], modelo: ModeloSesion): ModeloEjecucion | null {
  const externaPorComienzo = modelo.comienzo?.soloSimulacion === false;
  let eventos = 0;
  let modo: string | null = null;
  let cuenta: string | null = null;
  let sesion: ModeloEjecucion['sesion'] = null;
  let estado: EstadoPlataforma | null = null;
  let referencia: ModeloEjecucion['referencia'] = null;
  let fin: ModeloEjecucion['fin'] = null;
  const operaciones: OperacionEjecucion[] = [];
  const porPropuesta = new Map<string, OperacionEjecucion>();
  const porIntencion = new Map<string, OperacionEjecucion>();
  const porLinea = new Map<number, number>();
  const vigentes = new Map<string, Bloqueo>();
  const avisos: AvisoEjecucion[] = [];
  const operador: ModeloEjecucion['operador'] = [];
  const decisionDe = new Map<string, number>();
  for (const d of modelo.decisiones) if (d.propuestaId) decisionDe.set(d.propuestaId, d.id);

  const nueva = (linea: number, e: Evento): OperacionEjecucion => {
    const propuestaId = texto(e.propuesta_id);
    const op: OperacionEjecucion = {
      id: operaciones.length, propuestaId, intencionId: null, clientOrderId: null, orderId: null,
      decision: propuestaId ? decisionDe.get(propuestaId) ?? null : null,
      mercado: texto(e.mercado), accion: null, stopPb: null, objetivoPb: null, nivel: entero(e.nivel),
      plazoUtc: null, fundamento: null, lineaInicio: linea, utcInicio: texto(e.utc), resultado: 'propuesta',
      etapas: [], envio: null, fills: [], entrada: null, proteccion: null, veto: null, cierre: null,
      lineaCierreModelo: null,
    };
    operaciones.push(op);
    if (propuestaId) porPropuesta.set(propuestaId, op);
    return op;
  };
  /** Busca la operación por identificador. Sin identificador conocido no se enlaza con nada. */
  const buscar = (linea: number, e: Evento, crear: boolean): OperacionEjecucion | null => {
    const intencion = texto(e.intencion_id);
    const propuesta = texto(e.propuesta_id);
    let op = (intencion ? porIntencion.get(intencion) : undefined) ?? (propuesta ? porPropuesta.get(propuesta) : undefined) ?? null;
    if (!op && crear && (intencion || propuesta)) op = nueva(linea, e);
    if (op && intencion && !op.intencionId) {
      op.intencionId = intencion;
      porIntencion.set(intencion, op);
    }
    if (op) op.mercado ??= texto(e.mercado);
    return op;
  };
  const etapa = (op: OperacionEjecucion, clase: ClaseEtapa, linea: number, e: Evento, detalle: string, tono: Tono): void => {
    op.etapas.push({ clase, linea, utc: texto(e.utc), t: segundos(e.utc), detalle, tono });
    porLinea.set(linea, op.id);
  };

  for (const { linea, evento: e } of lineas) {
    const tipo = texto(e.tipo);
    if (!tipo || !esDeEjecucion(tipo)) continue;
    eventos++;
    modo ??= texto(e.modo);
    cuenta ??= texto(e.cuenta);
    const utc = texto(e.utc);

    switch (tipo) {
      case 'EJ_SESION': {
        const l = objeto(e.limites);
        sesion = {
          linea, utc, entorno: texto(e.entorno), version: texto(e.version),
          nivelDeclarado: entero(e.nivel_declarado), venceDeclarado: texto(e.vence_declarado),
          limites: l ? {
            riesgo: crudo(l.riesgo_usd), nocional: crudo(l.nocional_max_usd), perdidaDiaria: crudo(l.perdida_diaria_usd),
            reserva: crudo(l.reserva_usd), racha: entero(l.racha),
          } : null,
        };
        break;
      }
      case 'EJ_ESTADO':
        estado = estadoDe(linea, e, false, estado);
        break;
      case 'EJ_FIN_SESION':
        estado = estadoDe(linea, e, true, estado);
        fin = { linea, utc, nota: texto(e.nota) };
        break;
      case 'EJ_REFERENCIA':
        referencia = { linea, puntoPartida: crudo(e.punto_partida), equityReferencia: crudo(e.equity_referencia) };
        break;
      case 'EJ_BLOQUEO': {
        const causa = texto(e.causa);
        if (causa) vigentes.set(causa, { causa, detalle: texto(e.detalle), persistente: booleano(e.persistente), linea, utc });
        break;
      }
      case 'EJ_DESBLOQUEO': {
        const causa = texto(e.causa);
        if (causa) vigentes.delete(causa);
        break;
      }
      case 'EJ_OPERADOR':
        operador.push({ linea, utc, accion: texto(e.accion), origen: texto(e.origen), resultado: texto(e.resultado) });
        break;
      case 'EJ_META_NIVEL_4':
        avisos.push({
          clase: 'meta_nivel_4', tono: 'acento', linea, utc, titulo: 'Meta del nivel 4 alcanzada',
          texto: texto(e.aviso) ?? 'Revisá en la plataforma la decisión de cobro. AscentLab no la toma.',
        });
        break;
      case 'EJ_META':
        avisos.push({
          clase: 'meta', tono: 'acento', linea, utc,
          titulo: `Meta del nivel ${entero(e.nivel) ?? '?'} alcanzada${e.referencia === true ? ' en la referencia Ascent' : ''}`,
          texto: texto(e.aviso) ?? 'La plataforma resuelve el cambio de nivel.',
        });
        break;
      case 'EJ_NIVEL':
        avisos.push({
          clase: 'nivel', tono: 'alerta', linea, utc, titulo: 'Cambio de nivel o de estado de la cuenta',
          texto: `${texto(e.detalle) ?? 'Transición informada por la plataforma'}. La sesión quedó desarmada y no se rearma sola.`,
        });
        break;
      case 'EJ_MODELO':
        avisos.push({
          clase: 'modelo', tono: 'alerta', linea, utc, titulo: 'Codex no disponible',
          texto: `${texto(e.motivo) ?? 'Sin detalle'} ${texto(e.nota) ?? ''}`.trim(),
        });
        break;
      case 'EJ_AJENO':
        avisos.push({
          clase: 'ajeno', tono: 'alerta', linea, utc, titulo: 'Actividad ajena al ejecutor',
          texto: `${texto(e.nota) ?? 'Ejecución que este ejecutor no originó.'}${texto(e.market_id) ? ` Mercado ${texto(e.market_id)}.` : ''}`,
        });
        break;
      case 'EJ_PROPUESTA': {
        const id = texto(e.propuesta_id);
        const op = (id ? porPropuesta.get(id) : undefined) ?? nueva(linea, e);
        op.accion = texto(e.accion);
        op.mercado = texto(e.mercado) ?? op.mercado;
        op.stopPb = numero(e.stop_pb);
        op.objetivoPb = numero(e.objetivo_pb);
        op.plazoUtc = texto(e.plazo);
        op.fundamento = texto(e.fundamento);
        etapa(op, 'propuesta', linea, e,
          `${op.accion ?? 'Acción sin dato'} en ${op.mercado ?? 'mercado sin dato'} · stop ${op.stopPb ?? 'sin dato'} pb · objetivo ${op.objetivoPb ?? 'sin dato'} pb · una propuesta no es una orden`,
          'acento');
        break;
      }
      case 'EJ_VETO': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const motivo = texto(e.motivo);
        if (e.operacion === 'CIERRE') {
          etapa(op, 'cierre_rechazado', linea, e, motivo ?? 'La plataforma no aceptó el cierre', 'alerta');
          break;
        }
        const donde = texto(e.etapa);
        op.veto = { linea, utc, motivo, etapa: donde, codigo: texto(e.codigo) };
        op.resultado = donde === 'plataforma' ? 'rechazada' : motivo?.includes('vencida') ? 'vencida' : 'vetada';
        const quien = donde === 'plataforma' ? 'Rechazo de la plataforma'
          : donde === 'transporte' ? 'La solicitud no salió de la PC' : 'Veto local, antes de enviar';
        etapa(op, 'veto', linea, e, `${quien} · ${motivo ?? 'motivo sin dato'}`, donde === 'plataforma' ? 'negativo' : 'alerta');
        break;
      }
      case 'EJ_ENVIO': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const operacion = texto(e.operacion);
        if (operacion === 'CIERRE') {
          if (e.motivo === 'MODELO') op.lineaCierreModelo = linea;
          if (op.resultado !== 'cerrada') op.resultado = 'cerrando';
          etapa(op, 'cierre_enviado', linea, e,
            `${nombreMotivoCierre(texto(e.motivo))} · cantidad ${crudo(e.cantidad) ?? 'sin dato'} · todavía sin confirmar`, 'neutro');
        } else if (operacion === 'CANCELACION') {
          etapa(op, 'cancelacion', linea, e, 'Cancelación de la entrada propia enviada. Cancelar no prueba que no hubo fill.', 'neutro');
        } else {
          op.clientOrderId = texto(e.client_order_id) ?? op.clientOrderId;
          op.envio = {
            linea, utc, cantidad: crudo(e.cantidad), precioEsperado: crudo(e.precio_esperado), stop: crudo(e.stop),
            objetivo: crudo(e.objetivo), riesgo: crudo(e.riesgo_estimado), nocional: crudo(e.nocional),
            fuenteDisparo: texto(e.fuente_disparo),
          };
          op.resultado = 'enviada';
          etapa(op, 'envio', linea, e,
            `Orden de mercado de ${nombreLado(texto(e.lado))} · cantidad ${op.envio.cantidad ?? 'sin dato'} · stop ${op.envio.stop ?? 'sin dato'} · objetivo ${op.envio.objetivo ?? 'sin dato'} · riesgo estimado ${usdCorto(op.envio.riesgo)}`,
            'neutro');
        }
        break;
      }
      case 'EJ_ACEPTACION': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const orden = texto(e.order_id);
        const plataforma = texto(e.estado_plataforma);
        if (e.operacion === 'CIERRE') {
          etapa(op, 'cierre_aceptado', linea, e,
            `Orden de cierre ${orden ?? 'sin identificador'} aceptada (${plataforma ?? 'estado sin dato'}) · falta el fill`, 'neutro');
        } else {
          op.orderId = orden ?? op.orderId;
          op.clientOrderId ??= texto(e.client_order_id);
          if (op.resultado === 'enviada' || op.resultado === 'incierta' || op.resultado === 'propuesta') op.resultado = 'aceptada';
          etapa(op, 'aceptacion', linea, e,
            `Orden ${orden ?? 'sin identificador'} aceptada (${plataforma ?? 'estado sin dato'}) · aceptación no es ejecución`, 'neutro');
        }
        break;
      }
      case 'EJ_INCIERTA': {
        const op = buscar(linea, e, true);
        if (!op) break;
        op.resultado = 'incierta';
        op.clientOrderId ??= texto(e.client_order_id);
        etapa(op, 'incierta', linea, e, texto(e.motivo) ?? 'Sin respuesta confirmada. Se busca la orden existente.', 'alerta');
        break;
      }
      case 'EJ_RECUPERADA': {
        const op = buscar(linea, e, true);
        if (!op) break;
        op.orderId = texto(e.order_id) ?? op.orderId;
        if (op.resultado === 'incierta' || op.resultado === 'enviada') op.resultado = 'aceptada';
        etapa(op, 'recuperada', linea, e,
          `Orden existente ${op.orderId ?? 'sin identificador'} hallada por su identificador. No se envió otra.`, 'positivo');
        break;
      }
      case 'EJ_SIN_EFECTO': {
        const op = buscar(linea, e, true);
        if (!op) break;
        op.resultado = 'sin_efecto';
        etapa(op, 'sin_efecto', linea, e, texto(e.motivo) ?? 'La plataforma no registra la orden.', 'neutro');
        break;
      }
      case 'EJ_FILL_PARCIAL':
      case 'EJ_FILL_TOTAL': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const total = tipo === 'EJ_FILL_TOTAL';
        const papel = texto(e.papel);
        const fillId = texto(e.fill_id);
        const fill: FillEjecucion = {
          linea, utc, t: segundos(e.utc), fillId, papel, rol: texto(e.rol), total, precio: crudo(e.precio),
          cantidad: crudo(e.cantidad), comision: crudo(e.comision),
        };
        const cuanto = `${fill.cantidad ?? 'cantidad sin dato'} a ${fill.precio ?? 'precio sin dato'}`;
        if (papel === 'ENTRADA') {
          // El mismo fill total puede figurar como resumen de la orden y como ejecución con id: una sola etapa.
          const previa = op.etapas.findIndex((x) => x.clase === 'fill_total');
          const repetido = total && previa >= 0 && op.fills.some((f) => f.papel === 'ENTRADA' && f.total && (f.fillId === null || fillId === null || f.fillId === fillId));
          if (repetido) {
            porLinea.set(linea, op.id);
            if (fillId) {
              const i = op.fills.findIndex((f) => f.papel === 'ENTRADA' && f.total);
              op.fills[i] = fill;
            }
            break;
          }
          op.fills.push(fill);
          op.orderId = texto(e.order_id) ?? op.orderId;
          if (total) {
            op.entrada = { linea, utc, t: fill.t, cantidad: crudo(e.acumulado) ?? fill.cantidad, precio: fill.precio };
            if (!['protegida', 'cerrando', 'cerrada', 'cierre_sin_confirmar'].includes(op.resultado)) op.resultado = 'llena';
            etapa(op, 'fill_total', linea, e, `Entrada ejecutada por completo · ${cuanto} · falta confirmar la protección`, 'acento');
          } else {
            op.entrada ??= { linea, utc, t: fill.t, cantidad: crudo(e.acumulado) ?? fill.cantidad, precio: fill.precio };
            if (!['protegida', 'cerrando', 'cerrada', 'cierre_sin_confirmar'].includes(op.resultado)) op.resultado = 'parcial';
            etapa(op, 'fill_parcial', linea, e,
              `Ejecución parcial · ${cuanto} · acumulado ${crudo(e.acumulado) ?? 'sin dato'} de ${crudo(e.pedida) ?? 'sin dato'}`, 'alerta');
          }
        } else if (papel === 'CIERRE') {
          op.fills.push(fill);
          etapa(op, 'cierre_fill', linea, e, `${total ? 'Cierre ejecutado' : 'Cierre ejecutado en parte'} · ${cuanto} · falta la confirmación de posición cero`, 'neutro');
        } else {
          op.fills.push(fill);
          const rol = fill.rol === 'stop_loss' ? 'stop nativo' : fill.rol === 'take_profit' ? 'objetivo nativo' : 'salida nativa';
          etapa(op, 'salida_fill', linea, e, `Se ejecutó el ${rol}${total ? '' : ' en parte'} · ${cuanto}`, fill.rol === 'stop_loss' ? 'negativo' : 'neutro');
        }
        break;
      }
      case 'EJ_PROTECCION': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const clase = texto(e.estado);
        const c: Cobertura = { estado: clase, completa: clase === 'CONFIRMADA' || clase === 'RESTABLECIDA', sl: pata(e.sl), tp: pata(e.tp) };
        op.proteccion = { ...c, linea, utc };
        const patas = `stop ${c.sl?.precio ?? 'ausente'} × ${c.sl?.cantidad ?? '0'} · objetivo ${c.tp?.precio ?? 'ausente'} × ${c.tp?.cantidad ?? '0'}`;
        const abierta = !['cerrando', 'cerrada', 'cierre_sin_confirmar'].includes(op.resultado);
        if (clase === 'CONFIRMADA') {
          if (abierta) op.resultado = 'protegida';
          etapa(op, 'proteccion_confirmada', linea, e, `Stop y objetivo nativos confirmados por la plataforma · ${patas}`, 'positivo');
        } else if (clase === 'RESTABLECIDA') {
          if (abierta) op.resultado = 'protegida';
          etapa(op, 'proteccion_restablecida', linea, e, `Protección vuelta a colocar y confirmada · ${patas}`, 'positivo');
        } else {
          if (abierta) op.resultado = 'sin_proteccion';
          etapa(op, 'proteccion_faltante', linea, e,
            `${clase === 'PARCIAL' ? 'Cobertura parcial' : 'Sin cobertura'} · expuesto ${crudo(e.cantidad_expuesta) ?? 'sin dato'} · protegido ${crudo(e.cantidad_protegida) ?? '0'} · ${patas}`,
            'negativo');
        }
        break;
      }
      case 'EJ_EMERGENCIA': {
        const op = buscar(linea, e, true);
        const accion = texto(e.accion);
        const que = accion === 'RESTABLECER_PROTECCION' ? 'Restablecer la protección'
          : accion === 'CERRAR' ? 'Cerrar la exposición gestionada'
            : accion === 'ALERTA_MANUAL' ? 'Intervención manual necesaria' : accion ?? 'Acción sin dato';
        const resultado = texto(e.resultado) ?? 'resultado sin dato';
        if (op) etapa(op, 'emergencia', linea, e, `${que} · ${resultado}`, accion === 'ALERTA_MANUAL' ? 'negativo' : 'alerta');
        if (accion === 'ALERTA_MANUAL') {
          avisos.push({ clase: 'emergencia', tono: 'negativo', linea, utc, titulo: 'Intervención manual necesaria', texto: resultado });
        }
        break;
      }
      case 'EJ_SALIDA_NATIVA': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const rol = e.rol === 'stop_loss' ? 'Stop nativo' : e.rol === 'take_profit' ? 'Objetivo nativo' : 'Salida nativa';
        etapa(op, 'salida_nativa', linea, e, `${rol} ${texto(e.estado) ?? 'sin estado'}${texto(e.motivo) ? ` (${texto(e.motivo)})` : ''}`, 'alerta');
        break;
      }
      case 'EJ_CIERRE': {
        const op = buscar(linea, e, true);
        if (!op) break;
        const confirmado = e.estado === 'CONFIRMADO';
        op.cierre = {
          linea, utc, t: segundos(e.utc), confirmado, motivo: texto(e.motivo), pnlNeto: crudo(e.pnl_neto), saldo: crudo(e.saldo),
          equityReferencia: crudo(e.equity_referencia), aviso: texto(e.aviso) ?? texto(e.detalle),
        };
        if (confirmado) {
          op.resultado = 'cerrada';
          // El tono dice que el cierre quedó confirmado. Que haya sido ganancia o pérdida va en el texto.
          etapa(op, 'cierre_confirmado', linea, e,
            `Posición cero confirmada por la plataforma · ${nombreMotivoCierre(texto(e.motivo))} · PnL neto ${usdCorto(e.pnl_neto, true)}`,
            'positivo');
        } else {
          op.resultado = 'cierre_sin_confirmar';
          etapa(op, 'cierre_sin_confirmar', linea, e,
            `${texto(e.detalle) ?? 'La plataforma no confirmó el cierre'} · las protecciones siguen puestas`, 'negativo');
        }
        break;
      }
      default:
        break;      // EJ_CONCILIACION, EJ_FLUJO, EJ_RIESGO y tipos futuros: solo cronología
    }
  }

  if (eventos === 0 && !externaPorComienzo) return null;
  modo ??= modelo.comienzo?.soloSimulacion === false ? modelo.comienzo.modo : null;

  // ── Bloqueos vigentes: manda la última foto del estado; el detalle sale del EJ_BLOQUEO ─
  const causas = estado ? estado.causas : [...vigentes.keys()];
  const bloqueos: Bloqueo[] = causas.map((causa) =>
    vigentes.get(causa) ?? { causa, detalle: null, persistente: null, linea: null, utc: null });

  // ── Avisos derivados del último estado ────────────────────────────────────────────────
  for (const clase of estado?.incidentes ?? []) {
    if (clase === 'CIERRE_SIN_CONFIRMAR') continue;       // se informa más abajo, con su operación
    avisos.push({
      clase: 'incidente', tono: 'negativo', linea: estado?.linea ?? null, utc: estado?.utc ?? null,
      titulo: `Incidente abierto: ${nombreIncidente(clase)}`,
      texto: 'Requiere revisión. Para intervenir abrí EJECUCION.cmd en esta PC o revisá la cuenta en la plataforma.',
    });
  }
  const sinConfirmar = operaciones.filter((o) => o.resultado === 'cierre_sin_confirmar');
  for (const o of sinConfirmar) {
    avisos.push({
      clase: 'cierre_sin_confirmar', tono: 'negativo', linea: o.cierre?.linea ?? null, utc: o.cierre?.utc ?? null,
      titulo: 'Cierre sin confirmar',
      texto: `${o.mercado ?? 'Mercado sin dato'}: ${o.cierre?.aviso ?? 'La plataforma no confirmó posición cero.'} Las protecciones nativas siguen puestas.`,
    });
  }
  if (sinConfirmar.length === 0 && (estado?.incidentes ?? []).includes('CIERRE_SIN_CONFIRMAR')) {
    avisos.push({
      clase: 'cierre_sin_confirmar', tono: 'negativo', linea: estado?.linea ?? null, utc: estado?.utc ?? null,
      titulo: 'Cierre sin confirmar', texto: 'La plataforma no confirmó posición cero. Revisá la cuenta en la plataforma.',
    });
  }
  if (fin && estado?.alTerminar && (estado.posicion || estado.ordenPendiente)) {
    avisos.push({
      clase: 'pendiente', tono: 'alerta', linea: fin.linea, utc: fin.utc, titulo: 'La sesión terminó con exposición u órdenes pendientes',
      texto: fin.nota ?? 'Las protecciones nativas siguen puestas. Para cerrar abrí EJECUCION.cmd en esta PC.',
    });
  }

  const cerradas = operaciones.filter((o) => o.cierre?.confirmado).reverse();
  const pnlNeto = cerradas.reduce((s, o) => s + (numero(o.cierre?.pnlNeto) ?? 0), 0);

  return {
    modo, cuenta, sesion, estado, operaciones, bloqueos, avisos, operador, referencia, fin, cerradas, pnlNeto,
    porLinea, eventos,
  };
}

// ── Decisión de Codex en una sesión externa ───────────────────────────────────────────────

export interface DecisionExterna {
  etiqueta: string;
  tono: Tono;
  explicacion: string;
  operacion: number | null;
}

/**
 * Qué pasó con una decisión en una sesión externa. LONG y SHORT se vinculan por
 * `propuesta_id`. CERRAR no lleva identificador en el diario: se enlaza solo con un envío
 * de cierre pedido por el modelo escrito entre esta decisión y la siguiente.
 */
export function decisionExterna(ej: ModeloEjecucion, m: ModeloSesion, id: number): DecisionExterna | null {
  const d = m.decisiones[id];
  if (!d) return null;
  if (d.soloLectura === true) {
    return {
      etiqueta: 'Solo lectura', tono: 'acento', operacion: null,
      explicacion: 'Consulta de verificación. La propuesta quedó registrada y no se envía nada a la plataforma.',
    };
  }
  if (d.estado === 'descartada') {
    return {
      etiqueta: 'Descartada', tono: 'alerta', operacion: null,
      explicacion: `La respuesta llegó fuera de plazo y no se envió. Motivo registrado: ${d.motivo ?? 'sin dato'}.`,
    };
  }
  if (d.accion === 'ESPERAR') {
    // Había exposición propia si una entrada ya ejecutada no tenía todavía su cierre confirmado.
    const abierta = ej.operaciones.some((o) => o.entrada !== null && o.entrada.linea < d.linea
      && !(o.cierre?.confirmado && o.cierre.linea < d.linea));
    return {
      etiqueta: 'Sin orden que enviar', tono: 'neutro', operacion: null,
      explicacion: abierta
        ? 'Codex decidió mantener la posición. No hay ninguna orden que enviar.'
        : 'Codex decidió no entrar. No hay ninguna orden que enviar.',
    };
  }
  if (d.accion === 'CERRAR') {
    const siguiente = m.decisiones[id + 1]?.linea ?? Infinity;
    const op = ej.operaciones.find((o) => o.lineaCierreModelo !== null && o.lineaCierreModelo > d.linea && o.lineaCierreModelo < siguiente);
    if (!op) {
      return {
        etiqueta: 'Sin cierre registrado', tono: 'neutro', operacion: null,
        explicacion: 'El diario no registra un envío de cierre para esta decisión. Una instrucción CERRAR no demuestra un cierre.',
      };
    }
    if (op.cierre?.confirmado) {
      const pedido = op.cierre.motivo === 'MODELO';
      return {
        etiqueta: 'Cierre confirmado', tono: 'positivo', operacion: op.id,
        explicacion: pedido
          ? 'La plataforma confirmó posición cero después del cierre pedido por el modelo.'
          : `La plataforma confirmó posición cero con otro motivo: ${nombreMotivoCierre(op.cierre.motivo)}.`,
      };
    }
    return {
      etiqueta: ETIQUETA_RESULTADO[op.resultado], tono: TONO_RESULTADO[op.resultado], operacion: op.id,
      explicacion: 'El cierre se envió y la plataforma todavía no confirmó posición cero. Enviar un cierre no es un cierre confirmado.',
    };
  }
  const op = d.propuestaId ? ej.operaciones.find((o) => o.propuestaId === d.propuestaId) ?? null : null;
  if (!op) {
    return {
      etiqueta: 'Sin ejecución confirmada', tono: 'neutro', operacion: null,
      explicacion: 'El diario no vincula esta decisión con una propuesta de ejecución. No hay evidencia de envío.',
    };
  }
  const explicaciones: Record<ResultadoOperacion, string> = {
    propuesta: 'La propuesta quedó registrada. Todavía no se envió ninguna orden.',
    vetada: `No se envió ninguna orden. ${op.veto?.motivo ? `Motivo registrado: ${op.veto.motivo}.` : ''}`.trim(),
    vencida: `Pasó el plazo de envío y no se envió nada. ${op.veto?.motivo ? `Motivo registrado: ${op.veto.motivo}.` : ''}`.trim(),
    rechazada: `La plataforma rechazó la entrada y no hay posición. ${op.veto?.motivo ? `Motivo registrado: ${op.veto.motivo}.` : ''}`.trim(),
    enviada: 'La orden se envió y todavía no hay acuse de la plataforma.',
    aceptada: 'La plataforma aceptó la orden. Aceptación no es ejecución: falta el fill.',
    incierta: 'No hay respuesta confirmada. Se busca la orden existente por su identificador y no se envía otra.',
    parcial: 'La entrada se ejecutó en parte. Las entradas quedan bloqueadas hasta completar y confirmar la protección.',
    llena: 'La entrada se ejecutó por completo. Falta confirmar el stop y el objetivo nativos.',
    protegida: 'La entrada se ejecutó y la plataforma confirmó el stop y el objetivo nativos.',
    sin_proteccion: 'Hay exposición sin protección confirmada. La política de emergencia actúa sin esperar a Codex.',
    cerrando: 'Se envió el cierre y la plataforma todavía no confirmó posición cero.',
    cerrada: `La plataforma confirmó el cierre. ${nombreMotivoCierre(op.cierre?.motivo ?? null)} · PnL neto ${usdCorto(op.cierre?.pnlNeto, true)}.`,
    cierre_sin_confirmar: 'El cierre no se pudo confirmar. Las protecciones nativas siguen puestas.',
    sin_efecto: 'La plataforma no registra la orden. No se reenvió.',
  };
  return {
    etiqueta: ETIQUETA_RESULTADO[op.resultado], tono: TONO_RESULTADO[op.resultado], operacion: op.id,
    explicacion: explicaciones[op.resultado],
  };
}

// ── Indicador «Posición» de la cabecera ───────────────────────────────────────────────────

/** Texto del indicador de posición en una sesión externa. Nunca habla de una posición simulada. */
export function estadoPosicionExterna(ej: ModeloEjecucion): { titulo: string; breve: string; detalle: string; tono: Tono } {
  const e = ej.estado;
  if (!e) return { titulo: 'Sin estado conciliado', breve: 'plataforma', detalle: 'El diario todavía no trae un estado de la plataforma', tono: 'neutro' };
  const cuando = e.alTerminar ? ' al cierre de la sesión' : '';
  if (e.posicion) {
    const completa = e.cobertura?.completa === true;
    return {
      titulo: `${e.posicion.lado ?? 'Posición'} ${e.posicion.mercado ?? ''}`.trim(),
      breve: completa ? 'SL/TP confirmados' : 'cobertura incompleta',
      detalle: `Posición informada por la plataforma${cuando} · cobertura ${completa ? 'completa' : 'incompleta'}`,
      tono: completa ? 'acento' : 'negativo',
    };
  }
  if (e.ordenPendiente) {
    return {
      titulo: 'Orden pendiente', breve: e.ordenPendiente.mercado ?? '', tono: 'alerta',
      detalle: `Entrada ${e.ordenPendiente.estado ?? 'sin estado'} en la plataforma${cuando}. Todavía sin ejecución confirmada.`,
    };
  }
  return {
    titulo: 'Sin posición gestionada', breve: 'plataforma', tono: 'neutro',
    detalle: `La última foto del estado no informa una posición abierta por AscentLab${cuando}`,
  };
}

// ── Cronología ────────────────────────────────────────────────────────────────────────────

/** Título, detalle y categoría de un evento EJ_ para la cronología. No interpreta de más. */
export function describirEjecucion(base: ItemCronologia, e: Evento): ItemCronologia {
  const tipo = base.tipo;
  const con = (categoria: Categoria, tono: Tono, titulo: string, detalle: string): ItemCronologia =>
    ({ ...base, categoria, tono, titulo, detalle });
  const mercado = texto(e.mercado);
  switch (tipo) {
    case 'EJ_SESION':
      return con('sistema', 'neutro', `Sesión de ejecución ${texto(e.modo) ?? ''}`.trim(),
        `Cuenta ${texto(e.cuenta) ?? 'sin dato'} · ${texto(e.autorizacion) ?? 'autorización sin dato'}`);
    case 'EJ_ESTADO':
      return con('estado', 'neutro', `Estado ${texto(e.estado) ?? 'sin dato'}`,
        lista(e.causas).length ? `Causas: ${lista(e.causas).map(nombreCausa).join(' · ')}` : 'Sin bloqueos');
    case 'EJ_CONCILIACION':
      return con('estado', e.resultado === 'OK' ? 'neutro' : 'alerta', `Conciliación ${texto(e.resultado) ?? ''}`.trim(),
        `${texto(e.motivo) ?? 'motivo sin dato'} · ${entero(e.posiciones) ?? 0} posiciones · ${entero(e.ordenes) ?? 0} órdenes`);
    case 'EJ_FLUJO':
      return con('estado', e.estado === 'AL_DIA' ? 'neutro' : 'alerta', 'Flujo de cuenta',
        e.estado === 'AL_DIA' ? 'Al día' : `Sin coherencia · ${texto(e.causa) ?? 'causa sin dato'}`);
    case 'EJ_REFERENCIA':
      return con('estado', 'neutro', 'Referencia Ascent', texto(e.nota) ?? '');
    case 'EJ_RIESGO':
      return e.motivo === 'DIA_NUEVO'
        ? con('estado', 'neutro', 'Nuevo día UTC', `Base del día ${usdCorto(e.base_dia)}`)
        : con('sistema', 'alerta', `Corte interno · ${nombreMotivoCierre(texto(e.motivo))}`, `Equity de referencia ${usdCorto(e.equity_referencia)}`);
    case 'EJ_BLOQUEO':
      return con('sistema', 'alerta', `Entradas bloqueadas · ${nombreCausa(texto(e.causa) ?? 'causa sin dato')}`,
        `${texto(e.detalle) ?? ''}${e.persistente === true ? ' · solo lo levanta el operador' : ''}`.trim());
    case 'EJ_DESBLOQUEO':
      return con('sistema', 'neutro', `Bloqueo levantado · ${nombreCausa(texto(e.causa) ?? 'causa sin dato')}`, '');
    case 'EJ_OPERADOR':
      return con('sistema', 'acento', `Operador · ${texto(e.accion) ?? 'acción sin dato'}`, texto(e.resultado) ?? '');
    case 'EJ_MODELO':
      return con('sistema', 'alerta', 'Codex no disponible', texto(e.motivo) ?? '');
    case 'EJ_FIN_SESION':
      return con('sistema', objeto(e.posicion) || objeto(e.orden_pendiente) ? 'alerta' : 'neutro', 'Fin de la sesión de ejecución', texto(e.nota) ?? '');
    case 'EJ_NIVEL':
      return con('nivel', 'alerta', 'Cambio de nivel o de estado de la cuenta', texto(e.detalle) ?? '');
    case 'EJ_META':
      return con('nivel', 'positivo', `Meta del nivel ${entero(e.nivel) ?? '?'} alcanzada`, texto(e.aviso) ?? '');
    case 'EJ_META_NIVEL_4':
      return con('nivel', 'positivo', 'Meta del nivel 4 alcanzada', texto(e.aviso) ?? 'Revisá la decisión de cobro en la plataforma.');
    case 'EJ_PROPUESTA':
      return con('decision', 'acento', `Propuesta de ejecución · ${texto(e.accion) ?? ''} ${mercado ?? ''}`.trim(),
        `Registrada, sin enviar · stop ${numero(e.stop_pb) ?? 'sin dato'} pb · objetivo ${numero(e.objetivo_pb) ?? 'sin dato'} pb`);
    case 'EJ_VETO':
      return con('rechazo', e.etapa === 'plataforma' ? 'negativo' : 'alerta',
        e.operacion === 'CIERRE' ? 'Cierre no aceptado' : e.etapa === 'plataforma' ? 'Rechazo de la plataforma' : 'Veto antes de enviar',
        texto(e.motivo) ?? 'Motivo sin dato');
    case 'EJ_SIN_EFECTO':
      return con('rechazo', 'neutro', 'Entrada sin efecto en la plataforma', texto(e.motivo) ?? '');
    case 'EJ_ENVIO': {
      const que = e.operacion === 'CIERRE' ? 'Cierre enviado' : e.operacion === 'CANCELACION' ? 'Cancelación enviada' : 'Entrada enviada';
      return con('ejecucion', 'neutro', `${que}${mercado ? ` · ${mercado}` : ''}`,
        e.operacion === 'CIERRE' ? nombreMotivoCierre(texto(e.motivo))
          : e.operacion === 'CANCELACION' ? 'Cancelar no prueba que no hubo fill'
            : `${nombreLado(texto(e.lado))} ${crudo(e.cantidad) ?? ''} · stop ${crudo(e.stop) ?? 'sin dato'} · objetivo ${crudo(e.objetivo) ?? 'sin dato'}`);
    }
    case 'EJ_ACEPTACION':
      return con('ejecucion', 'neutro', e.operacion === 'CIERRE' ? 'Cierre aceptado · sin fill' : 'Aceptación · sin ejecución',
        `Orden ${texto(e.order_id) ?? 'sin identificador'} · ${texto(e.estado_plataforma) ?? 'estado sin dato'}`);
    case 'EJ_INCIERTA':
      return con('ejecucion', 'alerta', 'Respuesta incierta', texto(e.motivo) ?? '');
    case 'EJ_RECUPERADA':
      return con('ejecucion', 'positivo', 'Orden existente recuperada', `Orden ${texto(e.order_id) ?? 'sin identificador'} · no se envió otra`);
    case 'EJ_FILL_PARCIAL':
    case 'EJ_FILL_TOTAL': {
      const papel = e.papel === 'ENTRADA' ? 'de la entrada' : e.papel === 'CIERRE' ? 'del cierre' : 'de una salida nativa';
      return con('ejecucion', tipo === 'EJ_FILL_TOTAL' ? 'acento' : 'alerta', `${tipo === 'EJ_FILL_TOTAL' ? 'Fill total' : 'Fill parcial'} ${papel}`,
        `${crudo(e.cantidad) ?? 'cantidad sin dato'} a ${crudo(e.precio) ?? 'precio sin dato'}${mercado ? ` · ${mercado}` : ''}`);
    }
    case 'EJ_PROTECCION': {
      const estado = texto(e.estado);
      const bien = estado === 'CONFIRMADA' || estado === 'RESTABLECIDA';
      return con('ejecucion', bien ? 'positivo' : 'negativo',
        estado === 'CONFIRMADA' ? 'Protección confirmada' : estado === 'RESTABLECIDA' ? 'Protección restablecida'
          : estado === 'PARCIAL' ? 'Protección parcial' : 'Protección faltante',
        `Cantidad protegida ${crudo(e.cantidad_protegida) ?? 'sin dato'}${mercado ? ` · ${mercado}` : ''}`);
    }
    case 'EJ_EMERGENCIA':
      return con('ejecucion', e.accion === 'ALERTA_MANUAL' ? 'negativo' : 'alerta', `Emergencia · ${texto(e.accion) ?? 'acción sin dato'}`, texto(e.resultado) ?? '');
    case 'EJ_SALIDA_NATIVA':
      return con('ejecucion', 'alerta', `Salida nativa ${texto(e.estado) ?? ''}`.trim(), `${texto(e.rol) ?? 'rol sin dato'}${texto(e.motivo) ? ` · ${texto(e.motivo)}` : ''}`);
    case 'EJ_CIERRE': {
      const pnl = numero(e.pnl_neto);
      return e.estado === 'CONFIRMADO'
        ? con('ejecucion', pnl === null ? 'neutro' : pnl < 0 ? 'negativo' : 'positivo', `Cierre confirmado${mercado ? ` · ${mercado}` : ''}`,
          `${nombreMotivoCierre(texto(e.motivo))} · PnL neto ${usdCorto(e.pnl_neto, true)}`)
        : con('ejecucion', 'negativo', `Cierre sin confirmar${mercado ? ` · ${mercado}` : ''}`, texto(e.aviso) ?? texto(e.detalle) ?? '');
    }
    case 'EJ_AJENO':
      return con('ejecucion', 'alerta', 'Ejecución ajena al ejecutor', texto(e.nota) ?? '');
    default:
      return con('sistema', 'neutro', `Evento de ejecución «${tipo}»`, 'Tipo posterior a este panel. Se muestra sin interpretar.');
  }
}

/** Hora corta de Buenos Aires de una etapa, para textos compuestos. */
export function horaEtapa(etapa: Etapa): string {
  return etapa.t === null ? 'sin hora' : horaDeSegundos(etapa.t);
}

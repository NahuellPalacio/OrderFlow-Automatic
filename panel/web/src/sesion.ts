// Textos de estado. Tres cosas distintas que nunca se mezclan en un mismo indicador:
// la conexión del panel, la actividad de la sesión y la posición simulada.

import type { EstadoDiario } from './almacen';
import { hace, horaDeSegundos, nombreEstado } from './formato';
import { ACCIONES_ENTRADA, type Decision, type ModeloSesion, type Tono } from './modelo';
import type { FichaSesion } from './tipos';
import type { Conexion } from './usos';

/** El piloto escribe MARCAS una vez por minuto. Pasado este margen ya no se lo da por activo. */
export const UMBRAL_ACTIVA_S = 150;

export interface Estado {
  titulo: string;
  /** Complemento de pocas palabras para el indicador de la cabecera. */
  breve: string;
  detalle: string;
  tono: Tono;
  vivo?: boolean;
}

const TONO_FINAL: Record<string, Tono> = {
  IA_VERIFICADA: 'positivo', DATOS_OK: 'positivo', FIN_DE_PRUEBA: 'neutro', COBRO_SIMULADO: 'positivo',
  META_FINAL: 'positivo', DATOS_AGOTADOS: 'alerta', DECISIONES_AGOTADAS: 'alerta', INTERRUMPIDO: 'alerta',
  ESCANER_OK: 'positivo', ESCANER_SIN_CANDIDATOS: 'alerta',
  PISO: 'negativo', VENCIMIENTO: 'negativo', CORTE_INTERNO: 'negativo',
};

function clase(nombre: string | null): string {
  if (nombre === 'KeyboardInterrupt') return 'Detenida con Ctrl+C (KeyboardInterrupt)';
  return nombre ?? 'Clase sin dato';
}

export function estadoPanel(conexion: Conexion, ultimaRespuesta: number | null, ahora: number): Estado {
  if (conexion === 'conectado') return { titulo: 'Conectado', breve: '127.0.0.1', detalle: 'Monitor local en 127.0.0.1', tono: 'positivo' };
  if (conexion === 'conectando') return { titulo: 'Conectando', breve: 'esperando', detalle: 'Esperando al monitor local', tono: 'neutro' };
  const sin = ultimaRespuesta === null ? null : Math.round((ahora - ultimaRespuesta) / 1000);
  return {
    titulo: 'Sin conexión', tono: 'negativo', breve: sin === null ? 'reintentando' : hace(sin),
    detalle: sin === null ? 'El monitor no responde. Reintentando.' : `Última respuesta ${hace(sin)}. Reintentando.`,
  };
}

export function estadoDatos(estado: EstadoDiario | null, ausente: boolean): Estado {
  if (ausente) return { titulo: 'No disponible', breve: 'diario ausente', detalle: 'La sesión ya no está en la carpeta', tono: 'negativo' };
  if (!estado || !estado.cargado || !estado.meta) return { titulo: 'Leyendo', breve: 'instantánea', detalle: 'Cargando la instantánea del diario', tono: 'neutro' };
  const n = estado.meta.lineasArchivo;
  const lineas = `${n} línea${n === 1 ? '' : 's'} leída${n === 1 ? '' : 's'}`;
  if (estado.advertencias.length) {
    const cuales = estado.advertencias.slice(0, 4).map((a) => a.linea).join(', ');
    return {
      titulo: `${estado.advertencias.length} línea${estado.advertencias.length === 1 ? '' : 's'} ilegible${estado.advertencias.length === 1 ? '' : 's'}`,
      detalle: `Omitida${estado.advertencias.length === 1 ? '' : 's'}: línea ${cuales}${estado.advertencias.length > 4 ? '…' : ''}. ${lineas}.`,
      tono: 'alerta', breve: 'omitidas',
    };
  }
  if (estado.meta.bytesParciales > 0) {
    return { titulo: 'Línea incompleta', breve: 'en espera', detalle: `${estado.meta.bytesParciales} bytes en espera del próximo ciclo. ${lineas}.`, tono: 'alerta' };
  }
  if (estado.reinicios > 0) {
    return { titulo: 'Recargado', breve: `${n} líneas`, detalle: `${estado.motivoReinicio ?? 'El archivo cambió'}. ${lineas}.`, tono: 'alerta' };
  }
  return { titulo: 'Al día', breve: `${n} línea${n === 1 ? '' : 's'}`, detalle: lineas, tono: 'positivo' };
}

export function estadoSesion(m: ModeloSesion, estado: EstadoDiario | null): Estado {
  if (!estado || !estado.cargado) return { titulo: 'Leyendo', breve: '', detalle: 'Todavía sin datos de la sesión', tono: 'neutro' };
  if (m.resumen) {
    return {
      titulo: nombreEstado(m.resumen.estado), tono: TONO_FINAL[m.resumen.estado ?? ''] ?? 'neutro', breve: 'finalizada',
      detalle: m.posicion || m.resumen.posicionAbierta ? 'Sesión finalizada con una posición simulada pendiente' : 'Sesión finalizada',
    };
  }
  if (m.interrumpido) return { titulo: 'Interrumpida', breve: m.interrumpido.clase === 'KeyboardInterrupt' ? 'Ctrl+C' : m.interrumpido.clase ?? '', detalle: clase(m.interrumpido.clase), tono: 'alerta' };
  if (m.finalMotor) {
    return { titulo: nombreEstado(m.finalMotor.tipo), breve: 'sin resumen', detalle: 'Final del motor, sin resumen en el diario', tono: TONO_FINAL[m.finalMotor.tipo] ?? 'neutro' };
  }
  const seg = estado.meta?.segundosSinCambios ?? null;
  if (m.total === 0) return { titulo: 'Diario vacío', breve: '', detalle: 'Todavía no hay eventos escritos', tono: 'neutro' };
  if (seg !== null && seg <= UMBRAL_ACTIVA_S) {
    return { titulo: 'En curso', breve: `escribió ${hace(seg)}`, detalle: `Última escritura ${hace(seg)}`, tono: 'acento', vivo: true };
  }
  // Un archivo quieto no dice si el agente está pensando: solo que no hubo escrituras.
  return { titulo: 'Sin novedades', breve: hace(seg), detalle: `Última escritura ${hace(seg)}. Sin cierre registrado.`, tono: 'alerta' };
}

export function estadoPosicion(m: ModeloSesion): Estado {
  if (m.posicion) {
    const fin = m.resumen || m.interrumpido ? ' · pendiente al terminar la sesión' : '';
    return { titulo: `${m.posicion.lado ?? 'Posición'} ${m.posicion.mercado ?? ''}`.trim(), breve: 'abierta', detalle: `Posición simulada abierta${fin}`, tono: 'acento' };
  }
  if (m.resumen?.posicionAbierta === true) return { titulo: 'Abierta', breve: 'según el resumen', detalle: 'Abierta según el resumen. El diario no trae su ENTRADA.', tono: 'alerta' };
  if (m.tipo === 'comprobacion') return { titulo: 'Sin cartera', breve: 'solo datos', detalle: 'La comprobación de datos no simula una cuenta', tono: 'neutro' };
  return { titulo: 'Sin posición abierta', breve: '', detalle: 'Sin posición abierta. Ninguna posición simulada.', tono: 'neutro' };
}

export interface DescripcionFicha {
  tipo: string;
  estado: string;
  activa: boolean;
  inicioUtc: string | null;
  tono: Tono;
}

export function describirFicha(f: FichaSesion): DescripcionFicha {
  let tipo = 'Diario';
  if (f.comienzo) {
    const max = f.comienzo.consultas_maximas;
    tipo = max === 1 ? 'Verificación de IA · 1 consulta' : max !== null ? `Piloto · hasta ${max} consultas` : 'Piloto';
    if (f.comienzo.modo === 'escaner') {
      tipo = max === 0 ? 'Escáner · reconocimiento sin IA' : max === 1 ? 'Escáner · verificación con 1 consulta'
        : `Escáner automático · hasta ${max ?? '?'} consultas`;
    }
    const modo = f.comienzo.modo;
    if (modo === 'SANDBOX' || modo === 'LIVE' || modo === 'LIVE_READ_ONLY') {
      // Sesión con ejecución externa: posiciones y fills los informa la plataforma.
      tipo = max === 1 ? `Ejecución ${modo} · verificación con 1 consulta` : `Ejecución ${modo} · hasta ${max ?? '?'} consultas`;
    }
  } else if (f.primer_tipo === 'EJ_SESION') tipo = 'Ejecución externa · sin sesión de Codex';
  else if (f.modo || f.primer_tipo === 'CONFIG') tipo = f.modo ? `Replay · ${f.modo}` : 'Replay';
  else if (f.resumen?.estado === 'DATOS_OK') tipo = 'Comprobación de datos · sin IA';

  let estado: string;
  let tono: Tono = 'neutro';
  let activa = false;
  if (f.resumen) {
    estado = nombreEstado(f.resumen.estado);
    tono = TONO_FINAL[f.resumen.estado ?? ''] ?? 'neutro';
  } else if (f.interrumpido) {
    estado = 'Interrumpida';
    tono = 'alerta';
  } else if (f.lineas > 0 && f.segundos_sin_cambios <= UMBRAL_ACTIVA_S) {
    estado = 'En curso';
    tono = 'acento';
    activa = true;
  } else {
    estado = f.lineas === 0 ? 'Diario vacío' : 'Sin novedades';
    tono = 'alerta';
  }
  return { tipo, estado, activa, tono, inicioUtc: f.comienzo?.utc ?? f.creada_utc ?? null };
}

/** Explica el estado de ejecución solo con lo que figura en el diario. */
export function explicarEstado(d: Decision): string {
  const cuando = d.tAplicacion === null ? 'sin hora de aplicación' : horaDeSegundos(d.tAplicacion, false);
  switch (d.estado) {
    case 'solo_lectura':
      return 'Consulta de verificación. La propuesta quedó registrada y no se aplica a la cartera simulada.';
    case 'descartada':
      return `El piloto descartó la decisión y no la aplicó. Motivo registrado: ${d.motivo ?? 'sin dato'}.`;
    case 'entrada':
      return `ENTRADA registrada en el minuto de aplicación (${cuando}).`;
    case 'vetada':
      return d.origenVeto === 'escaner'
        ? `El escáner vetó la propuesta al revalidar el mercado y no se abrió ninguna posición. No se cambió de mercado. Motivo registrado: ${d.motivo ?? 'sin dato'}.`
        : `El motor vetó la entrada y no se abrió ninguna posición. Motivo registrado: ${d.motivo ?? 'sin dato'}.`;
    case 'cierre':
      return d.motivo === 'MODELO'
        ? `SALIDA registrada en el minuto de aplicación (${cuando}) por el pedido del modelo.`
        : `SALIDA registrada en el minuto de aplicación (${cuando}) con motivo ${d.motivo ?? 'sin dato'}, distinto del pedido del modelo.`;
    case 'espera':
      return d.conPosicion
        ? 'Codex decidió mantener la posición simulada. No hay ninguna orden que ejecutar.'
        : 'Codex decidió no entrar. No hay ninguna orden que ejecutar.';
    case 'pendiente':
      return `El minuto de aplicación (${cuando}) todavía no figura en el diario.`;
    default:
      if (d.accion === 'CERRAR') return 'No hay una SALIDA registrada en el minuto de aplicación. Una instrucción CERRAR no demuestra un cierre.';
      if (d.accion && ACCIONES_ENTRADA.has(d.accion)) return `No hay ENTRADA ni VETO registrados en el minuto de aplicación (${cuando}).`;
      return 'El diario no trae evidencia de ejecución para esta decisión.';
  }
}

// Formato en español rioplatense. Importes en USD y reloj de Buenos Aires.

export const ZONA = 'America/Argentina/Buenos_Aires';
export const SIN_DATO = 'Sin dato';

const FECHA_ISO = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/;
const DECIMAL = /^[+-]?\d+(\.\d+)?$/;

/** Segundos Unix de una hora UTC del diario, o null si no tiene el formato esperado. */
export function segundos(utc: unknown): number | null {
  if (typeof utc !== 'string') return null;
  const m = FECHA_ISO.exec(utc);
  if (!m) return null;
  const [a, me, d, h, mi, s] = m.slice(1).map(Number);
  const ms = Date.UTC(a, me - 1, d, h, mi, s);
  return Number.isFinite(ms) ? ms / 1000 : null;
}

export function isoDeSegundos(t: number): string {
  return new Date(t * 1000).toISOString().replace(/\.\d{3}Z$/, 'Z');
}

/** Acepta números finitos o decimales escritos como texto, como los guarda el motor. */
export function numero(valor: unknown): number | null {
  if (typeof valor === 'number') return Number.isFinite(valor) ? valor : null;
  if (typeof valor === 'string' && DECIMAL.test(valor.trim())) {
    const n = Number(valor);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

export function entero(valor: unknown): number | null {
  return typeof valor === 'number' && Number.isInteger(valor) ? valor : null;
}

export function texto(valor: unknown): string | null {
  return typeof valor === 'string' && valor.trim() !== '' ? valor : null;
}

const fmtHora = new Intl.DateTimeFormat('es-AR', {
  timeZone: ZONA, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});
const fmtHoraCorta = new Intl.DateTimeFormat('es-AR', {
  timeZone: ZONA, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const fmtDia = new Intl.DateTimeFormat('es-AR', { timeZone: ZONA, day: '2-digit', month: '2-digit' });
const fmtDiaLargo = new Intl.DateTimeFormat('es-AR', {
  timeZone: ZONA, day: '2-digit', month: '2-digit', year: 'numeric',
});

export function horaDeSegundos(t: number | null, conSegundos = true): string {
  if (t === null) return SIN_DATO;
  return (conSegundos ? fmtHora : fmtHoraCorta).format(new Date(t * 1000));
}

export function diaDeSegundos(t: number | null, conAnio = false): string {
  if (t === null) return SIN_DATO;
  return (conAnio ? fmtDiaLargo : fmtDia).format(new Date(t * 1000));
}

/** Hora de Buenos Aires de una marca UTC del diario. */
export function hora(utc: unknown, conSegundos = true): string {
  return horaDeSegundos(segundos(utc), conSegundos);
}

export function diaHora(utc: unknown, conSegundos = false): string {
  const t = segundos(utc);
  return t === null ? SIN_DATO : `${diaDeSegundos(t)} ${horaDeSegundos(t, conSegundos)}`;
}

function agrupar(enteros: string): string {
  return enteros.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

/**
 * Formatea un decimal del diario sin pasar por coma flotante: «27882.450» → «27.882,450».
 * `maxDecimales` recorta expansiones largas del motor. Los ceros registrados se conservan.
 */
export function decimal(valor: unknown, maxDecimales = 8): string {
  const crudo = typeof valor === 'number' && Number.isFinite(valor) ? String(valor) : valor;
  if (typeof crudo !== 'string' || !DECIMAL.test(crudo.trim())) return SIN_DATO;
  let s = crudo.trim();
  let signo = '';
  if (s[0] === '-' || s[0] === '+') {
    signo = s[0] === '-' ? '−' : '';
    s = s.slice(1);
  }
  const [enteros, fraccion = ''] = s.split('.');
  if (fraccion.length > maxDecimales) {
    const n = Number(crudo);
    const [e2, f2 = ''] = Math.abs(n).toFixed(maxDecimales).split('.');
    return (n < 0 ? '−' : '') + agrupar(e2) + (f2 ? ',' + f2 : '');
  }
  return signo + agrupar(enteros.replace(/^0+(?=\d)/, '')) + (fraccion ? ',' + fraccion : '');
}

/** Precio de marca o de ejecución. Conserva los decimales registrados hasta un máximo. */
export function precio(valor: unknown, maxDecimales = 4): string {
  return decimal(valor, maxDecimales);
}

export function cantidad(valor: unknown): string {
  return decimal(valor, 8);
}

const fmtUsd = new Intl.NumberFormat('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** «USD 5.000,00». Con `signo`, «+USD 13,82» o «−USD 1,70». */
export function usd(valor: unknown, signo = false): string {
  const n = numero(valor);
  if (n === null) return SIN_DATO;
  const redondeado = Math.round(n * 100) / 100;
  const cuerpo = 'USD ' + fmtUsd.format(Math.abs(redondeado));
  if (redondeado < 0) return '−' + cuerpo;
  return signo && redondeado > 0 ? '+' + cuerpo : cuerpo;
}

export function porcentaje(fraccion: number | null, decimales = 1): string {
  if (fraccion === null || !Number.isFinite(fraccion)) return SIN_DATO;
  return (fraccion * 100).toFixed(decimales).replace('.', ',') + ' %';
}

export function puntosBasicos(valor: unknown): string {
  const n = entero(valor) ?? numero(valor);
  return n === null ? SIN_DATO : `${String(n).replace('.', ',')} pb`;
}

/** Duración legible: «50 s», «1 min 3 s», «2 h 05 min». */
export function duracion(seg: number | null): string {
  if (seg === null || !Number.isFinite(seg)) return SIN_DATO;
  const signo = seg < 0 ? '−' : '';
  const s = Math.round(Math.abs(seg));
  if (s < 60) return `${signo}${s} s`;
  if (s < 3600) return `${signo}${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h < 48) return `${signo}${h} h ${String(m).padStart(2, '0')} min`;
  return `${signo}${Math.floor(h / 24)} d ${h % 24} h`;
}

export function hace(seg: number | null): string {
  return seg === null ? SIN_DATO : `hace ${duracion(Math.max(0, seg))}`;
}

const MODELO_AUTO = 'auto';

/** «auto» es lo que registra el diario. No dice qué modelo respondió en realidad. */
export function nombreModelo(modelo: string | null): string {
  if (modelo === null) return SIN_DATO;
  return modelo === MODELO_AUTO ? 'Automático' : modelo;
}

const ESTADOS: Record<string, string> = {
  IA_VERIFICADA: 'IA verificada',
  DATOS_OK: 'Datos verificados',
  FIN_DE_PRUEBA: 'Fin de prueba',
  DATOS_AGOTADOS: 'Datos agotados',
  DECISIONES_AGOTADAS: 'Decisiones agotadas',
  INTERRUMPIDO: 'Interrumpido',
  PISO: 'Piso alcanzado',
  VENCIMIENTO: 'Plazo vencido',
  CORTE_INTERNO: 'Corte interno',
  COBRO_SIMULADO: 'Cobro simulado',
  META_FINAL: 'Meta final',
  CHATGPT_OK: 'Sesión de ChatGPT verificada',
  ESCANER_OK: 'Escáner verificado',
  ESCANER_SIN_CANDIDATOS: 'Sin candidatos',
};

export function nombreEstado(estado: string | null): string {
  if (estado === null) return SIN_DATO;
  return ESTADOS[estado] ?? estado;
}

const MOTIVOS_SALIDA: Record<string, string> = {
  STOP: 'Stop',
  OBJETIVO: 'Objetivo',
  MODELO: 'Cierre pedido por el modelo',
  META: 'Meta del nivel',
  PISO: 'Piso',
  RESERVA: 'Reserva interna',
  CORTE_DIA: 'Corte diario',
  VENCIMIENTO: 'Vencimiento',
};

export function nombreMotivo(motivo: string | null): string {
  if (motivo === null) return SIN_DATO;
  return MOTIVOS_SALIDA[motivo] ?? motivo;
}

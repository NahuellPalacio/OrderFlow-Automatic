// Contrato con el monitor local. Los eventos llegan tal como están en el diario.

export type Json = null | boolean | number | string | Json[] | { [clave: string]: Json };
export type Evento = { [clave: string]: Json };

export interface Linea {
  linea: number;
  evento: Evento;
}

export type Origen = 'real' | 'demo';

export interface Advertencia {
  linea: number;
  motivo: string;
}

export interface RespuestaEventos {
  sesion: string;
  origen: Origen;
  reinicio: boolean;
  motivo_reinicio: string | null;
  eventos: Linea[];
  advertencias: Advertencia[];
  cursor: string;
  lineas: number;
  tamano: number;
  bytes_parciales: number;
  hay_mas: boolean;
  modificado_utc: string;
  segundos_sin_cambios: number;
  hora_servidor_utc: string;
}

export interface FichaSesion {
  id: string;
  origen: Origen;
  forma: 'carpeta' | 'archivo';
  creada_utc: string | null;
  tamano: number;
  modificado_utc: string;
  segundos_sin_cambios: number;
  lineas: number;
  advertencias: number;
  decisiones: number;
  primer_tipo: string | null;
  ultimo_tipo: string | null;
  ultimo_utc: string | null;
  modo: string | null;
  parcial: boolean;
  agentes: string[];
  /** Eventos ENTRADA y SALIDA del diario. Ausentes si el monitor abierto es anterior. */
  entradas?: number;
  salidas?: number;
  /** Modo de ejecución externa (SANDBOX, LIVE_READ_ONLY, LIVE). Null en simulación local. */
  ejecucion?: string | null;
  comienzo: {
    utc: string | null;
    modelo: string | null;
    mercados: string[] | null;
    consultas_maximas: number | null;
    objetivo_nivel: number | null;
    modo?: string | null;
  } | null;
  resumen: {
    estado: string | null;
    nivel: number | null;
    equity_usd: string | null;
    posicion_abierta: boolean | null;
    operaciones_cerradas: number | null;
    consultas: number | null;
    mercados: string[] | null;
  } | null;
  interrumpido: { clase: string | null; consultas_iniciadas: number | null } | null;
}

export interface RespuestaSesiones {
  origen: Origen;
  carpeta: string;
  existe_carpeta: boolean;
  hora_servidor_utc: string;
  sesiones: FichaSesion[];
}

/** Constantes leídas de motor.py por el monitor. Nulas si no se pudieron leer. */
export interface Reglas {
  fuente: string;
  inicio: string;
  piso: string;
  objetivos: string[];
  premios: string[];
  ventana: number;
  plazo_dias: number;
  riesgo_usd: string;
  reserva_usd: string;
  corte_dia_usd: string;
  nocional_max_usd: string;
}

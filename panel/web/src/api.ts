// Único punto de contacto con el monitor. Siempre el mismo origen, siempre GET.

import type { Origen, Reglas, RespuestaEventos, RespuestaSesiones } from './tipos';

export class ErrorHttp extends Error {
  constructor(public estado: number) {
    super(`HTTP ${estado}`);
  }
}

async function pedir<T>(ruta: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(ruta, { signal, cache: 'no-store', credentials: 'same-origin' });
  if (!r.ok) throw new ErrorHttp(r.status);
  return (await r.json()) as T;
}

export function pedirSesiones(origen: Origen, signal?: AbortSignal): Promise<RespuestaSesiones> {
  return pedir(`/api/sesiones?origen=${origen}`, signal);
}

export function pedirEventos(
  origen: Origen, sesion: string, cursor: string | null, signal?: AbortSignal,
): Promise<RespuestaEventos> {
  const consulta = new URLSearchParams({ origen });
  if (cursor) consulta.set('cursor', cursor);
  return pedir(`/api/sesiones/${encodeURIComponent(sesion)}/eventos?${consulta}`, signal);
}

export async function pedirReglas(signal?: AbortSignal): Promise<Reglas | null> {
  return (await pedir<{ reglas: Reglas | null }>('/api/reglas', signal)).reglas;
}

// Sondeo incremental del monitor. Primero la instantánea, después solo las líneas nuevas.

import { useEffect, useRef, useState } from 'react';
import { aplicar, claveDe, estadoInicial, type EstadoDiario } from './almacen';
import { ErrorHttp, pedirEventos, pedirReglas, pedirSesiones } from './api';
import type { FichaSesion, Origen, Reglas } from './tipos';

export const INTERVALO_MS = 1500;
const INTERVALO_SESIONES_MS = 4000;
const ESPERA_MAXIMA_MS = 6000;

export type Conexion = 'conectando' | 'conectado' | 'reconectando';

export interface Diario {
  estado: EstadoDiario | null;
  conexion: Conexion;
  /** El monitor respondió que la sesión ya no existe en la carpeta. */
  ausente: boolean;
  /** Momento local de la última respuesta válida. */
  ultimaRespuesta: number | null;
}

export function usarDiario(origen: Origen, sesion: string | null): Diario {
  const [estado, setEstado] = useState<EstadoDiario | null>(null);
  const [conexion, setConexion] = useState<Conexion>('conectando');
  const [ausente, setAusente] = useState(false);
  const [ultimaRespuesta, setUltimaRespuesta] = useState<number | null>(null);

  useEffect(() => {
    if (!sesion) {
      setEstado(null);
      return;
    }
    let vivo = true;
    let reloj: ReturnType<typeof setTimeout> | undefined;
    let fallos = 0;
    let actual = estadoInicial(origen, sesion);
    const corte = new AbortController();
    setEstado(actual);
    setConexion('conectando');
    setAusente(false);

    const ciclo = async (): Promise<void> => {
      try {
        const r = await pedirEventos(origen, sesion, actual.cursor, corte.signal);
        if (!vivo) return;
        actual = aplicar(actual, r);
        fallos = 0;
        setEstado(actual);
        setConexion('conectado');
        setAusente(false);
        setUltimaRespuesta(Date.now());
        reloj = setTimeout(ciclo, r.hay_mas ? 0 : INTERVALO_MS);
      } catch (error) {
        if (!vivo) return;
        fallos++;
        if (error instanceof ErrorHttp && error.estado === 404) {
          setAusente(true);
          setConexion('conectado');
        } else {
          setConexion('reconectando');
        }
        // El cursor se conserva: al volver la conexión solo llegan las líneas que faltan.
        reloj = setTimeout(ciclo, Math.min(INTERVALO_MS * 2 ** Math.min(fallos - 1, 3), ESPERA_MAXIMA_MS));
      }
    };
    void ciclo();
    return () => {
      vivo = false;
      corte.abort();
      if (reloj) clearTimeout(reloj);
    };
  }, [origen, sesion]);

  // Al cambiar de sesión, lo anterior no se muestra ni un instante con el título nuevo.
  const vigente = sesion && estado?.clave === claveDe(origen, sesion) ? estado : null;
  return { estado: vigente, conexion, ausente, ultimaRespuesta };
}

export interface ListaSesiones {
  fichas: FichaSesion[];
  carpeta: string;
  existeCarpeta: boolean;
  cargada: boolean;
  error: boolean;
  origen: Origen;
}

export function usarSesiones(origen: Origen): ListaSesiones {
  const [lista, setLista] = useState<ListaSesiones>({
    fichas: [], carpeta: 'resultados', existeCarpeta: true, cargada: false, error: false, origen,
  });

  useEffect(() => {
    let vivo = true;
    let reloj: ReturnType<typeof setTimeout> | undefined;
    const corte = new AbortController();
    setLista((previa) => ({ ...previa, fichas: [], cargada: false, error: false, origen }));
    const ciclo = async (): Promise<void> => {
      try {
        const r = await pedirSesiones(origen, corte.signal);
        if (!vivo) return;
        setLista({
          fichas: r.sesiones, carpeta: r.carpeta, existeCarpeta: r.existe_carpeta,
          cargada: true, error: false, origen,
        });
      } catch {
        if (!vivo) return;
        setLista((previa) => ({ ...previa, error: true }));
      }
      reloj = setTimeout(ciclo, INTERVALO_SESIONES_MS);
    };
    void ciclo();
    return () => {
      vivo = false;
      corte.abort();
      if (reloj) clearTimeout(reloj);
    };
  }, [origen]);

  return lista.origen === origen ? lista : { ...lista, fichas: [], cargada: false, origen };
}

export function usarReglas(): { reglas: Reglas | null; cargadas: boolean } {
  const [dato, setDato] = useState<{ reglas: Reglas | null; cargadas: boolean }>({ reglas: null, cargadas: false });
  const intentos = useRef(0);
  useEffect(() => {
    let vivo = true;
    let reloj: ReturnType<typeof setTimeout> | undefined;
    const pedir = (): void => {
      pedirReglas().then(
        (reglas) => { if (vivo) setDato({ reglas, cargadas: true }); },
        () => {
          if (!vivo) return;
          intentos.current++;
          reloj = setTimeout(pedir, Math.min(1500 * intentos.current, ESPERA_MAXIMA_MS));
        },
      );
    };
    pedir();
    return () => {
      vivo = false;
      if (reloj) clearTimeout(reloj);
    };
  }, []);
  return dato;
}

/** Se actualiza cada segundo. Sirve para mostrar hace cuánto no responde el monitor. */
export function usarAhora(periodoMs = 1000): number {
  const [ahora, setAhora] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setAhora(Date.now()), periodoMs);
    return () => clearInterval(id);
  }, [periodoMs]);
  return ahora;
}

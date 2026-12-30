// Iconos de trazo, del mismo grosor. Siempre acompañan un texto o un aria-label.

const TRAZOS = {
  sesion: 'M3 12h4l3-8 4 16 3-8h4',
  escaner: 'M12 3a9 9 0 1 0 9 9M12 8a4 4 0 1 0 4 4M12 12l7-7',
  camino: 'M3 20l6-9 4 5 3-4 5 8zM15 8V3l5 2-5 2',
  ejecucion: 'M4 12l16-8-6 16-3-6z',
  izquierda: 'M15 6l-6 6 6 6',
  derecha: 'M9 6l6 6-6 6',
  mas: 'M12 5v14M5 12h14',
  menos: 'M5 12h14',
  planta: 'M4 4h16v16H4zM4 12h16M12 4v16',
  centrar: 'M12 3v4M12 17v4M3 12h4M17 12h4M12 12h.01',
  vaiven: 'M4 12a8 8 0 0 1 14-5M20 4v4h-4M20 12a8 8 0 0 1-14 5M4 20v-4h4',
  hecho: 'M5 13l4 4L19 7',
  parcial: 'M12 3a9 9 0 0 1 0 18z',
  pendiente: 'M12 8v4l3 2',
} as const;

export type NombreIcono = keyof typeof TRAZOS;

export function Icono({ nombre }: { nombre: NombreIcono }) {
  return (
    <svg className="icono" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={TRAZOS[nombre]} />
    </svg>
  );
}

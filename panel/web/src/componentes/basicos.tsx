import type { ReactNode } from 'react';
import { diaDeSegundos, horaDeSegundos, segundos, SIN_DATO } from '../formato';
import type { Tono } from '../modelo';
import type { Estado } from '../sesion';

/** Hora de Buenos Aires. La hora UTC original queda en el atributo y en la ayuda. */
export function Hora({ utc, seg = true, dia = false }: { utc: string | null | undefined; seg?: boolean; dia?: boolean }) {
  const t = segundos(utc);
  if (t === null || !utc) return <span className="sin-dato">{SIN_DATO}</span>;
  return (
    <time dateTime={utc} title={`Hora de Buenos Aires · UTC original ${utc}`} className="num">
      {dia ? `${diaDeSegundos(t)} ` : ''}{horaDeSegundos(t, seg)}
    </time>
  );
}

/** Las dos lecturas juntas, para vistas de detalle donde no hay ayuda flotante. */
export function HoraDoble({ utc }: { utc: string | null | undefined }) {
  const t = segundos(utc);
  if (t === null || !utc) return <span className="sin-dato">{SIN_DATO}</span>;
  return (
    <span className="num">
      {diaDeSegundos(t)} {horaDeSegundos(t)} <span className="tenue">Buenos Aires</span>
      <br />
      <span className="tenue">UTC original {utc}</span>
    </span>
  );
}

const GLIFO: Record<Tono, string> = { neutro: '○', acento: '●', positivo: '✓', negativo: '✕', alerta: '!' };

export function Insignia({ tono = 'neutro', children, titulo }: { tono?: Tono; children: ReactNode; titulo?: string }) {
  return <span className={`insignia tono-${tono}`} title={titulo}>{children}</span>;
}

export function Indicador({ rotulo, estado }: { rotulo: string; estado: Estado }) {
  return (
    <div className={`indicador tono-${estado.tono}`} title={estado.detalle}>
      <span className={`ind-glifo${estado.vivo ? ' vivo' : ''}`} aria-hidden="true">{GLIFO[estado.tono]}</span>
      <span className="ind-texto">
        <span className="ind-rotulo">{rotulo}</span>
        <span className="ind-linea">
          <strong className="ind-titulo">{estado.titulo}</strong>
          {estado.breve ? <span className="ind-detalle">{estado.breve}</span> : null}
        </span>
      </span>
    </div>
  );
}

export function Dato({ rotulo, children, ayuda }: { rotulo: string; children: ReactNode; ayuda?: string }) {
  return (
    <div className="dato" title={ayuda}>
      <dt>{rotulo}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function Panel({ titulo, nota, acciones, children, className = '', id }: {
  titulo: string; nota?: ReactNode; acciones?: ReactNode; children: ReactNode; className?: string; id?: string;
}) {
  return (
    <section className={`panel ${className}`} aria-labelledby={id ? `${id}-titulo` : undefined}>
      <div className="panel-cab">
        <div className="panel-titulos">
          <h2 className="panel-titulo" id={id ? `${id}-titulo` : undefined}>{titulo}</h2>
          {nota ? <span className="panel-nota">{nota}</span> : null}
        </div>
        {acciones ? <div className="panel-acciones">{acciones}</div> : null}
      </div>
      <div className="panel-cuerpo">{children}</div>
    </section>
  );
}

export function Vacio({ titulo, children }: { titulo: string; children?: ReactNode }) {
  return (
    <div className="vacio">
      <strong>{titulo}</strong>
      {children ? <p>{children}</p> : null}
    </div>
  );
}

export function SinDato() {
  return <span className="sin-dato">{SIN_DATO}</span>;
}

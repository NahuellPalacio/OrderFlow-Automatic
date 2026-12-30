import { useMemo } from 'react';
import { OBJETIVO_CERRADAS, construirCamino, type EstadoPaso } from '../camino';
import { numero, usd } from '../formato';
import type { FichaSesion, Reglas } from '../tipos';
import { Hora, Panel, SinDato, Vacio } from './basicos';
import { Icono } from './Icono';

const PALABRA: Record<EstadoPaso, string> = { hecho: 'Hecho', parcial: 'En parte', pendiente: 'Pendiente' };

export function Camino({ fichas, reglas, demo, onSesion }: {
  fichas: FichaSesion[]; reglas: Reglas | null; demo: boolean; onSesion: (id: string) => void;
}) {
  const c = useMemo(() => construirCamino(fichas, numero(reglas?.inicio)), [fichas, reglas]);
  if (demo) {
    return <Vacio titulo="El camino se mide con tus diarios">La demostración usa datos ficticios y no cuenta como evidencia.</Vacio>;
  }
  const fraccion = Math.min(1, c.cerradas / OBJETIVO_CERRADAS);
  const RADIO = 52;
  const largo = 2 * Math.PI * RADIO;

  return (
    <div className="camino">
      <section className="camino-portada" aria-label="Estado del camino a live">
        <svg className="anillo" viewBox="0 0 140 140" width="140" height="140" role="img" aria-label={`${c.cerradas} de ${OBJETIVO_CERRADAS} operaciones cerradas`}>
          <circle cx="70" cy="70" r={RADIO} className="anillo-fondo" />
          {fraccion > 0 ? (
            <circle cx="70" cy="70" r={RADIO} className="anillo-avance" strokeDasharray={`${largo * fraccion} ${largo}`} transform="rotate(-90 70 70)" />
          ) : null}
          <text x="70" y="69" className="anillo-numero">{c.cerradas}</text>
          <text x="70" y="90" className="anillo-pie">de {OBJETIVO_CERRADAS} cierres</text>
        </svg>
        <div className="camino-titular">
          <h2>{c.titular}</h2>
          <dl className="camino-cifras">
            <div><dt>Sesiones simuladas</dt><dd className="num">{c.sesiones.length}</dd></div>
            <div><dt>Consultas a Codex</dt><dd className="num">{c.consultas}</dd></div>
            <div><dt>Entradas</dt><dd className="num">{c.entradas ?? <SinDato />}</dd></div>
            <div><dt>Sesiones en ganancia</dt><dd className="num gana">{c.conGanancia}</dd></div>
            <div><dt>Sesiones en pérdida</dt><dd className="num pierde">{c.conPerdida}</dd></div>
          </dl>
        </div>
      </section>

      <div className="camino-cuerpo">
        <Panel titulo="Los pasos, en orden" nota="Cada uno se marca solo con lo que hay en los diarios" className="camino-pasos" id="pasos">
          <ol className="pasos">
            {c.pasos.map((p, i) => (
              <li key={p.clave} className={`paso paso-${p.estado}`}>
                <span className="paso-nodo" aria-hidden="true">{p.estado === 'pendiente' ? i + 1 : <Icono nombre={p.estado} />}</span>
                <div className="paso-texto">
                  <p className="paso-titulo">{p.titulo} <span className="paso-estado">{PALABRA[p.estado]}</span></p>
                  <p className="tenue chico">{p.evidencia}</p>
                </div>
              </li>
            ))}
          </ol>
        </Panel>
        <Panel titulo="Sesiones que cuentan" nota="Cada una es una cartera aparte: no se suman" className="camino-sesiones" id="evidencia">
          {c.sesiones.length ? (
            <div className="tabla-caja">
              <table className="tabla">
                <caption className="oculto">Sesiones de simulación con Codex</caption>
                <thead><tr><th>Inicio</th><th>Tipo</th><th>Consultas</th><th>Cierres</th><th>Resultado</th></tr></thead>
                <tbody>
                  {c.sesiones.map((s) => (
                    <tr key={s.id}>
                      <td><button type="button" className="boton-enlace" onClick={() => onSesion(s.id)}>{s.utc ? <Hora utc={s.utc} dia seg={false} /> : s.id}</button></td>
                      <td>{s.escaner ? 'Escáner' : 'Manual'}</td>
                      <td>{s.consultas}</td>
                      <td>{s.cerradas}</td>
                      <td className={s.resultado === null ? 'tenue' : s.resultado > 0 ? 'gana' : 'pierde'}>{s.resultado === null ? 'sin cierres' : usd(s.resultado, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Vacio titulo="Todavía no hay sesiones">Se suman solas al iniciar el piloto.</Vacio>}
        </Panel>
      </div>
    </div>
  );
}

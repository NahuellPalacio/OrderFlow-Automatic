// El escenario 3D. Muestra lo mismo que las tablas, en volumen. three.js se descarga recién acá.

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { ModeloEscaner } from '../escaner';
import type { ModeloSesion } from '../modelo';
import { COLORES_PARTE, NOMBRES_PARTE, datosRelieve, datosTorres } from '../tres/datos';
import type { Escena3D, Lectura } from '../tres/escena3d';
import { Icono, type NombreIcono } from './Icono';

export type ModoEscena = 'relieve' | 'torres';

const CLAVE_OCULTO = 'ascentlab.3d.oculto';
const hayWebGL = (): boolean => typeof window !== 'undefined' && 'WebGL2RenderingContext' in window;
const sinMovimiento = (): boolean => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
const pb = (x: number): string => `${x > 0.5 ? '+' : x < -0.5 ? '−' : ''}${Math.abs(x).toFixed(0)} pb`;
const dos = (x: number): string => x.toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function leerOculto(): boolean {
  try {
    return window.localStorage.getItem(CLAVE_OCULTO) === '1';
  } catch {
    return false;
  }
}

function Boton({ icono, rotulo, activo, onClick }: { icono: NombreIcono; rotulo: string; activo?: boolean; onClick: () => void }) {
  return (
    <button type="button" className={`boton-3d${activo ? ' activo' : ''}`} aria-label={rotulo} title={rotulo} aria-pressed={activo} onClick={onClick}>
      <Icono nombre={icono} />
    </button>
  );
}

export function Escenario({ modelo, escaner, preferido, serie, externa = false, onElegir }: {
  modelo: ModeloSesion;
  escaner: ModeloEscaner;
  /** Escena que conviene a la vista donde está. La persona puede cambiarla. */
  preferido: ModoEscena;
  /** Sesión mostrada: al cambiar, la cámara vuelve a su lugar. */
  serie: string;
  /** Sesión con ejecución externa: las entradas las informa la plataforma, no se cuentan acá. */
  externa?: boolean;
  onElegir?: (simbolo: string) => void;
}) {
  const relieveDatos = useMemo(() => datosRelieve(modelo), [modelo]);
  const torresDatos = useMemo(() => datosTorres(escaner), [escaner]);
  const hayRelieve = relieveDatos.series.length > 0;
  const hayTorres = torresDatos.torres.length > 0;

  const [elegido, setElegido] = useState<ModoEscena | null>(null);
  const deseado = elegido ?? preferido;
  const modo: ModoEscena = deseado === 'torres' ? (hayTorres ? 'torres' : 'relieve') : (hayRelieve ? 'relieve' : 'torres');
  const [oculto, setOculto] = useState(leerOculto);
  const [ocultos, setOcultos] = useState<ReadonlySet<string>>(() => new Set());
  const [fallo, setFallo] = useState(false);
  const [arriba, setArriba] = useState(false);
  const [vaiven, setVaiven] = useState(false);
  const [angosto, setAngosto] = useState(false);
  const [listo, setListo] = useState(false);
  const [globo, setGlobo] = useState<{ lectura: Lectura; x: number; y: number } | null>(null);

  const caja = useRef<HTMLDivElement>(null);
  const escena = useRef<Escena3D | null>(null);
  const fabrica = useRef<typeof import('../tres/escenas') | null>(null);
  const cargado = useRef('');
  const alElegir = useRef(onElegir);
  alElegir.current = onElegir;

  const hayDatos = hayRelieve || hayTorres;
  const dibuja = hayDatos && !oculto && !fallo && hayWebGL();

  useEffect(() => {
    if (!dibuja) return;
    let vivo = true;
    let observador: ResizeObserver | null = null;
    Promise.all([import('../tres/escena3d'), import('../tres/escenas')]).then(([base, escenas]) => {
      const donde = caja.current;
      if (!vivo || !donde) return;
      try {
        escena.current = new base.Escena3D(donde, {
          alPuntero: (lectura, x, y) => setGlobo(lectura ? { lectura, x, y } : null),
          alElegir: (id) => alElegir.current?.(id),
          alPerder: () => setFallo(true),
        });
      } catch {
        setFallo(true);
        return;
      }
      fabrica.current = escenas;
      observador = new ResizeObserver(() => setAngosto(donde.clientWidth < 640));
      observador.observe(donde);
      setAngosto(donde.clientWidth < 640);
      setListo(true);
    }).catch(() => { if (vivo) setFallo(true); });
    return () => {
      vivo = false;
      observador?.disconnect();
      escena.current?.destruir();
      escena.current = null;
      cargado.current = '';
      setListo(false);
      setGlobo(null);
    };
  }, [dibuja]);

  useEffect(() => {
    const e = escena.current;
    const f = fabrica.current;
    if (!listo || !e || !f) return;
    const clave = `${serie}:${modo}:${angosto}`;
    const contenido = modo === 'torres' ? f.torres(torresDatos, angosto) : f.relieve(relieveDatos, ocultos, angosto);
    const conservar = cargado.current === clave;
    e.cargar(contenido, conservar);
    if (!conservar) {
      setArriba(false);
      setGlobo(null);
    }
    cargado.current = clave;
  }, [listo, serie, modo, angosto, ocultos, relieveDatos, torresDatos]);

  useEffect(() => {
    if (listo) escena.current?.autogirar(vaiven);
  }, [listo, vaiven]);

  if (!hayDatos) return null;

  const esperas = modelo.decisiones.filter((d) => d.accion === 'ESPERAR').length;
  const entradas = modelo.operaciones.filter((o) => o.entrada).length;
  const resumen = modo === 'torres'
    ? `Ranking en torres: ${torresDatos.torres.map((t) => `${t.simbolo} ${dos(t.puntaje)}`).join(', ')}.`
    : `Relieve del mercado: ${relieveDatos.series.map((s) => `${s.mercado} ${pb(s.cambioPb)}`).join(', ')}.`;

  const alternar = (): void => {
    const nuevo = !oculto;
    setOculto(nuevo);
    try {
      window.localStorage.setItem(CLAVE_OCULTO, nuevo ? '1' : '0');
    } catch { /* sin almacenamiento: la elección dura lo que la pestaña */ }
  };

  let lienzo: ReactNode = null;
  if (!oculto) {
    lienzo = dibuja ? (
      <div className="escena-marco">
        <div ref={caja} className="escena-lienzo" role="img" aria-label={resumen} />
        {!listo ? <p className="escena-cargando">Preparando la escena…</p> : null}
        {globo ? (
          <div className="escena-globo" style={{ left: `min(${globo.x + 16}px, calc(100% - 232px))`, top: Math.max(8, globo.y - 20) }}>
            {globo.lectura.texto.map((t, i) => (i === 0 ? <strong key={i}>{t}</strong> : <span key={i}>{t}</span>))}
          </div>
        ) : null}
        <div className="escena-mandos" role="group" aria-label="Cámara">
          <Boton icono="izquierda" rotulo="Girar a la izquierda" onClick={() => escena.current?.girar(-0.35)} />
          <Boton icono="derecha" rotulo="Girar a la derecha" onClick={() => escena.current?.girar(0.35)} />
          <Boton icono="mas" rotulo="Acercar" onClick={() => escena.current?.acercar(0.85)} />
          <Boton icono="menos" rotulo="Alejar" onClick={() => escena.current?.acercar(1.18)} />
          <Boton icono="planta" rotulo="Vista desde arriba" activo={arriba} onClick={() => { escena.current?.desdeArriba(!arriba); setArriba(!arriba); }} />
          <Boton icono="centrar" rotulo="Volver a la vista inicial" onClick={() => { escena.current?.restablecer(); setArriba(false); }} />
          {sinMovimiento() ? null : <Boton icono="vaiven" rotulo="Movimiento suave" activo={vaiven} onClick={() => setVaiven(!vaiven)} />}
        </div>
      </div>
    ) : <p className="escena-sin-3d">Este navegador no puede dibujar en 3D. Los mismos datos están en las tablas y gráficos del panel.</p>;
  }

  return (
    <section className={`escenario${oculto ? ' plegado' : ''}`} aria-label="Escena 3D">
      <div className="escena-cab">
        <div className="escena-titulos">
          <h2>{modo === 'torres' ? 'Ranking en torres' : 'Relieve del mercado'}</h2>
          <p>
            {modo === 'torres' ? 'La altura es el puntaje y cada color, su aporte' : 'Cuánto cambió cada mercado desde que empezó la sesión'}
          </p>
        </div>
        <ul className="escena-marcador" aria-label="Lo que pasó en la sesión">
          <li><b className="num">{modelo.decisiones.length}</b> {modelo.decisiones.length === 1 ? 'decisión' : 'decisiones'}</li>
          <li><b className="num">{esperas}</b> {esperas === 1 ? 'espera' : 'esperas'}</li>
          {externa ? null : <li><b className="num">{entradas}</b> {entradas === 1 ? 'entrada simulada' : 'entradas simuladas'}</li>}
        </ul>
        <div className="escena-acciones">
          {hayRelieve && hayTorres ? (
            <div className="segmentos" role="group" aria-label="Qué mostrar en 3D">
              <button type="button" aria-pressed={modo === 'relieve'} onClick={() => setElegido('relieve')}>Relieve</button>
              <button type="button" aria-pressed={modo === 'torres'} onClick={() => setElegido('torres')}>Torres</button>
            </div>
          ) : null}
          <button type="button" className="boton-enlace" onClick={alternar} aria-expanded={!oculto}>{oculto ? 'Mostrar 3D' : 'Ocultar 3D'}</button>
        </div>
      </div>
      {lienzo}
      {oculto ? null : (
        <div className="escena-pie">
          {modo === 'relieve' ? (
            <ul className="escena-leyenda" aria-label="Mercados en la escena. Tocá uno para ocultarlo.">
              {relieveDatos.series.map((s) => (
                <li key={s.mercado}>
                  <button
                    type="button" className="ficha-3d" aria-pressed={!ocultos.has(s.mercado)}
                    onClick={() => setOcultos((previos) => {
                      const nuevos = new Set(previos);
                      if (!nuevos.delete(s.mercado) && nuevos.size < relieveDatos.series.length - 1) nuevos.add(s.mercado);
                      return nuevos;
                    })}
                  >
                    <i style={{ background: s.color }} aria-hidden="true" />{s.mercado}
                    <span className={`num ${s.cambioPb > 0.5 ? 'gana' : s.cambioPb < -0.5 ? 'pierde' : 'tenue'}`}>{pb(s.cambioPb)}</span>
                  </button>
                </li>
              ))}
              {relieveDatos.omitidos.length ? <li className="tenue chico">+ {relieveDatos.omitidos.length} sin dibujar</li> : null}
            </ul>
          ) : (
            <ul className="escena-leyenda" aria-label="Componentes del puntaje">
              {NOMBRES_PARTE.map((nombre, i) => (
                <li key={nombre} className="ficha-3d fija"><i style={{ background: COLORES_PARTE[i] }} aria-hidden="true" />{nombre} <span className="num tenue">hasta {torresDatos.pesos[i]}</span></li>
              ))}
              <li className="tenue chico">El puntaje ordena mercados. No es una probabilidad de ganar.</li>
            </ul>
          )}
          <p className="tenue chico escena-ayuda">Arrastrá para girar · Ctrl + rueda para acercar{modo === 'torres' && onElegir ? ' · tocá una torre para ver su detalle' : ''}</p>
        </div>
      )}
    </section>
  );
}

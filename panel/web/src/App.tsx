import { useCallback, useEffect, useMemo, useState } from 'react';
import { Cabecera } from './componentes/Cabecera';
import { Camino } from './componentes/Camino';
import { Cronologia } from './componentes/Cronologia';
import { CurvaEquity } from './componentes/CurvaEquity';
import { TarjetaDecision, TarjetaPosicion } from './componentes/Decision';
import { Detalle, type Seleccion } from './componentes/Detalle';
import { AvisosEjecucion, OperacionesPlataforma, PosicionPlataforma, ResumenEjecucion, VistaEjecucion } from './componentes/Ejecucion';
import { Escaner } from './componentes/Escaner';
import { Escenario } from './componentes/Escenario';
import { COLOR, GraficoVelas, type Foco } from './componentes/GraficoVelas';
import { Icono } from './componentes/Icono';
import { Operaciones } from './componentes/Operaciones';
import { Resumen } from './componentes/Resumen';
import { Panel, Vacio } from './componentes/basicos';
import { construirEjecucion, decisionExterna, etiquetaModo } from './ejecucion';
import { construirEscaner } from './escaner';
import { lineasDe, marcasDe } from './marcas';
import { lineasDeEjecucion, MARCA_PLATAFORMA, marcasDeEjecucion, operacionAbierta } from './marcasEjecucion';
import { construirModelo, type Decision, type ItemCronologia } from './modelo';
import { describirFicha } from './sesion';
import type { Linea, Origen } from './tipos';
import { usarAhora, usarDiario, usarReglas, usarSesiones } from './usos';

const SIN_LINEAS: Linea[] = [];
type Vista = 'sesion' | 'escaner' | 'ejecucion' | 'camino';
const PREFIJO = '#sesion=';

function sesionDelEnlace(): string | null {
  const h = typeof window === 'undefined' ? '' : window.location.hash;
  if (!h.startsWith(PREFIJO)) return null;
  try {
    return decodeURIComponent(h.slice(PREFIJO.length)) || null;
  } catch {
    return null;
  }
}

function SinSesiones({ carpeta, existe, cargada, error, demo, onDemo }: {
  carpeta: string; existe: boolean; cargada: boolean; error: boolean; demo: boolean; onDemo: () => void;
}) {
  if (!cargada) {
    return (
      <Vacio titulo={error ? 'El monitor local no responde' : 'Buscando sesiones'}>
        {error ? 'Abrí ABRIR-PANEL.cmd y dejá su ventana abierta. El panel se reconecta solo.' : 'Consultando la carpeta de resultados.'}
      </Vacio>
    );
  }
  return (
    <div className="vacio grande">
      <strong>{demo ? 'La demostración no tiene diarios' : `Todavía no hay sesiones en la carpeta ${carpeta}`}</strong>
      {demo ? null : (
        <>
          <p>{existe ? 'El panel está listo y espera el primer diario.' : `La carpeta ${carpeta} se crea al iniciar la primera sesión.`} No hace falta recargar la página.</p>
          <ol>
            <li>Abrí <code>INICIAR.cmd</code> en la carpeta de AscentLab.</li>
            <li>Elegí <strong>2</strong> para verificar una respuesta de Codex o <strong>3</strong> para el piloto de unos 91 minutos.</li>
            <li>La sesión aparece acá en cuanto se escribe <code>{carpeta}\&lt;sesión&gt;\diario.jsonl</code>.</li>
          </ol>
          <p className="tenue">Para ver un replay, guardalo con <code>--diario {carpeta}\mi-replay.jsonl</code>.</p>
          <button type="button" className="boton-secundario" onClick={onDemo}>Ver una demostración con datos ficticios</button>
        </>
      )}
    </div>
  );
}

export function App() {
  const [origen, setOrigen] = useState<Origen>('real');
  const [fijada, setFijada] = useState<string | null>(sesionDelEnlace);
  const [mercadoFijado, setMercadoFijado] = useState<{ sesion: string; mercado: string } | null>(null);
  const [seleccion, setSeleccion] = useState<{ sesion: string; valor: Seleccion } | null>(null);
  const [foco, setFoco] = useState<Foco | null>(null);
  const [tabla, setTabla] = useState(false);
  const [vistaFijada, setVistaFijada] = useState<{ sesion: string; vista: Vista } | null>(null);

  const lista = usarSesiones(origen);
  const { reglas, cargadas: reglasCargadas } = usarReglas();
  const ahora = usarAhora();

  // Sin elección explícita se sigue la sesión más reciente, primero las que están en curso.
  const sesion = useMemo(() => {
    if (!lista.cargada) return null;
    if (fijada && lista.fichas.some((f) => f.id === fijada)) return fijada;
    return (lista.fichas.find((f) => describirFicha(f).activa) ?? lista.fichas[0])?.id ?? null;
  }, [lista, fijada]);

  const diario = usarDiario(origen, sesion);
  const lineas = diario.estado?.lineas ?? SIN_LINEAS;
  const modelo = useMemo(() => construirModelo(lineas, reglas), [lineas, reglas]);
  const escaner = useMemo(() => construirEscaner(lineas, modelo), [lineas, modelo]);
  // Solo las sesiones con ejecución externa tienen este modelo. En las demás es null y nada cambia.
  const ejecucion = useMemo(() => construirEjecucion(lineas, modelo), [lineas, modelo]);
  const clave = `${origen}:${sesion ?? ''}`;
  // Una sesión con ejecución externa abre en su pestaña y una con escáner en la suya.
  // La elección manual vale para esa sesión.
  const elegidaVista = vistaFijada && vistaFijada.sesion === clave ? vistaFijada.vista : null;
  const vista = elegidaVista === 'ejecucion' && !ejecucion ? 'sesion'
    : elegidaVista ?? (ejecucion ? 'ejecucion' : escaner.registrado ? 'escaner' : 'sesion');

  useEffect(() => {
    setFoco(null);
  }, [clave]);

  const elegirSesion = useCallback((id: string) => {
    setFijada(id);
    if (origen === 'real') window.history.replaceState(null, '', PREFIJO + encodeURIComponent(id));
  }, [origen]);
  const elegirOrigen = useCallback((nuevo: Origen) => {
    // La demostración solo se abre con una acción explícita y nunca queda guardada en el enlace.
    setOrigen(nuevo);
    setFijada(null);
    window.history.replaceState(null, '', window.location.pathname);
  }, []);

  const ultima = modelo.decisiones[modelo.decisiones.length - 1];
  const mercado = useMemo(() => {
    if (mercadoFijado && mercadoFijado.sesion === clave && modelo.mercados.includes(mercadoFijado.mercado)) return mercadoFijado.mercado;
    const conVelas = modelo.mercados.filter((x) => modelo.velas[x]?.length);
    const sugerido = ultima?.mercado ?? modelo.posicion?.mercado ?? null;
    if (sugerido && modelo.mercados.includes(sugerido) && (conVelas.length === 0 || conVelas.includes(sugerido))) return sugerido;
    return conVelas[0] ?? modelo.mercados[0] ?? null;
  }, [mercadoFijado, clave, modelo, ultima]);

  const elegida = seleccion && seleccion.sesion === clave ? seleccion.valor : null;
  const enfocar = useCallback((nuevoMercado: string | null | undefined, t: number | null | undefined) => {
    if (nuevoMercado) setMercadoFijado({ sesion: clave, mercado: nuevoMercado });
    if (t !== null && t !== undefined) setFoco({ t, clave: Date.now() });
    setTabla(false);
  }, [clave]);

  const verDecision = useCallback((d: Decision) => {
    setVistaFijada({ sesion: clave, vista: 'sesion' });
    setSeleccion({ sesion: clave, valor: { tipo: 'decision', id: d.id } });
    const op = d.operacion !== null ? modelo.operaciones[d.operacion] : null;
    enfocar(d.mercado ?? op?.mercado, d.t === null ? null : d.t - 60);
  }, [clave, modelo, enfocar]);
  const verOperacion = useCallback((id: number) => {
    const o = modelo.operaciones[id];
    setSeleccion({ sesion: clave, valor: { tipo: 'operacion', id } });
    if (o) enfocar(o.mercado, o.entrada?.t ?? o.salida?.t);
  }, [clave, modelo, enfocar]);
  const verEvento = useCallback((item: ItemCronologia) => {
    const deDecision = item.categoria === 'decision' || item.categoria === 'rechazo';
    if (deDecision && item.decision !== null) verDecision(modelo.decisiones[item.decision]);
    else if (item.operacion !== null) verOperacion(item.operacion);
    else {
      setSeleccion({ sesion: clave, valor: { tipo: 'evento', linea: item.linea } });
      enfocar(item.mercado, item.t);
    }
  }, [clave, modelo, verDecision, verOperacion, enfocar]);
  const ir = useCallback((s: Seleccion) => {
    if (s.tipo === 'decision') verDecision(modelo.decisiones[s.id]);
    else if (s.tipo === 'operacion') verOperacion(s.id);
    else setSeleccion({ sesion: clave, valor: s });
  }, [clave, modelo, verDecision, verOperacion]);
  const cerrarDetalle = useCallback(() => setSeleccion(null), []);
  const elegirMarca = useCallback((id: string) => {
    if (id[0] === MARCA_PLATAFORMA) {
      // Entrada o cierre informados por la plataforma: sus etapas están en la vista de ejecución.
      setVistaFijada({ sesion: clave, vista: 'ejecucion' });
      return;
    }
    const n = Number(id.slice(1));
    if (id[0] === 'd' && modelo.decisiones[n]) verDecision(modelo.decisiones[n]);
    else if (modelo.operaciones[n]) verOperacion(n);
  }, [clave, modelo, verDecision, verOperacion]);

  const operacionEnFoco = useMemo(() => {
    if (elegida?.tipo === 'operacion') return modelo.operaciones[elegida.id] ?? null;
    if (elegida?.tipo === 'decision') {
      const d = modelo.decisiones[elegida.id];
      if (d && d.operacion !== null) return modelo.operaciones[d.operacion];
    }
    return modelo.posicion;
  }, [elegida, modelo]);
  const marcas = useMemo(
    () => (ejecucion ? marcasDeEjecucion(modelo, ejecucion, mercado, elegida) : marcasDe(modelo, mercado, elegida)),
    [modelo, ejecucion, mercado, elegida]);
  const lineasPrecio = useMemo(
    () => (ejecucion ? lineasDeEjecucion(operacionAbierta(ejecucion), mercado) : lineasDe(operacionEnFoco, mercado)),
    [ejecucion, operacionEnFoco, mercado]);
  const ultimaExterna = useMemo(
    () => (ejecucion && ultima ? decisionExterna(ejecucion, modelo, ultima.id) : null), [ejecucion, modelo, ultima]);
  const velas = mercado ? modelo.velas[mercado] ?? [] : [];
  const lineaElegida = elegida?.tipo === 'evento' ? elegida.linea
    : elegida?.tipo === 'decision' ? modelo.decisiones[elegida.id]?.linea ?? null : null;
  const avisos = [
    ...(reglasCargadas && !reglas ? ['No se pudieron leer las reglas de motor.py. El margen, la meta y el premio quedan sin dato.'] : []),
    ...modelo.avisos,
  ];
  const contexto = modelo.contexto;

  return (
    <div className={`app${elegida ? ' con-detalle' : ''}`}>
      <Cabecera
        modelo={modelo} estado={diario.estado} conexion={diario.conexion} ausente={diario.ausente}
        ultimaRespuesta={diario.ultimaRespuesta} ahora={ahora} lista={lista} origen={origen} sesion={sesion}
        onSesion={elegirSesion} onOrigen={elegirOrigen} ejecucion={ejecucion}
      />
      {avisos.length ? (
        <ul className="avisos" aria-label="Advertencias sobre los datos">
          {avisos.map((a) => <li key={a}><span aria-hidden="true">!</span> Advertencia: {a}</li>)}
        </ul>
      ) : null}
      {!sesion ? (
        <SinSesiones carpeta={lista.carpeta} existe={lista.existeCarpeta} cargada={lista.cargada} error={lista.error} demo={origen === 'demo'} onDemo={() => elegirOrigen('demo')} />
      ) : (
        <>
          {ejecucion ? <AvisosEjecucion ej={ejecucion} /> : null}
          <nav className="vistas" aria-label="Vista del panel">
            {([
              ['sesion', 'Sesión', 'decisión, posición y cronología'],
              ['escaner', 'Escáner', escaner.registrado ? `${escaner.conteo.aptos} aptos de ${escaner.conteo.publicados} · corte ${escaner.cortes}` : 'ranking no registrado'],
              ...(ejecucion ? [['ejecucion', 'Ejecución', `${etiquetaModo(ejecucion.modo)} · ${ejecucion.estado?.estado ?? 'sin estado'}`]] : []),
              ['camino', 'Camino a Live', 'qué falta'],
            ] as [Vista, string, string][]).map(([clave_, titulo, detalle]) => (
              <button key={clave_} type="button" className={`vista${vista === clave_ ? ' activa' : ''}`} aria-pressed={vista === clave_} onClick={() => setVistaFijada({ sesion: clave, vista: clave_ })}>
                <Icono nombre={clave_} />
                {titulo} <span className="tenue">{detalle}</span>
              </button>
            ))}
          </nav>
          {vista === 'camino' ? (
            <main className="tablero-camino">
              <Camino fichas={lista.fichas} reglas={reglas} demo={origen === 'demo'} onSesion={elegirSesion} />
            </main>
          ) : vista === 'escaner' ? (
            <main className="tablero-escaner">
              <Escaner
                modelo={modelo} escaner={escaner} onDecision={verDecision}
                escenario={(elegir) => <Escenario modelo={modelo} escaner={escaner} preferido="torres" serie={clave} onElegir={elegir} />}
              />
            </main>
          ) : vista === 'ejecucion' && ejecucion ? (
            <main className="tablero-ejecucion">
              <VistaEjecucion ej={ejecucion} modelo={modelo} onDecision={verDecision} />
            </main>
          ) : (
          <>
          {ejecucion ? <ResumenEjecucion ej={ejecucion} /> : <Resumen modelo={modelo} reglas={reglas} />}
          <Escenario modelo={modelo} escaner={escaner} preferido="relieve" serie={clave} externa={!!ejecucion} />
          <main className="tablero">
            <Panel
              titulo="Velas de 1 minuto"
              nota="Precios de marca · apertura, máximo, mínimo y cierre"
              className="velas"
              id="velas"
              acciones={(
                <>
                  <div className="pestanas" role="group" aria-label="Mercado del gráfico">
                    {modelo.mercados.map((x) => (
                      <button key={x} type="button" className={`pestana${x === mercado ? ' activa' : ''}`} aria-pressed={x === mercado} onClick={() => setMercadoFijado({ sesion: clave, mercado: x })}>
                        {x}
                      </button>
                    ))}
                  </div>
                  <button type="button" className={`filtro${tabla ? ' activo' : ''}`} aria-pressed={tabla} onClick={() => setTabla(!tabla)}>Tabla</button>
                </>
              )}
            >
              <GraficoVelas velas={velas} decimales={mercado ? modelo.decimales[mercado] ?? 2 : 2} marcas={marcas} lineas={lineasPrecio} foco={foco} serie={`${clave}:${mercado ?? ''}`} tabla={tabla} replay={modelo.tipo === 'replay'} onMarca={elegirMarca} />
              {velas.length ? (
                <ul className="leyenda" aria-label="Símbolos del gráfico">
                  <li title="El círculo va sobre la última vela cerrada que vio el modelo. Su cierre es la hora de referencia de la decisión."><span className="glifo circulo" style={{ background: COLOR.propuesta }} /> Propuesta de Codex, sobre la última vela que vio</li>
                  <li><span className="glifo circulo" style={{ background: COLOR.espera }} /> Espera</li>
                  <li><span className="glifo flecha" /> {ejecucion ? 'Entrada ejecutada en la plataforma' : 'Entrada simulada'}</li>
                  <li><span className="glifo cuadrado" /> {ejecucion ? 'Cierre confirmado por la plataforma' : 'Salida simulada'}</li>
                  <li><span className="glifo vela" style={{ background: COLOR.alza }} /> Alza</li>
                  <li><span className="glifo vela" style={{ background: COLOR.baja }} /> Baja</li>
                  {contexto.estado === 'reconstruido' ? (
                    <li title="El contexto inicial no trae hora por vela. Se ubicó en los minutos anteriores a COMIENZO."><span className="glifo vela tenue-vela" /> Contexto inicial · {contexto.velas} velas con hora reconstruida</li>
                  ) : null}
                  {lineasPrecio.length ? <li>Líneas: precios registrados de la operación</li> : null}
                </ul>
              ) : null}
            </Panel>
            <div className="lateral">
              <TarjetaDecision modelo={modelo} onVer={verDecision} externa={ultimaExterna} />
              {ejecucion ? <PosicionPlataforma ej={ejecucion} /> : <TarjetaPosicion modelo={modelo} onVer={verOperacion} />}
            </div>
            <Detalle modelo={modelo} seleccion={elegida} onCerrar={cerrarDetalle} onIr={ir} />
            <div className="inferior">
              <Cronologia items={modelo.cronologia} mercados={modelo.mercados} agentes={modelo.agentes} elegida={lineaElegida} onElegir={verEvento} />
              {ejecucion
                ? <OperacionesPlataforma ej={ejecucion} />
                : <Operaciones modelo={modelo} elegida={elegida?.tipo === 'operacion' ? elegida.id : null} onElegir={verOperacion} />}
              <CurvaEquity modelo={modelo} reglas={reglas} onPunto={(linea) => setSeleccion({ sesion: clave, valor: { tipo: 'evento', linea } })} />
            </div>
          </main>
          </>
          )}
        </>
      )}
      <footer className="pie">
        Panel local de solo lectura. No inicia Codex, no pide claves, no envía órdenes y no modifica el piloto.
        {reglas ? ` Reglas de la cuenta leídas de ${reglas.fuente}.` : ''}
        {ejecucion
          ? ' Esta sesión registra ejecución externa: posiciones, fills y saldo los informa la plataforma.'
          : ' Los resultados son de una simulación.'}
      </footer>
    </div>
  );
}

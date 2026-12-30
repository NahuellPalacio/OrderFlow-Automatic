import type { ReactNode } from 'react';
import { horaDeSegundos, numero, porcentaje, usd } from '../formato';
import type { FuenteEquity, ModeloSesion } from '../modelo';
import type { Reglas } from '../tipos';
import { Hora, SinDato } from './basicos';

const FUENTE: Record<FuenteEquity, string> = {
  DECISION: 'la última DECISION', SALIDA: 'la última SALIDA', RESUMEN: 'el RESUMEN', INICIO_NIVEL: 'el inicio del nivel',
};

function Tarjeta({ rotulo, valor, tono = '', children, ayuda }: {
  rotulo: string; valor: ReactNode; tono?: string; children?: ReactNode; ayuda?: string;
}) {
  return (
    <article className="tarjeta" title={ayuda}>
      <h3 className="tarjeta-rotulo">{rotulo}</h3>
      <div className={`tarjeta-valor num ${tono}`}>{valor}</div>
      <div className="tarjeta-pie">{children}</div>
    </article>
  );
}

function Barra({ fraccion, tono, texto }: { fraccion: number; tono: string; texto: string }) {
  const ancho = Math.max(0, Math.min(1, fraccion)) * 100;
  return (
    <div className="barra" role="img" aria-label={texto}>
      <div className={`barra-relleno ${tono}`} style={{ width: `${ancho}%` }} />
    </div>
  );
}

export function Resumen({ modelo: m, reglas }: { modelo: ModeloSesion; reglas: Reglas | null }) {
  const i = m.indicadores;
  const inicio = numero(reglas?.inicio);
  const piso = numero(reglas?.piso);
  const reserva = numero(reglas?.reserva_usd);
  const sinCartera = m.tipo === 'comprobacion';
  const pnl = i.pnlRealizado;
  const palabra = pnl > 0.004 ? 'Ganancia' : pnl < -0.004 ? 'Pérdida' : 'Sin resultado';
  const tonoPnl = pnl > 0.004 ? 'gana' : pnl < -0.004 ? 'pierde' : '';
  const margenInicial = inicio !== null && piso !== null ? inicio - piso : null;
  const alerta = i.margenPiso !== null && reserva !== null && i.margenPiso <= reserva * 2;
  const niveles = i.objetivoNivel ?? Math.max(i.nivel ?? 0, m.niveles.length);

  return (
    <section className="resumen" aria-label="Resumen de la cuenta simulada">
      <Tarjeta
        rotulo="Equity más reciente"
        valor={i.equity ? usd(i.equity.valor) : <SinDato />}
        ayuda="Última equity escrita en el diario. El motor no la registra minuto a minuto."
      >
        {i.equity ? (
          <>
            Según {FUENTE[i.equity.fuente]} · {i.equity.utc ? <Hora utc={i.equity.utc} /> : 'sin hora'}
            {i.equity.horaInferida ? ' (última hora del diario)' : ''}
            <br />
            {i.equity.conPosicion ? 'Incluye el flotante de la posición abierta' : 'Sin posición: coincide con el saldo'}
            {i.flotante ? (
              <>
                <br />
                <span className="estimacion">Estimación</span> flotante {usd(i.flotante.valor, true)} al cierre de {horaDeSegundos(i.flotante.t, false)}
              </>
            ) : null}
          </>
        ) : sinCartera ? 'La comprobación de datos no simula una cuenta' : 'El diario todavía no trae una equity'}
      </Tarjeta>

      <Tarjeta
        rotulo="PnL realizado del nivel"
        valor={sinCartera ? <SinDato /> : usd(pnl, true)}
        tono={tonoPnl}
        ayuda="Suma del PnL de las SALIDA del nivel actual. Ya incluye comisiones, fricción y swap. No incluye posiciones abiertas."
      >
        {sinCartera ? 'Sin operaciones simuladas' : (
          <>
            <span className={tonoPnl}>{palabra}</span> · {i.cerradasNivel} operaci{i.cerradasNivel === 1 ? 'ón cerrada' : 'ones cerradas'}
            <br />
            Saldo realizado {i.saldo ? usd(i.saldo.valor) : <SinDato />}
            {i.saldo?.fuente === 'motor' ? ' (inicio del nivel)' : ''}
          </>
        )}
      </Tarjeta>

      <Tarjeta
        rotulo="Margen al piso"
        valor={i.margenPiso !== null ? usd(i.margenPiso) : <SinDato />}
        tono={alerta ? 'alerta' : ''}
        ayuda="Equity más reciente menos el piso del motor. Tocar el piso termina el intento."
      >
        {i.margenPiso !== null && margenInicial ? (
          <Barra fraccion={i.margenPiso / margenInicial} tono={alerta ? 'alerta' : 'cian'} texto={`Queda ${porcentaje(i.margenPiso / margenInicial, 0)} del margen inicial`} />
        ) : null}
        {alerta ? <><span className="alerta">Alerta: cerca del corte interno</span><br /></> : null}
        Piso {piso !== null ? usd(piso) : <SinDato />}
        {m.resumen?.menorDistancia ? <> · menor distancia registrada {usd(m.resumen.menorDistancia)}</> : null}
      </Tarjeta>

      <Tarjeta
        rotulo="Nivel actual"
        valor={i.nivel !== null ? <>Nivel {i.nivel}{i.objetivoNivel ? <span className="tarjeta-sub"> de {i.objetivoNivel}</span> : null}</> : <SinDato />}
        ayuda="Cada nivel empieza de nuevo con la cuenta inicial. Los niveles no se suman."
      >
        {niveles > 0 && i.nivel !== null ? (
          <ol className="escalones" aria-label="Niveles de la sesión">
            {Array.from({ length: niveles }, (_, k) => k + 1).map((n) => {
              const ficha = m.niveles.find((x) => x.nivel === n);
              const estado = ficha?.superado ? 'superado' : n === i.nivel ? 'actual' : 'pendiente';
              return <li key={n} className={`escalon ${estado}`} title={`Nivel ${n}: ${estado}`}>{n}{ficha?.superado ? ' ✓' : ''}</li>;
            })}
          </ol>
        ) : null}
        {i.objetivoNivel !== null ? (
          <>Objetivo: nivel {i.objetivoNivel} · premio simulado {i.premioObjetivo ? usd(i.premioObjetivo).replace(',00', '') : <SinDato />}</>
        ) : 'Objetivo de la sesión sin dato'}
      </Tarjeta>

      <Tarjeta
        rotulo="Progreso a la meta del nivel"
        valor={i.progreso !== null ? porcentaje(Math.max(0, i.progreso)) : <SinDato />}
        ayuda="Ganancia del nivel sobre la ganancia exigida. Se calcula con la equity más reciente."
      >
        {i.progreso !== null ? <Barra fraccion={i.progreso} tono="cian" texto={`Progreso ${porcentaje(Math.max(0, i.progreso))}`} /> : null}
        {i.meta && i.gananciaNivel !== null && inicio !== null ? (
          <>{usd(i.gananciaNivel, true)} de {usd(i.meta.valor - inicio)} · meta {usd(i.meta.valor)}</>
        ) : i.meta ? <>Meta {usd(i.meta.valor)}</> : 'Meta del nivel sin dato'}
      </Tarjeta>
    </section>
  );
}

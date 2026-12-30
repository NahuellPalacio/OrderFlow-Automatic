import { nombreMotivo, numero, precio, usd } from '../formato';
import type { ModeloSesion } from '../modelo';
import { Hora, Panel, SinDato, Vacio } from './basicos';

export function Operaciones({ modelo: m, elegida, onElegir }: {
  modelo: ModeloSesion; elegida: number | null; onElegir: (operacion: number) => void;
}) {
  const cerradas = m.operaciones.filter((o) => o.salida).reverse();
  const informadas = m.resumen?.cerradas ?? null;
  const c = m.resumen?.costos ?? null;
  const difiere = informadas !== null && informadas !== cerradas.length;
  return (
    <Panel
      titulo="Operaciones cerradas"
      nota={`${cerradas.length} ${cerradas.length === 1 ? 'operación cerrada' : 'operaciones cerradas'}${difiere ? ` en el diario · el resumen informa ${informadas}` : ''}`}
      className="operaciones"
      id="operaciones"
    >
      {cerradas.length === 0 ? (
        <Vacio titulo="Cero operaciones cerradas">
          El diario no registra ninguna SALIDA. Una propuesta o una ENTRADA sola no cuentan como operación cerrada.
        </Vacio>
      ) : (
        <ol className="ops">
          {cerradas.map((o) => {
            const pnl = numero(o.salida?.pnl);
            const tono = pnl === null ? '' : pnl < 0 ? 'pierde' : 'gana';
            const swap = o.swaps.reduce((s, x) => s + (numero(x.importe) ?? 0), 0);
            return (
              <li key={o.id}>
                <button type="button" className={`op${elegida === o.id ? ' elegido' : ''}`} onClick={() => onElegir(o.id)}>
                  <span className="op-fila">
                    <strong>{o.lado ?? 'Lado sin dato'} {o.mercado ?? ''}</strong>
                    <span className={`op-pnl num ${tono}`}>
                      {pnl === null ? <SinDato /> : <>{pnl < 0 ? 'Pérdida' : 'Ganancia'} {usd(pnl, true)}</>}
                    </span>
                  </span>
                  <span className="op-fila tenue">
                    <span>
                      <span className="evento-nivel">N{o.nivel ?? '?'}</span>{' '}
                      {o.entrada ? <><Hora utc={o.entrada.utc} seg={false} /> a <span className="num">{precio(o.entrada.precio)}</span></> : 'Entrada sin dato'}
                      {' → '}
                      <Hora utc={o.salida?.utc} seg={false} /> a <span className="num">{precio(o.salida?.precio)}</span>
                    </span>
                  </span>
                  <span className="op-fila tenue">
                    <span>Motivo: {nombreMotivo(o.salida?.motivo ?? null)}</span>
                    <span className="num">Saldo {usd(o.salida?.saldo)}</span>
                  </span>
                  {o.swaps.length || o.ambiguas.length ? (
                    <span className="op-fila tenue">
                      <span>
                        {o.swaps.length ? `Swap registrado ${usd(swap)} (ya incluido en el PnL)` : ''}
                        {o.swaps.length && o.ambiguas.length ? ' · ' : ''}
                        {o.ambiguas.length ? 'Vela ambigua: se tomó el peor resultado' : ''}
                      </span>
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ol>
      )}
      <div className="costos">
        <h3 className="subtitulo">Costos de la sesión</h3>
        {c ? (
          <>
            <p className="num">Comisión {usd(c.comision)} · Swap {usd(c.swap)} · Fricción {usd(c.friccion)}</p>
            <p className="tenue chico">
              Informados por el RESUMEN. El PnL y la equity ya los incluyen: la comisión y el swap se descontaron del saldo
              y la fricción está dentro de los precios. No hay que restarlos otra vez.
            </p>
          </>
        ) : (
          <p className="tenue chico">
            Sin dato hasta que el diario traiga el RESUMEN. El PnL de cada SALIDA ya es neto de comisiones, fricción y swap.
          </p>
        )}
      </div>
    </Panel>
  );
}

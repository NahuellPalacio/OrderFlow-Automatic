import { useMemo, useState } from 'react';
import type { Categoria, ItemCronologia } from '../modelo';
import { Hora, Panel, Vacio } from './basicos';

const FILTROS: { clave: Categoria; rotulo: string }[] = [
  { clave: 'decision', rotulo: 'Decisiones' },
  { clave: 'ejecucion', rotulo: 'Ejecuciones' },
  { clave: 'rechazo', rotulo: 'Vetos/descartes' },
  { clave: 'nivel', rotulo: 'Niveles' },
  { clave: 'costo', rotulo: 'Costos' },
  { clave: 'sistema', rotulo: 'Sesión' },
  { clave: 'escaner', rotulo: 'Escáner' },
  { clave: 'estado', rotulo: 'Estado y conciliación' },
  { clave: 'marcas', rotulo: 'Marcas' },
  { clave: 'desconocido', rotulo: 'Desconocidos' },
];
const INICIALES: Categoria[] = ['decision', 'ejecucion', 'rechazo', 'nivel', 'costo', 'sistema', 'desconocido'];
const TANDA = 120;

interface Props {
  items: ItemCronologia[];
  mercados: string[];
  agentes: string[];
  elegida: number | null;
  onElegir: (item: ItemCronologia) => void;
}

export function Cronologia({ items, mercados, agentes, elegida, onElegir }: Props) {
  const [activos, setActivos] = useState<Set<Categoria>>(() => new Set(INICIALES));
  const [mercado, setMercado] = useState('');
  const [agente, setAgente] = useState('');
  const [limite, setLimite] = useState(TANDA);

  const cuenta = useMemo(() => {
    const c = {} as Record<Categoria, number>;
    for (const i of items) c[i.categoria] = (c[i.categoria] ?? 0) + 1;
    return c;
  }, [items]);
  const visibles = useMemo(() => {
    const filtrados = items.filter((i) => activos.has(i.categoria)
      && (!mercado || i.mercado === mercado)
      && (!agente || i.agente === agente));
    return filtrados.reverse();
  }, [items, activos, mercado, agente]);

  const alternar = (clave: Categoria): void => {
    const nuevo = new Set(activos);
    if (nuevo.has(clave)) nuevo.delete(clave);
    else nuevo.add(clave);
    setActivos(nuevo);
    setLimite(TANDA);
  };

  return (
    <Panel
      titulo="Cronología"
      nota={`${visibles.length} de ${items.length} · recientes arriba`}
      className="cronologia"
      id="cronologia"
      acciones={(
        <>
          {mercados.length > 1 ? (
            <select aria-label="Filtrar por mercado" value={mercado} onChange={(e) => setMercado(e.target.value)}>
              <option value="">Todos los mercados</option>
              {mercados.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          ) : null}
          {agentes.length ? (
            <select aria-label="Filtrar por agente" value={agente} onChange={(e) => setAgente(e.target.value)}>
              <option value="">Todos los agentes</option>
              {agentes.map((x) => <option key={x} value={x}>Agente {x}</option>)}
            </select>
          ) : null}
        </>
      )}
    >
      <div className="filtros" role="group" aria-label="Filtros de la cronología">
        {FILTROS.filter((f) => (f.clave !== 'desconocido' && f.clave !== 'escaner' && f.clave !== 'estado') || cuenta[f.clave]).map((f) => (
          <button
            key={f.clave} type="button" className={`filtro${activos.has(f.clave) ? ' activo' : ''}`}
            aria-pressed={activos.has(f.clave)} onClick={() => alternar(f.clave)}
          >
            {f.rotulo} <span className="num">{cuenta[f.clave] ?? 0}</span>
          </button>
        ))}
      </div>
      {visibles.length === 0 ? (
        <Vacio titulo="Ningún evento coincide con los filtros">Activá más categorías o quitá el filtro de mercado.</Vacio>
      ) : (
        <ol className="eventos">
          {visibles.slice(0, limite).map((i) => (
            <li key={i.linea}>
              <button
                type="button" className={`evento tono-${i.tono}${elegida === i.linea ? ' elegido' : ''}`}
                onClick={() => onElegir(i)} aria-current={elegida === i.linea ? 'true' : undefined}
              >
                <span className="evento-linea num" title="Número de línea en el diario">{i.linea}</span>
                <span className="evento-hora">{i.utc ? <Hora utc={i.utc} /> : <span className="tenue">sin hora</span>}</span>
                <span className="evento-texto">
                  <span className="evento-titulo">
                    <span className="evento-punto" aria-hidden="true" />
                    {i.titulo}
                    {i.nivel !== null ? <span className="evento-nivel">N{i.nivel}</span> : null}
                  </span>
                  {i.detalle ? <span className="evento-detalle">{i.detalle}</span> : null}
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      {visibles.length > limite ? (
        <button type="button" className="boton-secundario" onClick={() => setLimite(limite + TANDA * 2)}>
          Mostrar eventos anteriores ({visibles.length - limite} más)
        </button>
      ) : null}
    </Panel>
  );
}

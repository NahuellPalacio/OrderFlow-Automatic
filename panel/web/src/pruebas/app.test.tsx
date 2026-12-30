// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { FichaSesion, Linea } from '../tipos';
import { escenario, REGLAS, respuesta } from './util';

function ficha(id: string, lineas: Linea[], extra: Partial<FichaSesion> = {}): FichaSesion {
  const comienzo = lineas.find((l) => l.evento.tipo === 'COMIENZO')?.evento;
  const resumen = lineas.find((l) => l.evento.tipo === 'RESUMEN')?.evento;
  return {
    id, origen: 'real', forma: 'carpeta', creada_utc: '2026-12-24T12:46:32Z', tamano: 990,
    modificado_utc: '2026-12-24T12:46:51Z', segundos_sin_cambios: 900, lineas: lineas.length, advertencias: 0,
    decisiones: 1, primer_tipo: 'COMIENZO', ultimo_tipo: 'RESUMEN', ultimo_utc: null, modo: null, parcial: false,
    agentes: [],
    comienzo: comienzo ? {
      utc: comienzo.utc as string, modelo: comienzo.modelo as string, mercados: comienzo.mercados as string[],
      consultas_maximas: comienzo.consultas_maximas as number, objetivo_nivel: comienzo.objetivo_nivel as number,
    } : null,
    resumen: resumen ? {
      estado: resumen.estado as string, nivel: 1, equity_usd: '5000.00', posicion_abierta: false,
      operaciones_cerradas: 0, consultas: 1, mercados: null,
    } : null,
    interrumpido: null, ...extra,
  };
}

// jsdom no dibuja lienzos: el gráfico se reemplaza por un doble que no pinta nada.
vi.mock('lightweight-charts', () => {
  const serie = { applyOptions: vi.fn(), setData: vi.fn(), createPriceLine: vi.fn(() => ({})), removePriceLine: vi.fn() };
  const escala = { fitContent: vi.fn(), setVisibleLogicalRange: vi.fn() };
  return {
    CandlestickSeries: {}, ColorType: { Solid: 'solid' }, CrosshairMode: { Normal: 0 }, LineStyle: { Solid: 0, Dashed: 2 },
    TickMarkType: { Year: 0, Month: 1, DayOfMonth: 2, Time: 3, TimeWithSeconds: 4 },
    createChart: vi.fn(() => ({ addSeries: () => serie, timeScale: () => escala, subscribeCrosshairMove: vi.fn(), subscribeClick: vi.fn(), remove: vi.fn() })),
    createSeriesMarkers: vi.fn(() => ({ setMarkers: vi.fn() })),
  };
});

/** Monitor falso: responde como la API local, sin red. */
function monitor(sesiones: Record<string, Linea[]>): { pedidos: string[] } {
  const pedidos: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (ruta: string) => {
    pedidos.push(ruta);
    const json = (cuerpo: unknown): Response => new Response(JSON.stringify(cuerpo), { status: 200 });
    if (ruta.startsWith('/api/reglas')) return json({ reglas: REGLAS });
    if (ruta.startsWith('/api/sesiones?')) {
      return json({
        origen: 'real', carpeta: 'resultados', existe_carpeta: true, hora_servidor_utc: '2026-12-24T13:00:00Z',
        sesiones: Object.entries(sesiones).map(([id, l]) => ficha(id, l)),
      });
    }
    const id = decodeURIComponent(ruta.split('/')[3]);
    if (!sesiones[id]) return new Response('{}', { status: 404 });
    const yaLeido = ruta.includes('cursor=');
    return json(respuesta(id, yaLeido ? [] : sesiones[id], { segundos_sin_cambios: 900 }));
  }));
  return { pedidos };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

describe('pantalla del caso real de aceptación', () => {
  it('muestra la propuesta de solo lectura sin operación ni gráfico inventado', async () => {
    monitor({ '20261224T124632-055624Z': escenario('caso-real') });
    render(<App />);
    // El título aparece en la tarjeta de la decisión y en su fila de la cronología.
    expect(await screen.findAllByText('SHORT propuesto en NAS100')).toHaveLength(2);

    const cabecera = screen.getByRole('banner');
    expect(within(cabecera).getByText('SIMULACIÓN')).toBeTruthy();
    expect(within(cabecera).getByText('IA verificada')).toBeTruthy();
    expect(within(cabecera).getByText('Automático')).toBeTruthy();
    expect(within(cabecera).getByText('NAS100 · BTCUSDT · ETHUSDT')).toBeTruthy();
    expect(within(cabecera).getByText('Sin posición abierta')).toBeTruthy();
    expect(cabecera.textContent).toContain('1/1 consultas');
    expect(cabecera.textContent).not.toContain('DEMOSTRACIÓN');

    const decision = screen.getByRole('region', { name: 'Última decisión de Codex' });
    expect(within(decision).getByText('SHORT propuesto en NAS100')).toBeTruthy();
    expect(within(decision).getByText('Solo lectura')).toBeTruthy();
    expect(within(decision).getByText('Sin ejecución confirmada')).toBeTruthy();
    expect(within(decision).getByText('9 pb')).toBeTruthy();
    expect(within(decision).getByText('20 pb')).toBeTruthy();
    expect(decision.textContent).toContain('NAS100 muestra máximos y mínimos descendentes');
    expect(within(decision).getByText('09:46:00')).toBeTruthy();
    expect(within(decision).getByText('09:46:50')).toBeTruthy();
    expect(decision.textContent).toContain('+50 s');

    const resumen = screen.getByRole('region', { name: 'Resumen de la cuenta simulada' });
    expect(resumen.textContent).toContain('USD 5.000,00');
    expect(resumen.textContent).toContain('USD 250,00');
    expect(resumen.textContent).toContain('Nivel 1 de 4');
    expect(resumen.textContent).toContain('premio simulado USD 1.350');

    const operaciones = screen.getByRole('region', { name: 'Operaciones cerradas' });
    expect(operaciones.textContent).toContain('0 operaciones cerradas');
    expect(within(operaciones).getByText('Cero operaciones cerradas')).toBeTruthy();
    expect(within(screen.getByRole('region', { name: 'Posición simulada' })).getByText('Sin posición abierta')).toBeTruthy();

    expect(screen.getByText('Sin velas registradas para este mercado')).toBeTruthy();
    expect(document.querySelector('canvas')).toBeNull();
    const pagina = document.body.textContent ?? '';
    for (const prohibido of ['Entrada confirmada', 'Venta ejecutada', 'venta ejecutada', 'Entrada SHORT', 'Posición abierta']) {
      expect(pagina).not.toContain(prohibido);
    }
  });

  it('trata el fundamento como texto y no como HTML', async () => {
    const lineas = escenario('caso-real');
    const decision = lineas[1].evento.decision as { fundamento: string };
    decision.fundamento = '<img src=x onerror="window.__inyectado=1"><script>window.__inyectado=1</script> fin';
    monitor({ s1: lineas });
    render(<App />);
    const parrafo = await screen.findByText(/<img src=x onerror/);
    expect(parrafo.querySelector('img')).toBeNull();
    expect(document.querySelector('.fundamento img, .fundamento script')).toBeNull();
    expect((window as unknown as { __inyectado?: number }).__inyectado).toBeUndefined();
  });

  it('explica cómo empezar cuando no hay sesiones y no entra sola en la demostración', async () => {
    const { pedidos } = monitor({});
    render(<App />);
    await screen.findByText('Todavía no hay sesiones en la carpeta resultados');
    expect(screen.getByText('INICIAR.cmd')).toBeTruthy();
    await waitFor(() => expect(pedidos.some((p) => p.startsWith('/api/sesiones?origen=real'))).toBe(true));
    expect(pedidos.some((p) => p.includes('origen=demo'))).toBe(false);
    expect(document.body.textContent).not.toContain('DEMOSTRACIÓN');
  });
});

describe('pestaña Escáner', () => {
  it('muestra el ranking, lo enviado, lo elegido y lo que hizo el simulador', async () => {
    monitor({ 'sesion-escaner': escenario('escaner-piloto') });
    render(<App />);
    const ranking = await screen.findByRole('region', { name: 'Ranking de mercados' });
    expect(screen.getByRole('button', { name: /^Escáner/ }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('banner').textContent).toContain('9 aptos del catálogo · escáner automático');

    const cobertura = screen.getByRole('region', { name: 'Cobertura del escáner' });
    expect(cobertura.textContent).toContain('13 publicados');
    expect(cobertura.textContent).toContain('5 aptos');
    expect(cobertura.textContent).toContain('4 excluidos por datos · 4 fuera por catálogo');
    expect(cobertura.textContent).toContain('Sesión finalizada');
    expect(cobertura.textContent).toContain('6 consultas · 0 abstenciones del escáner');
    expect(cobertura.textContent).toContain('Sin posición abierta');

    const filas = within(ranking).getAllByRole('row').slice(1);
    expect(filas).toHaveLength(13);
    expect(filas[0].textContent).toContain('SP500');
    expect(filas[0].textContent).toContain('Enviado');
    expect(filas[0].textContent).toContain('Top 5');
    expect(filas[2].textContent).toContain('Elegido por Codex');                // NAS100, última propuesta
    const estados = [...ranking.querySelectorAll('td.esc-estado')].map((x) => x.textContent);
    expect(estados.filter((x) => x === 'Apto')).toHaveLength(5);
    expect(estados).toContain('sin profundidad para el nocional de referencia');
    expect(estados.filter((x) => x === 'clase no habilitada: sesión y fricción sin verificar')).toHaveLength(2);
    expect(estados.filter((x) => x === 'clase sin verificar: el catálogo no la publica')).toHaveLength(2);

    // El conjunto exacto de cada consulta y su desenlace, sin convertir propuestas en operaciones.
    expect(ranking.textContent).toContain('Enviados: SOL, SP500, XRP, NAS100, SIM001');
    expect(ranking.textContent).toContain('Con posición: NAS100');
    expect(ranking.textContent).toContain('LONG propuesto en NAS100 · Entrada confirmada');
    expect(ranking.textContent).toContain('CERRAR propuesto · Cierre confirmado');
    expect(ranking.textContent).toContain('ESPERAR · sin entrada · Sin orden que ejecutar');
    expect(ranking.textContent).toContain('SHORT propuesto en SOL · Vetada por el escáner');
    expect(ranking.textContent).toContain('LONG propuesto en NAS100 · Descartada');

    // Buscar no cambia el puesto que fijó el escáner.
    fireEvent.change(within(ranking).getByLabelText('Buscar símbolo'), { target: { value: 'nas' } });
    const filtradas = within(ranking).getAllByRole('row').slice(1);
    expect(filtradas).toHaveLength(1);
    expect(filtradas[0].textContent?.startsWith('3')).toBe(true);
    expect(ranking.textContent).toContain('1 de 13 · vista personalizada');

    // Al elegir una fila se abre su desglose. Sin justificación inventada.
    fireEvent.change(within(ranking).getByLabelText('Buscar símbolo'), { target: { value: '' } });
    fireEvent.click(within(ranking).getByRole('button', { name: 'SP500' }));
    const detalle = screen.getByRole('region', { name: 'SP500 · velas y desglose' });
    expect(detalle.textContent).toContain('Puntaje 75,00 · puesto 1');
    expect(detalle.textContent).toContain('No es una probabilidad de éxito');
    expect(detalle.textContent).toContain('Codex recibió este mercado en la consulta 6 y propuso LONG en NAS100.');
    expect(detalle.querySelector('.fundamento')).toBeNull();
    fireEvent.click(within(ranking).getByRole('button', { name: 'XAU' }));
    expect(screen.getByRole('region', { name: 'XAU · velas y desglose' }).textContent).toContain('Fuera por catálogo: clase no habilitada');

    // La vista de sesión conserva la lista exacta que recibió Codex.
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Vista del panel' })).getByRole('button', { name: /^Sesión/ }));
    const decision = await screen.findByRole('region', { name: 'Última decisión de Codex' });
    expect(decision.textContent).toContain('Lista enviada por el escáner en la consulta 6: SP500, XRP, NAS100, ETH, BTC');
    expect(within(decision).getByText('Descartada')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Operaciones cerradas' }).textContent).toContain('1 operación cerrada');
  });

  it('una decisión de solo lectura marca lo elegido pero nunca una entrada', async () => {
    monitor({ verificacion: escenario('escaner-solo-lectura') });
    render(<App />);
    const ranking = await screen.findByRole('region', { name: 'Ranking de mercados' });
    expect(ranking.textContent).toContain('SHORT propuesto en XRP · Solo lectura');
    expect(within(ranking).getAllByText('Elegido por Codex')).toHaveLength(1);
    const pagina = document.body.textContent ?? '';
    for (const prohibido of ['Entrada confirmada', 'Posición simulada abierta', 'Entrada SHORT']) expect(pagina).not.toContain(prohibido);
    fireEvent.click(within(ranking).getByRole('button', { name: 'XRP' }));
    const detalle = screen.getByRole('region', { name: 'XRP · velas y desglose' });
    expect(within(detalle).getByText('Solo lectura')).toBeTruthy();
    expect(detalle.textContent).toContain('no se aplica a la cartera simulada');
  });

  it('sin WebGL el 3D se reemplaza por un aviso, y Camino a Live dice que falta evidencia', async () => {
    monitor({ 'sesion-escaner': escenario('escaner-solo-lectura') });
    render(<App />);
    const escena = await screen.findByRole('region', { name: 'Escena 3D' });
    expect(within(escena).getByRole('heading', { name: 'Ranking en torres' })).toBeTruthy();
    expect(escena.textContent).toContain('no puede dibujar en 3D');
    expect(document.querySelector('canvas')).toBeNull();
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Vista del panel' })).getByRole('button', { name: /^Camino a Live/ }));
    const portada = screen.getByRole('region', { name: 'Estado del camino a live' });
    expect(portada.textContent).toContain('no hay ninguna operación cerrada');
    expect(screen.getByRole('region', { name: 'Los pasos, en orden' }).textContent).toContain('El panel no puede activarlo');
  });

  it('un diario anterior muestra «Ranking no registrado» sin inventarlo', async () => {
    monitor({ '20261224T124632-055624Z': escenario('caso-real') });
    render(<App />);
    await screen.findByRole('region', { name: 'Última decisión de Codex' });
    const pestana = screen.getByRole('button', { name: /^Escáner/ });
    expect(pestana.getAttribute('aria-pressed')).toBe('false');           // una sesión 0.3 abre en su vista de siempre
    expect(pestana.textContent).toContain('ranking no registrado');
    fireEvent.click(pestana);
    expect(await screen.findByText('Ranking no registrado')).toBeTruthy();
    expect(document.querySelector('.esc-ranking')).toBeNull();
    expect(document.body.textContent).toContain('el panel no lo reconstruye');
  });
});

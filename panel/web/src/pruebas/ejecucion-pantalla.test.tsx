// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { FichaSesion, Linea } from '../tipos';
import { escenario, REGLAS, respuesta } from './util';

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

function ficha(id: string, lineas: Linea[]): FichaSesion {
  const comienzo = lineas.find((l) => l.evento.tipo === 'COMIENZO')?.evento;
  return {
    id, origen: 'real', forma: 'carpeta', creada_utc: '2027-01-01T12:00:12Z', tamano: 990,
    modificado_utc: '2027-01-01T13:31:00Z', segundos_sin_cambios: 900, lineas: lineas.length, advertencias: 0,
    decisiones: 1, primer_tipo: lineas[0].evento.tipo as string, ultimo_tipo: 'EJ_FIN_SESION', ultimo_utc: null, modo: null,
    parcial: false, agentes: [],
    comienzo: comienzo ? {
      utc: comienzo.utc as string, modelo: comienzo.modelo as string, mercados: comienzo.mercados as string[],
      consultas_maximas: comienzo.consultas_maximas as number, objetivo_nivel: comienzo.objetivo_nivel as number,
      modo: (comienzo.modo as string | undefined) ?? null,
    } : null,
    resumen: null, interrumpido: null,
  };
}

/** Monitor falso: responde como la API local, sin red. Registra el método de cada pedido. */
function monitor(sesiones: Record<string, Linea[]>): { pedidos: { ruta: string; metodo: string }[] } {
  const pedidos: { ruta: string; metodo: string }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (ruta: string, opciones?: RequestInit) => {
    pedidos.push({ ruta, metodo: opciones?.method ?? 'GET' });
    const json = (cuerpo: unknown): Response => new Response(JSON.stringify(cuerpo), { status: 200 });
    if (ruta.startsWith('/api/reglas')) return json({ reglas: REGLAS });
    if (ruta.startsWith('/api/sesiones?')) {
      return json({
        origen: 'real', carpeta: 'resultados', existe_carpeta: true, hora_servidor_utc: '2027-01-01T13:40:00Z',
        sesiones: Object.entries(sesiones).map(([id, l]) => ficha(id, l)),
      });
    }
    const id = decodeURIComponent(ruta.split('/')[3]);
    if (!sesiones[id]) return new Response('{}', { status: 404 });
    return json(respuesta(id, ruta.includes('cursor=') ? [] : sesiones[id], { segundos_sin_cambios: 900 }));
  }));
  return { pedidos };
}

const DE_SIMULACION = ['Sin posición abierta', 'Posición simulada', 'Entrada simulada', 'Salida simulada',
  'Cero operaciones cerradas', 'premio simulado', 'posición simulada', 'cuenta simulada'];

/** Botón de una vista del panel. El selector de sesión también dice «Sesión»: se busca dentro de la navegación. */
function vista(nombre: RegExp): HTMLElement {
  return within(screen.getByRole('navigation', { name: 'Vista del panel' })).getByRole('button', { name: nombre });
}

function sinFrasesDeSimulacion(): void {
  const pagina = document.body.textContent ?? '';
  for (const frase of DE_SIMULACION) expect(pagina, frase).not.toContain(frase);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, '', '/');
});

describe('pantalla de una sesión con ejecución externa', () => {
  it('abre en Ejecución con el modo en la cabecera y las etapas diferenciadas', async () => {
    const { pedidos } = monitor({ 'sesion-sandbox': escenario('ejecucion-sandbox') });
    render(<App />);
    const operaciones = await screen.findByRole('region', { name: 'Operaciones en la plataforma' });

    const cabecera = screen.getByRole('banner');
    expect(within(cabecera).getByText('SANDBOX · CUENTA DE PRUEBA')).toBeTruthy();
    expect(cabecera.textContent).not.toContain('SIMULACIÓN');
    expect(within(cabecera).getByText('Sin posición gestionada')).toBeTruthy();

    // Cada etapa tiene su nombre propio: no se distinguen solo por el color.
    const cerrada = within(operaciones).getByRole('article', { name: /LONG BTCUSDT · Cierre confirmado/ });
    const etapas = within(cerrada).getAllByRole('listitem').map((li) => li.querySelector('.ej-etapa-nombre')?.textContent?.replace(/^\S+\s/, ''));
    expect(etapas).toEqual(['Propuesta', 'Envío', 'Aceptación', 'Fill total', 'Protección confirmada',
      'Cierre enviado', 'Cierre aceptado', 'Fill del cierre', 'Cierre confirmado']);
    expect(cerrada.textContent).toContain('aceptación no es ejecución');
    expect(cerrada.textContent).toContain('PnL neto −USD 1,04');
    expect(cerrada.textContent).toMatch(/Propuesta\s*prop-[0-9a-f]+/);
    expect(cerrada.textContent).toMatch(/Intención\s*int-[0-9a-f]+/);
    expect(cerrada.textContent).toContain('ord-0001');

    const vetada = within(operaciones).getByRole('article', { name: /SHORT BTCUSDT · Vetada antes de enviar/ });
    expect(within(vetada).getByText('Vetada antes de enviar')).toBeTruthy();
    expect(vetada.textContent).toContain('entradas bloqueadas: PAUSA_OPERADOR');
    expect(vetada.textContent).not.toContain('Envío');
    expect(vetada.textContent).not.toContain('Fill');

    const estado = screen.getByRole('region', { name: 'Estado de la ejecución' });
    expect(estado.textContent).toContain('Bloqueado');
    expect(estado.textContent).toContain('Entradas pausadas por el operador');
    expect(estado.textContent).toContain('····0001');
    expect(estado.textContent).toContain('Última sincronización');

    const resumen = screen.getByRole('region', { name: 'Resumen de la cuenta en la plataforma' });
    expect(resumen.textContent).toContain('Referencia Ascent');
    expect(resumen.textContent).toContain('USD 4.998,96');
    expect(resumen.textContent).toContain('Cuenta de prueba');
    expect(resumen.textContent).toContain('USD 99.998,96');
    expect(resumen.textContent).toContain('Margen al piso');
    expect(resumen.textContent).toContain('1 cierre confirmado por la plataforma');
    expect(document.body.textContent).toContain('demuestra integración técnica');

    sinFrasesDeSimulacion();
    expect(pedidos.every((p) => p.metodo === 'GET')).toBe(true);
  });

  it('es de solo lectura: explica dónde se opera y no ofrece ningún control que envíe', async () => {
    monitor({ 'sesion-sandbox': escenario('ejecucion-sandbox') });
    render(<App />);
    const nota = await screen.findByRole('note', { name: 'Controles del operador' });
    expect(nota.textContent).toBe('Para pausar entradas o cerrar y bloquear abrí EJECUCION.cmd en esta PC. Este panel no envía órdenes.');
    const operador = screen.getByRole('region', { name: 'Acciones del operador' });
    expect(operador.textContent).toContain('PAUSAR_ENTRADAS');
    expect(within(operador).queryAllByRole('button')).toEqual([]);
    const nombres = screen.getAllByRole('button').map((b) => b.textContent ?? '');
    expect(nombres.filter((n) => /pausar|bloquear|armar|enviar|cancelar|cerrar posici/i.test(n))).toEqual([]);
    expect(document.querySelector('form, input[type="password"]')).toBeNull();
  });

  it('en la vista Sesión tampoco afirma nada de la simulación', async () => {
    monitor({ 'sesion-sandbox': escenario('ejecucion-sandbox') });
    render(<App />);
    await screen.findByRole('region', { name: 'Operaciones en la plataforma' });
    fireEvent.click(vista(/^Sesión/));

    const decision = await screen.findByRole('region', { name: 'Última decisión de Codex' });
    expect(within(decision).getByText('SHORT propuesto en BTCUSDT')).toBeTruthy();
    expect(within(decision).getByText('Vetada antes de enviar')).toBeTruthy();
    expect(decision.textContent).toContain('No se envió ninguna orden');
    expect(decision.textContent).not.toContain('ENTRADA ni VETO');

    const posicion = screen.getByRole('region', { name: 'Posición en la plataforma' });
    expect(within(posicion).getByText('Sin posición gestionada')).toBeTruthy();
    const cierres = screen.getByRole('region', { name: 'Cierres confirmados por la plataforma' });
    expect(cierres.textContent).toContain('Pérdida −USD 1,04');
    expect(cierres.textContent).toContain('Cierre pedido por el modelo');
    expect(screen.getByRole('region', { name: 'Resumen de la cuenta en la plataforma' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Resumen de la cuenta simulada' })).toBeNull();
    expect(document.body.textContent).toContain('Entrada ejecutada en la plataforma');
    expect(document.body.textContent).toContain('los informa la plataforma');
    sinFrasesDeSimulacion();

    // La cronología nombra los eventos de ejecución y no los cuenta como desconocidos.
    const cronologia = screen.getByRole('region', { name: 'Cronología' });
    expect(cronologia.textContent).toContain('Cierre confirmado · BTCUSDT');
    expect(cronologia.textContent).toContain('Aceptación · sin ejecución');
    expect(cronologia.textContent).not.toContain('Evento desconocido');
    expect(within(cronologia).queryByRole('button', { name: /^Desconocidos/ })).toBeNull();
    expect(within(cronologia).getByRole('button', { name: /^Estado y conciliación/ }).getAttribute('aria-pressed')).toBe('false');
    expect(document.body.textContent).not.toContain('tipo desconocido');
  });

  it('muestra la alerta de cierre sin confirmar, la posición conciliada y su cobertura', async () => {
    monitor({ 'sesion-incidente': escenario('ejecucion-incidente') });
    render(<App />);
    const avisos = await screen.findByRole('list', { name: 'Avisos de la ejecución' });
    expect(within(avisos).getAllByText('Cierre sin confirmar').length).toBe(1);
    expect(avisos.textContent).toContain('Revisá la cuenta en la plataforma');
    expect(avisos.textContent).toContain('La sesión terminó con exposición u órdenes pendientes');

    const posicion = screen.getByRole('region', { name: 'Posición en la plataforma' });
    expect(within(posicion).getByText(/LONG BTCUSDT/)).toBeTruthy();
    expect(within(posicion).getByText('Conciliada con la plataforma')).toBeTruthy();
    expect(within(posicion).getByText('Cobertura completa')).toBeTruthy();
    expect(posicion.textContent).toContain('Stop (SL)');
    expect(posicion.textContent).toContain('99.500');
    expect(posicion.textContent).toContain('Objetivo (TP)');
    expect(posicion.textContent).toContain('101.000');
    expect(posicion.textContent).toContain('✓ Completa');
    expect(posicion.textContent).toContain('No garantiza el precio de salida');

    const operacion = screen.getByRole('article', { name: /LONG BTCUSDT · Cierre sin confirmar/ });
    for (const etapa of ['Protección faltante', 'Emergencia', 'Protección restablecida', 'Cierre enviado', 'Cierre sin confirmar']) {
      expect(operacion.textContent, etapa).toContain(etapa);
    }
    expect(operacion.textContent).not.toContain('Cierre confirmado');
    const estado = screen.getByRole('region', { name: 'Estado de la ejecución' });
    expect(estado.textContent).toContain('Incidentes abiertos');
    expect(estado.textContent).toContain('solo lo levanta el operador');
    expect(within(screen.getByRole('banner')).getByText('LONG BTCUSDT')).toBeTruthy();
    expect(vista(/^Sesión/).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(vista(/^Sesión/));
    expect(screen.getByRole('list', { name: 'Avisos de la ejecución' })).toBeTruthy();   // la alerta sigue visible
    sinFrasesDeSimulacion();
  });

  it('avisa al titular cuando se alcanza la meta del nivel 4', async () => {
    monitor({ 'sesion-live': escenario('ejecucion-meta-nivel-4') });
    render(<App />);
    const avisos = await screen.findByRole('list', { name: 'Avisos de la ejecución' });
    expect(within(avisos).getByText('Meta del nivel 4 alcanzada')).toBeTruthy();
    expect(avisos.textContent).toContain('Revisá en la plataforma la decisión de cobro');
    expect(avisos.textContent).toContain('AscentLab no la toma');
    expect(avisos.querySelector('.destacado')).not.toBeNull();
    const cabecera = screen.getByRole('banner');
    expect(within(cabecera).getByText('LIVE')).toBeTruthy();
    expect(cabecera.textContent).not.toContain('SIMULACIÓN');
    expect(screen.getByRole('region', { name: 'Estado de la ejecución' }).textContent).toContain('Meta del nivel alcanzada');
    expect(document.body.textContent).not.toContain('Cuenta de prueba');
    sinFrasesDeSimulacion();
  });
});

describe('un diario de v0.3 no cambia', () => {
  it('sigue rotulado SIMULACIÓN, sin pestaña ni avisos de ejecución', async () => {
    monitor({ '20261224T124632-055624Z': escenario('caso-real') });
    render(<App />);
    expect(await screen.findAllByText('SHORT propuesto en NAS100')).toHaveLength(2);
    const cabecera = screen.getByRole('banner');
    expect(within(cabecera).getByText('SIMULACIÓN')).toBeTruthy();
    expect(within(cabecera).getByText('Sin posición abierta')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Ejecución/ })).toBeNull();
    expect(screen.queryByRole('list', { name: 'Avisos de la ejecución' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Resumen de la cuenta simulada' })).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Posición simulada' })).toBeTruthy();
    expect(within(screen.getByRole('region', { name: 'Operaciones cerradas' })).getByText('Cero operaciones cerradas')).toBeTruthy();
    expect(document.body.textContent).toContain('Los resultados son de una simulación.');
    expect(document.body.textContent).not.toContain('EJECUCION.cmd');
  });
});

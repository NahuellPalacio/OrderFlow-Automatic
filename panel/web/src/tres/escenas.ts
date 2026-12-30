// Las dos escenas: el relieve de los mercados y las torres del ranking.

import * as THREE from 'three';
import { Line2 } from 'three/examples/jsm/lines/Line2.js';
import { LineGeometry } from 'three/examples/jsm/lines/LineGeometry.js';
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js';
import { horaDeSegundos, precio } from '../formato';
import { COLORES_PARTE, NOMBRES_PARTE, type DatosRelieve, type DatosTorres } from './datos';
import { escapar, etiqueta, type Contenido, type Leer } from './escena3d';

const REJILLA = 0x2a3550;
const ACENTO = 0x22d3ee;
const signo = (x: number): string => `${x > 0.5 ? '+' : x < -0.5 ? '−' : ''}${Math.abs(x).toFixed(0)}`;
const dos = (x: number): string => x.toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const punto = (x: number, y: number, z: number): THREE.Vector3 => new THREE.Vector3(x, y, z);

function lineas(puntos: number[], color: number, opacidad: number): THREE.LineSegments {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(puntos, 3));
  return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity: opacidad }));
}

/** Franja vertical entre dos alturas, con transparencia propia arriba y abajo. */
function franja(puntos: { x: number; arriba: number; abajo: number }[], z: number, color: string, alfa: [number, number]): THREE.BufferGeometry {
  const c = new THREE.Color(color);
  const posiciones: number[] = [];
  const colores: number[] = [];
  const indices: number[] = [];
  puntos.forEach((p, i) => {
    posiciones.push(p.x, p.arriba, z, p.x, p.abajo, z);
    colores.push(c.r, c.g, c.b, alfa[0], c.r, c.g, c.b, alfa[1]);
    if (i) {
      const k = i * 2;
      indices.push(k - 2, k - 1, k, k - 1, k + 1, k);
    }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(posiciones, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(colores, 4));
  g.setIndex(indices);
  return g;
}

export function relieve(d: DatosRelieve, ocultos: ReadonlySet<string>, angosto: boolean): Contenido {
  const series = d.series.filter((s) => !ocultos.has(s.mercado));
  const ancho = angosto ? 9 : 17;
  const hondo = Math.max(3.2, series.length * 1.15);
  const lapso = Math.max(1, d.tMax - d.tMin);
  const X = (t: number): number => ((t - d.tMin) / lapso - 0.5) * ancho;
  // La altura usa el rango que hubo de verdad. El cero (nivel de partida) siempre queda dibujado.
  const valores = series.flatMap((s) => s.puntos.map((p) => p.pb));
  const menor = Math.min(0, ...valores);
  const mayor = Math.max(0, ...valores, menor + 4);
  const escala = 4.6 / (mayor - menor);
  const Y = (pb: number): number => pb * escala;
  const alto = Y(mayor);
  const piso = Y(menor) - 0.35;
  const frente = hondo / 2;
  const grupo = new THREE.Group();
  const sensibles: THREE.Object3D[] = [];
  const trazos: LineMaterial[] = [];
  const carril = (i: number): number => -hondo / 2 + ((i + 0.5) * hondo) / series.length;
  const derecha = angosto ? 1.3 : 2.1;
  const aLaVista = [
    punto(-ancho / 2 - 1.1, piso, -frente), punto(-ancho / 2 - 1.1, alto, -frente), punto(-ancho / 2, piso, frente + 0.75),
    punto(ancho / 2, piso, frente + 0.75), punto(ancho / 2, piso, -frente), punto(0, alto + 0.85, -frente),
  ];

  // Piso: un marco, una línea por mercado y marcas de tiempo parejas.
  const rejilla: number[] = [];
  const paso = [300, 900, 1800, 3600, 7200, 14400, 21600].find((s) => lapso / s <= (angosto ? 3 : 7)) ?? 43200;
  for (let t = Math.ceil(d.tMin / paso) * paso; t <= d.tMax; t += paso) {
    rejilla.push(X(t), piso, -frente, X(t), piso, frente);
    grupo.add(etiqueta(horaDeSegundos(t, false), 'l3d-eje', X(t), piso, frente + 0.55));
  }
  series.forEach((_, i) => rejilla.push(-ancho / 2, piso, carril(i), ancho / 2, piso, carril(i)));
  rejilla.push(-ancho / 2, piso, -frente, ancho / 2, piso, -frente, -ancho / 2, piso, frente, ancho / 2, piso, frente);
  grupo.add(lineas(rejilla, REJILLA, 0.8));

  // Nivel de partida (cambio cero) y escala vertical.
  const cero = [
    -ancho / 2, 0, -frente, ancho / 2, 0, -frente, -ancho / 2, 0, frente, ancho / 2, 0, frente,
    -ancho / 2, 0, -frente, -ancho / 2, 0, frente, ancho / 2, 0, -frente, ancho / 2, 0, frente,
    -ancho / 2, piso, -frente, -ancho / 2, alto, -frente,
  ];
  grupo.add(lineas(cero, 0x46557a, 0.55));
  for (const v of [mayor, 0, menor]) {
    if (v !== 0 && Math.abs(Y(v)) < 0.45) continue;            // muy pegado al cero: se pisarían
    grupo.add(etiqueta(`${signo(v)} pb`, 'l3d-eje', -ancho / 2 - 0.55, Y(v), -frente));
  }
  if (d.tBase !== null && d.tBase > d.tMin && d.tBase < d.tMax) {
    grupo.add(lineas([X(d.tBase), piso, -frente, X(d.tBase), 0, -frente, X(d.tBase), 0, -frente, X(d.tBase), 0, frente], ACENTO, 0.7));
    grupo.add(etiqueta('inicio', 'l3d-inicio', X(d.tBase), piso, -frente - 0.2));
  }

  const finales = series.map((s, i) => ({ i, y: Y(s.puntos[s.puntos.length - 1].pb) })).sort((a, b) => b.y - a.y);
  const separacion = angosto ? 0.66 : 0.52;
  const alturas = new Map<number, number>();
  let previa = Infinity;
  for (const f of finales) {
    previa = Math.min(f.y, previa - separacion);
    alturas.set(f.i, previa);
  }
  // Si la columna bajó demasiado, se sube entera.
  const hundida = Math.max(0, piso + 0.2 - previa);

  series.forEach((s, i) => {
    const z = carril(i);
    const puntos = s.puntos.map((p) => ({ x: X(p.t), y: Y(p.pb) }));
    const relleno = new THREE.Mesh(
      franja(puntos.map((p) => ({ x: p.x, arriba: p.y, abajo: 0 })), z, s.color, [0.42, 0.03]),
      new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, side: THREE.DoubleSide, depthWrite: false }),
    );
    grupo.add(relleno);

    const geometria = new LineGeometry();
    geometria.setPositions(puntos.flatMap((p) => [p.x, p.y, z]));
    const material = new LineMaterial({ color: new THREE.Color(s.color).getHex(), linewidth: 2.6 });
    trazos.push(material);
    grupo.add(new Line2(geometria, material));

    const ultimo = puntos[puntos.length - 1];
    aLaVista.push(
      punto(ultimo.x, ultimo.y, z),
      punto(puntos[0].x, puntos[0].y, z),
      ...[Math.min, Math.max].map((extremo) => { const y = extremo(...puntos.map((p) => p.y)); return punto(puntos.find((p) => p.y === y)?.x ?? 0, y, z); }),
    );
    const bola = new THREE.Mesh(new THREE.SphereGeometry(0.09, 16, 12), new THREE.MeshBasicMaterial({ color: s.color }));
    bola.position.set(ultimo.x, ultimo.y, z);
    grupo.add(bola);
    const yEtiqueta = (alturas.get(i) ?? ultimo.y) + hundida;
    const xEtiqueta = ancho / 2 + (angosto ? 0.7 : 1.15);
    grupo.add(lineas([ultimo.x, ultimo.y, z, xEtiqueta, yEtiqueta, 0], new THREE.Color(s.color).getHex(), 0.55));
    grupo.add(etiqueta(
      `<i style="background:${s.color}"></i><b>${escapar(s.mercado)}</b> ${signo(s.cambioPb)} pb`,
      'l3d-serie', xEtiqueta, yEtiqueta, 0,
    ));
    aLaVista.push(punto(ancho / 2 + derecha, yEtiqueta, 0));

    // Cinta invisible alrededor del trazo, para que sea fácil señalarlo.
    const toque = new THREE.Mesh(
      franja(puntos.map((p) => ({ x: p.x, arriba: p.y + 0.3, abajo: p.y - 0.3 })), z, s.color, [0, 0]),
      new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, visible: false }),
    );
    const leer: Leer = (tocado) => {
      let mejor = 0;
      puntos.forEach((p, k) => { if (Math.abs(p.x - tocado.x) < Math.abs(puntos[mejor].x - tocado.x)) mejor = k; });
      const dato = s.puntos[mejor];
      return {
        texto: [s.mercado, `${horaDeSegundos(dato.t, false)} · marca ${precio(String(dato.precio))}`, `${signo(dato.pb)} pb desde el inicio`],
        punto: new THREE.Vector3(puntos[mejor].x, puntos[mejor].y, z),
      };
    };
    toque.userData.leer = leer;
    grupo.add(toque);
    sensibles.push(toque);
  });

  // Consultas: una línea en el piso y una pantalla tenue en cada momento en que Codex decidió.
  // En pantalla angosta la etiqueta lleva solo el número de consulta, así entran más.
  const salto = Math.max(1, Math.ceil(d.hitos.length / (angosto ? 7 : 8)));
  d.hitos.forEach((h, i) => {
    const x = X(h.t);
    const entra = h.mercado !== null;
    grupo.add(lineas([x, piso, -frente, x, piso, frente, x, piso, -frente, x, alto, -frente], entra ? ACENTO : 0x7b88a8, entra ? 0.95 : 0.55));
    if (i % salto === 0 || entra || i === d.hitos.length - 1) {
      // Es una propuesta: la entrada de verdad se marca aparte, sobre su línea.
      const texto = entra ? `propone ${h.accion} ${h.mercado}` : h.accion === 'ESPERAR' ? 'Espera' : h.accion;
      grupo.add(etiqueta(
        angosto && !entra && h.consulta !== null ? `<b>${h.consulta}</b>`
          : `${h.consulta !== null ? `<b>${h.consulta}</b> ` : ''}${escapar(texto)}`,
        entra ? 'l3d-hito entra' : 'l3d-hito', x, alto + 0.28 + (i % 2) * 0.36, -frente,
      ));
    }
  });
  for (const o of d.operados) {
    const i = series.findIndex((s) => s.mercado === o.mercado);
    if (i < 0) continue;
    let p = series[i].puntos[0];
    for (const q of series[i].puntos) if (q.t <= o.t) p = q;
    const figura = new THREE.Mesh(
      o.tipo === 'entrada' ? new THREE.ConeGeometry(0.17, 0.42, 4) : new THREE.BoxGeometry(0.25, 0.25, 0.25),
      new THREE.MeshLambertMaterial({ color: 0xf4f7ff }),
    );
    figura.position.set(X(o.t), Y(p.pb) + 0.42, carril(i));
    if (o.tipo === 'entrada') figura.rotation.x = Math.PI;
    grupo.add(figura);
    const titulo = `${o.tipo === 'entrada' ? 'Entrada' : 'Salida'} ${escapar(o.lado ?? '')} ${escapar(o.mercado)}`;
    grupo.add(etiqueta(titulo, 'l3d-operado', X(o.t), Y(p.pb) + 0.9, carril(i)));
  }

  return {
    grupo, sensibles, puntos: aLaVista,
    giro: -0.3, altura: 0.34,
    alRedimensionar: (w, h) => trazos.forEach((m) => m.resolution.set(w, h)),
  };
}

export function torres(d: DatosTorres, angosto: boolean): Contenido {
  const grupo = new THREE.Group();
  const sensibles: THREE.Object3D[] = [];
  const separacion = 2.15;
  const lado = 1.15;
  const escala = 4.6 / 100;
  const vistas = angosto ? d.torres.slice(0, 5) : d.torres;
  // Los que no califican van a un costado, separados. En pantalla angosta quedan solo en la tabla.
  const fuera = angosto ? [] : d.apartados;
  const hueco = fuera.length ? 1.1 : 0;
  const ancho = Math.max(vistas.length + fuera.length, 3) * separacion + hueco;
  const izquierda = -ancho / 2;
  const X = (i: number): number => izquierda + (i + 0.5) * separacion;
  const XFuera = (i: number): number => izquierda + (vistas.length + i + 0.5) * separacion + hueco;
  const borde = -1.2;
  const aLaVista = [
    punto(izquierda - 0.7, 100 * escala + 0.2, borde), punto(izquierda - 0.3, 0, 1.9), punto(ancho / 2, 0, 1.9),
    punto(ancho / 2, 0, borde), punto(ancho / 2, 100 * escala, borde),
  ];

  const rejilla: number[] = [];
  for (const z of [borde, 1.3]) rejilla.push(izquierda, 0, z, ancho / 2, 0, z);
  for (let k = 0; k <= vistas.length; k++) rejilla.push(izquierda + k * separacion, 0, borde, izquierda + k * separacion, 0, 1.3);
  if (fuera.length) {
    const corte = izquierda + vistas.length * separacion + hueco / 2;
    rejilla.push(corte, 0, borde, corte, 0, 1.3, corte, 0, borde, corte, 50 * escala, borde);
    grupo.add(etiqueta('Fuera del ranking hoy', 'l3d-eje', XFuera((fuera.length - 1) / 2), 1.7, 0));
    aLaVista.push(punto(XFuera((fuera.length - 1) / 2), 2, 0));
  }
  grupo.add(lineas(rejilla, REJILLA, 0.7));
  for (const v of [50, 100]) {
    grupo.add(lineas([izquierda, v * escala, borde, ancho / 2, v * escala, borde], 0x46557a, 0.45));
    grupo.add(etiqueta(String(v), 'l3d-eje', izquierda - 0.45, v * escala, borde));
  }

  vistas.forEach((t, i) => {
    const x = X(i);
    const leer: Leer = () => ({
      id: t.simbolo,
      texto: [
        `${t.simbolo} · puesto ${t.puesto}`,
        `Puntaje ${dos(t.puntaje)} de 100`,
        ...t.partes.map((p, k) => `${NOMBRES_PARTE[k]} ${dos(p)} de ${d.pesos[k]}`),
      ],
    });
    let base = 0;
    t.partes.forEach((parte, k) => {
      if (parte <= 0.01) return;
      const h = parte * escala;
      const caja = new THREE.BoxGeometry(lado, Math.max(0.03, h - 0.045), lado);
      const bloque = new THREE.Mesh(caja, new THREE.MeshLambertMaterial({
        color: COLORES_PARTE[k], emissive: new THREE.Color(COLORES_PARTE[k]).multiplyScalar(t.top5 ? 0.22 : 0.05),
      }));
      bloque.position.set(x, base + h / 2, 0);
      bloque.userData.leer = leer;
      const filo = new THREE.LineSegments(new THREE.EdgesGeometry(caja), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.22 }));
      filo.position.copy(bloque.position);
      grupo.add(bloque, filo);
      sensibles.push(bloque);
      base += h;
    });
    if (t.top5) {
      const placa = new THREE.Mesh(
        new THREE.PlaneGeometry(lado * 1.55, lado * 1.55),
        new THREE.MeshBasicMaterial({ color: ACENTO, transparent: true, opacity: 0.16, depthWrite: false }),
      );
      placa.rotation.x = -Math.PI / 2;
      placa.position.set(x, 0.01, 0);
      grupo.add(placa);
    }
    if (t.posicion) {
      const aro = new THREE.Mesh(new THREE.TorusGeometry(lado * 0.92, 0.05, 10, 48), new THREE.MeshBasicMaterial({ color: 0xfbb315 }));
      aro.rotation.x = Math.PI / 2;
      aro.position.set(x, 0.06, 0);
      grupo.add(aro);
    }
    grupo.add(etiqueta(`<b>${escapar(t.simbolo)}</b><span>${dos(t.puntaje)}</span>`, 'l3d-torre', x, base + 0.42, 0));
    aLaVista.push(punto(x, base + (t.elegido ? 1.5 : 0.85), 0), punto(x, 0, 1.9));
    const notas = [`#${t.puesto}`, t.posicion ? 'posición' : t.elegido ? 'elegido' : t.enviado ? 'enviado' : ''].filter(Boolean);
    grupo.add(etiqueta(notas.join(' · '), t.elegido || t.posicion ? 'l3d-pie destacado' : 'l3d-pie', x, 0, 1.55));
    if (t.elegido) {
      const rombo = new THREE.Mesh(new THREE.OctahedronGeometry(0.24), new THREE.MeshBasicMaterial({ color: ACENTO }));
      rombo.position.set(x, base + 1.15, 0);
      grupo.add(rombo);
    }
  });

  fuera.forEach((a, i) => {
    const x = XFuera(i);
    const losa = new THREE.Mesh(new THREE.BoxGeometry(lado, 0.16, lado), new THREE.MeshLambertMaterial({ color: 0x3b4563 }));
    losa.position.set(x, 0.08, 0);
    losa.userData.leer = (() => ({ id: a.simbolo, texto: [a.simbolo, 'Hoy no entra al ranking', a.motivo] })) satisfies Leer;
    grupo.add(losa, etiqueta(`<b>${escapar(a.simbolo)}</b><span>${escapar(a.motivo)}</span>`, 'l3d-apartado', x, 0.75, 0));
    sensibles.push(losa);
  });

  return { grupo, sensibles, puntos: aLaVista, giro: -0.24, altura: 0.34 };
}

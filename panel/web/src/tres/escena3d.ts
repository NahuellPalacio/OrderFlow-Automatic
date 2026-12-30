// Base de las escenas 3D: cámara orbital, dibujo solo cuando algo cambia y etiquetas en HTML.
// Se carga aparte del resto del panel: quien no abre el 3D no descarga three.js.

import * as THREE from 'three';
import { CSS2DObject, CSS2DRenderer } from 'three/examples/jsm/renderers/CSS2DRenderer.js';

export interface Lectura {
  /** Líneas del globo de ayuda. La primera es el título. */
  texto: string[];
  /** Punto a resaltar dentro de la escena. */
  punto?: THREE.Vector3;
  id?: string;
}

/** Cada objeto sensible lleva en `userData.leer` cómo describir el punto tocado. */
export type Leer = (punto: THREE.Vector3) => Lectura;

export interface Contenido {
  grupo: THREE.Group;
  sensibles: THREE.Object3D[];
  /** Puntos que tienen que quedar a la vista. La cámara se ajusta a ellos, no a una caja vacía. */
  puntos: THREE.Vector3[];
  /** Vista de partida: giro y altura en radianes. */
  giro: number;
  altura: number;
  alRedimensionar?: (ancho: number, alto: number) => void;
}

export interface Avisos {
  alPuntero: (lectura: Lectura | null, x: number, y: number) => void;
  alElegir: (id: string) => void;
  alPerder: () => void;
}

interface Vista { giro: number; altura: number; zoom: number }

const FOV = 32;
/** Giro máximo a cada lado: más allá las series quedan de canto y no se pueden leer. */
const GIRO_MAX = 1.1;
const limitar = (x: number, a: number, b: number): number => Math.max(a, Math.min(b, x));

export function etiqueta(html: string, clase: string, x: number, y: number, z: number): CSS2DObject {
  const div = document.createElement('div');
  div.className = `l3d ${clase}`;
  div.innerHTML = html;
  const objeto = new CSS2DObject(div);
  objeto.position.set(x, y, z);
  return objeto;
}

/** Texto que llega de un diario: nunca se interpreta como HTML. */
export function escapar(texto: string): string {
  return texto.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] ?? c);
}

function liberar(raiz: THREE.Object3D): void {
  raiz.traverse((o) => {
    if (o instanceof CSS2DObject) o.element.remove();
    const conMalla = o as Partial<THREE.Mesh>;
    conMalla.geometry?.dispose();
    const material = conMalla.material;
    if (Array.isArray(material)) material.forEach((m) => m.dispose());
    else material?.dispose();
  });
}

export class Escena3D {
  private readonly render: THREE.WebGLRenderer;
  private readonly textos = new CSS2DRenderer();
  private readonly escena = new THREE.Scene();
  private readonly camara = new THREE.PerspectiveCamera(FOV, 1, 0.1, 400);
  private readonly rayo = new THREE.Raycaster();
  private readonly cursor: THREE.Mesh;
  private contenido: Contenido | null = null;
  private vista: Vista = { giro: -0.4, altura: 0.45, zoom: 1 };
  private inicial: Vista = { giro: -0.4, altura: 0.45, zoom: 1 };
  private transicion: { desde: Vista; hasta: Vista; inicio: number; ms: number } | null = null;
  private autogiro = false;
  private cuadro = 0;
  private previo = 0;
  private ancho = 1;
  private alto = 1;
  private enPantalla = true;
  private arrastre: { x: number; y: number; movido: number; tactil: boolean } | null = null;
  private readonly limpiar: (() => void)[] = [];
  private readonly quieto: boolean;

  constructor(private readonly caja: HTMLElement, private readonly avisos: Avisos) {
    this.quieto = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    this.render = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'low-power' });
    this.render.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    const lienzo = this.render.domElement;
    lienzo.className = 'lienzo-3d';
    lienzo.setAttribute('aria-hidden', 'true');
    this.textos.domElement.className = 'capa-3d';
    this.textos.domElement.setAttribute('aria-hidden', 'true');
    caja.append(lienzo, this.textos.domElement);

    this.escena.add(new THREE.AmbientLight(0xffffff, 1.5));
    const sol = new THREE.DirectionalLight(0xffffff, 1.7);
    sol.position.set(6, 12, 8);
    this.escena.add(sol);
    this.cursor = new THREE.Mesh(
      new THREE.SphereGeometry(0.11, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false }),
    );
    this.cursor.visible = false;
    this.cursor.renderOrder = 10;
    this.escena.add(this.cursor);

    this.escuchar(lienzo, 'pointerdown', (e) => this.bajar(e as PointerEvent));
    this.escuchar(lienzo, 'pointermove', (e) => this.mover(e as PointerEvent));
    this.escuchar(lienzo, 'pointerup', (e) => this.soltar(e as PointerEvent));
    this.escuchar(lienzo, 'pointercancel', () => { this.arrastre = null; });
    this.escuchar(lienzo, 'pointerleave', () => this.senalar(null, 0, 0));
    this.escuchar(lienzo, 'wheel', (e) => {
      // La rueda sola sigue desplazando la página. Con Ctrl (o pellizco) acerca.
      const w = e as WheelEvent;
      if (!w.ctrlKey && !w.metaKey) return;
      w.preventDefault();
      this.acercar(Math.exp(w.deltaY * 0.0022));
    }, { passive: false });
    this.escuchar(lienzo, 'webglcontextlost', (e) => { e.preventDefault(); this.avisos.alPerder(); });
    this.escuchar(document, 'visibilitychange', () => this.pedir());

    const tamano = new ResizeObserver(() => this.medir());
    tamano.observe(caja);
    const presencia = new IntersectionObserver((entradas) => {
      this.enPantalla = entradas.some((x) => x.isIntersecting);
      if (this.enPantalla) this.pedir();
    });
    presencia.observe(caja);
    this.limpiar.push(() => tamano.disconnect(), () => presencia.disconnect());
    this.medir();
  }

  private escuchar(donde: EventTarget, tipo: string, fn: (e: Event) => void, opciones?: AddEventListenerOptions): void {
    donde.addEventListener(tipo, fn, opciones);
    this.limpiar.push(() => donde.removeEventListener(tipo, fn, opciones));
  }

  /** Reemplaza lo dibujado. Con `conservar`, la cámara queda donde la dejó la persona. */
  cargar(contenido: Contenido, conservar: boolean): void {
    if (this.contenido) {
      this.escena.remove(this.contenido.grupo);
      liberar(this.contenido.grupo);
    }
    this.contenido = contenido;
    this.escena.add(contenido.grupo);
    contenido.alRedimensionar?.(this.ancho, this.alto);
    this.inicial = { giro: contenido.giro, altura: contenido.altura, zoom: 1 };
    this.cursor.visible = false;
    if (!conservar) {
      this.vista = { ...this.inicial };
      if (!this.quieto) {
        // Un solo barrido de entrada. Después la escena queda quieta.
        this.vista = { giro: contenido.giro - 0.55, altura: contenido.altura + 0.28, zoom: 1.28 };
        this.transicion = { desde: { ...this.vista }, hasta: { ...this.inicial }, inicio: performance.now(), ms: 1100 };
      }
    }
    this.pedir();
  }

  private ir(hasta: Vista): void {
    if (this.quieto) {
      this.vista = hasta;
      this.transicion = null;
    } else this.transicion = { desde: { ...this.vista }, hasta, inicio: performance.now(), ms: 320 };
    this.pedir();
  }

  girar(delta: number): void {
    const base = this.transicion?.hasta ?? this.vista;
    this.ir({ ...base, giro: limitar(base.giro + delta, -GIRO_MAX, GIRO_MAX) });
  }

  acercar(factor: number): void {
    this.transicion = null;
    this.vista.zoom = limitar(this.vista.zoom * factor, 0.45, 2.2);
    this.pedir();
  }

  restablecer(): void {
    this.ir({ ...this.inicial });
  }

  desdeArriba(activa: boolean): void {
    this.ir(activa ? { giro: 0, altura: 1.5, zoom: 1 } : { ...this.inicial });
  }

  autogirar(activa: boolean): void {
    this.autogiro = activa && !this.quieto;
    this.previo = 0;
    this.pedir();
  }

  private medir(): void {
    this.ancho = Math.max(1, this.caja.clientWidth);
    this.alto = Math.max(1, this.caja.clientHeight);
    this.render.setSize(this.ancho, this.alto, false);
    this.textos.setSize(this.ancho, this.alto);
    this.camara.aspect = this.ancho / this.alto;
    this.camara.updateProjectionMatrix();
    this.contenido?.alRedimensionar?.(this.ancho, this.alto);
    this.pedir();
  }

  /**
   * Distancia y centro con los que todos los puntos entran justos, mirados desde el ángulo actual.
   * En cada eje, un punto entra si |desvío - centro| <= tan(campo/2) * (distancia - profundidad).
   */
  private colocar(): void {
    const c = this.contenido;
    if (!c || !c.puntos.length) return;
    const { giro, altura, zoom } = this.vista;
    const haciaCamara = new THREE.Vector3(Math.cos(altura) * Math.sin(giro), Math.sin(altura), Math.cos(altura) * Math.cos(giro));
    const derecha = new THREE.Vector3(Math.cos(giro), 0, -Math.sin(giro));
    const arriba = new THREE.Vector3().crossVectors(haciaCamara, derecha);
    const tanV = Math.tan(THREE.MathUtils.degToRad(FOV / 2));
    const ejes = [{ dir: derecha, tan: tanV * this.camara.aspect }, { dir: arriba, tan: tanV }];
    const medidas = ejes.map(({ dir, tan }) => c.puntos.map((p) => ({ lado: p.dot(dir), hondo: p.dot(haciaCamara) * tan })));
    const distancia = Math.max(1, ...medidas.map((m, i) =>
      (Math.max(...m.map((x) => x.lado + x.hondo)) - Math.min(...m.map((x) => x.lado - x.hondo))) / (2 * ejes[i].tan))) * 1.05;
    const [cx, cy] = medidas.map((m, i) => {
      const alcance = ejes[i].tan * distancia;
      return (Math.max(...m.map((x) => x.lado + x.hondo - alcance)) + Math.min(...m.map((x) => x.lado - x.hondo + alcance))) / 2;
    });
    const hondoMedio = c.puntos.reduce((n, p) => n + p.dot(haciaCamara), 0) / c.puntos.length;
    const objetivo = derecha.clone().multiplyScalar(cx).addScaledVector(arriba, cy).addScaledVector(haciaCamara, hondoMedio);
    this.camara.position.copy(objetivo).addScaledVector(haciaCamara, (distancia - hondoMedio) * zoom);
    this.camara.lookAt(objetivo);
  }

  private pedir(): void {
    if (this.cuadro || !this.enPantalla || document.hidden) return;
    this.cuadro = requestAnimationFrame(this.paso);
  }

  private readonly paso = (ahora: number): void => {
    this.cuadro = 0;
    let seguir = false;
    if (this.transicion) {
      const { desde, hasta, inicio, ms } = this.transicion;
      const k = limitar((ahora - inicio) / ms, 0, 1);
      const s = 1 - (1 - k) ** 3;
      this.vista = {
        giro: desde.giro + (hasta.giro - desde.giro) * s,
        altura: desde.altura + (hasta.altura - desde.altura) * s,
        zoom: desde.zoom + (hasta.zoom - desde.zoom) * s,
      };
      if (k >= 1) this.transicion = null;
      else seguir = true;
    } else if (this.autogiro && !this.arrastre) {
      // Vaivén corto alrededor de la vista de partida: se ve el volumen sin perder la lectura.
      this.previo += ahora ? 16 : 0;
      this.vista.giro = this.inicial.giro + Math.sin(this.previo / 2600) * 0.45;
      seguir = true;
    }
    this.colocar();
    this.render.render(this.escena, this.camara);
    this.textos.render(this.escena, this.camara);
    if (seguir) this.pedir();
  };

  private bajar(e: PointerEvent): void {
    this.transicion = null;
    this.arrastre = { x: e.clientX, y: e.clientY, movido: 0, tactil: e.pointerType === 'touch' };
    this.render.domElement.setPointerCapture?.(e.pointerId);
  }

  private mover(e: PointerEvent): void {
    const a = this.arrastre;
    if (!a) {
      this.senalar(this.tocar(e), e.offsetX, e.offsetY);
      return;
    }
    const dx = e.clientX - a.x;
    const dy = e.clientY - a.y;
    a.x = e.clientX;
    a.y = e.clientY;
    a.movido += Math.abs(dx) + Math.abs(dy);
    this.vista.giro = limitar(this.vista.giro - dx * 0.0045, -GIRO_MAX, GIRO_MAX);
    if (!a.tactil) this.vista.altura = limitar(this.vista.altura + dy * 0.004, 0.08, 1.5);
    this.senalar(null, 0, 0);
    this.pedir();
  }

  private soltar(e: PointerEvent): void {
    const a = this.arrastre;
    this.arrastre = null;
    if (!a || a.movido > 6) return;
    const lectura = this.tocar(e);
    this.senalar(lectura, e.offsetX, e.offsetY);
    if (lectura?.id) this.avisos.alElegir(lectura.id);
  }

  private tocar(e: PointerEvent): Lectura | null {
    if (!this.contenido) return null;
    const punto = new THREE.Vector2((e.offsetX / this.ancho) * 2 - 1, -(e.offsetY / this.alto) * 2 + 1);
    this.rayo.setFromCamera(punto, this.camara);
    const [primero] = this.rayo.intersectObjects(this.contenido.sensibles, false);
    const leer = primero?.object.userData.leer as Leer | undefined;
    return primero && leer ? leer(primero.point) : null;
  }

  private senalar(lectura: Lectura | null, x: number, y: number): void {
    const antes = this.cursor.visible;
    if (lectura?.punto) this.cursor.position.copy(lectura.punto);
    this.cursor.visible = !!lectura?.punto;
    this.render.domElement.style.cursor = lectura?.id ? 'pointer' : 'grab';
    this.avisos.alPuntero(lectura, x, y);
    if (antes || this.cursor.visible) this.pedir();
  }

  destruir(): void {
    cancelAnimationFrame(this.cuadro);
    this.limpiar.forEach((f) => f());
    if (this.contenido) liberar(this.contenido.grupo);
    liberar(this.cursor);
    this.render.dispose();
    this.render.forceContextLoss();
    this.render.domElement.remove();
    this.textos.domElement.remove();
  }
}

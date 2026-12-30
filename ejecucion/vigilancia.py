"""Vigilancia independiente de la inferencia, del escáner y del panel.

Un hilo propio atiende el canal privado de cuenta y ejecuta los controles de
riesgo cada segundo. Si Codex tarda, se queda sin cupo o el panel está
cerrado, este hilo sigue: procesa fills, comprueba protecciones y ejecuta la
política de emergencia. Un error en un paso no detiene la vigilancia.
"""
import threading
import time


class Vigilancia:
    def __init__(self, ejecutor, flujo=None, periodo=1.0, dormir=time.sleep):
        self.ejecutor, self.flujo, self.periodo, self._dormir = ejecutor, flujo, periodo, dormir
        self._hilo = None
        self._detener = threading.Event()
        self.errores = []
        self.pasos = 0

    def paso(self):
        """Un ciclo de control. Nunca propaga errores hacia el hilo."""
        try:
            self.ejecutor.tick()
        except Exception as error:      # se anota y se sigue vigilando
            if len(self.errores) < 50:
                self.errores.append(type(error).__name__)
        self.pasos += 1

    def _correr(self):
        if self.flujo is not None:
            try:
                self.flujo.correr(entre_frames=self.paso)
            except Exception as error:
                self.errores.append(type(error).__name__)
            if self.flujo.fatal:
                self.ejecutor.al_flujo(False, self.flujo.fatal)
        # Sin flujo, o con el flujo caído de forma definitiva, los controles siguen por REST.
        while not self._detener.is_set():
            self.paso()
            self._dormir(self.periodo)

    def iniciar(self):
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._correr, name="ascentlab-vigilancia", daemon=True)
            self._hilo.start()
        return self

    def detener(self, espera=5):
        self._detener.set()
        if self.flujo is not None:
            self.flujo.detener()
        if self._hilo is not None:
            self._hilo.join(espera)

    @property
    def viva(self):
        return self._hilo is not None and self._hilo.is_alive()

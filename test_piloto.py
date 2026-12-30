"""Controles del modo prospectivo sin red, claves ni llamadas pagas."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import agente
import datos
import iniciar
import piloto
from motor import Motor, leer_fecha
from instrumentos import ficha


class Tiempo:
    def __init__(self):
        self.seg = 1800000012
    def ahora(self):
        return self.seg
    def avanzar(self,s):
        self.seg += s


class Canal:
    def __init__(self, reloj):
        self.reloj = reloj
        self.pedidos = []

    def send(self,texto):
        self.pedidos.append(json.loads(texto))

    def recv(self,timeout):
        q = self.pedidos[-1]
        assert q["op"]=="req"
        if q["method"]=="ping":
            result = self.reloj.ahora()*1000
        else:
            assert q["method"]=="candles.history"
            x = q["payload"]
            assert x["priceKind"]=="mark"
            assert x["endTime"] < self.reloj.ahora()*1000
            result = [dict(provider=x["provider"],symbol=x["symbol"],openTime=t,interval="1m",
                      open="100",high="100.01",low="99.99",close="100",isFinal=True)
                      for t in range(x["startTime"],x["endTime"],60000)]
        return json.dumps(dict(op="res",id=q["id"],result=result))


class Modelo:
    def __init__(self,n,reloj,demora=1):
        self.maximo = n
        self.modelo = "prueba"
        self.usadas = self.tokens_entrada = self.tokens_salida = 0
        self.reloj,self.demora = reloj,demora
    def __call__(self,c):
        self.usadas+=1
        self.reloj.avanzar(self.demora)
        if self.usadas==1:
            return agente.propuesta("LONG","BTCUSDT",50,100)
        if c["cuenta"]["posicion"]:
            return agente.propuesta("CERRAR")
        return agente.propuesta()


class Piloto(unittest.TestCase):
    def ejecutar(self,n,demora=1):
        reloj = Tiempo()
        ws = Canal(reloj)
        eventos = []
        modelo = Modelo(n,reloj,demora)
        with patch("datos.time.sleep",side_effect=reloj.avanzar),redirect_stdout(StringIO()):
            r = piloto.observar(ws,modelo,eventos.append,n,reloj.ahora,reloj.avanzar)
        self.assertEqual(r["consultas"],n)
        self.assertEqual(eventos[0]["objetivo_nivel"],4)
        self.assertTrue(eventos[0]["solo_simulacion"])
        self.assertTrue(all(p["method"] in ("ping","candles.history") for p in ws.pedidos))
        return eventos

    def test_cobro_predeterminado_cuarto(self):
        self.assertEqual(Motor(0).hasta,4)

    def test_prueba_IA_sin_operar(self):
        eventos = self.ejecutar(1)
        self.assertEqual(eventos[-1]["estado"],"IA_VERIFICADA")
        self.assertNotIn("ENTRADA",[e["tipo"] for e in eventos])

    def test_decisiones_antes_de_ejecucion(self):
        eventos = self.ejecutar(6)
        d = [e for e in eventos if e["tipo"]=="DECISION"]
        ordenes = [e for e in eventos if e["tipo"] in ("ENTRADA","SALIDA")]
        self.assertEqual(len(ordenes),2)
        for orden,decision in zip(ordenes,d):
            self.assertLess(leer_fecha(decision["recibida"]),leer_fecha(orden["utc"]))
        self.assertEqual(sum(e["tipo"]=="MARCAS" for e in eventos),91)
        self.assertEqual(eventos[-1]["estado"],"FIN_DE_PRUEBA")

    def test_decision_tardia_descartada(self):
        eventos = self.ejecutar(6,47)
        self.assertEqual(sum(e["tipo"]=="DESCARTADA" for e in eventos),6)
        self.assertNotIn("ENTRADA",[e["tipo"] for e in eventos])

    def test_tope_24_horas(self):
        eventos = self.ejecutar(96)
        self.assertEqual(sum(e["tipo"]=="MARCAS" for e in eventos),1441)
        self.assertEqual(eventos[-1]["consultas"],96)

    def test_reloj_incorrecto(self):
        reloj = Tiempo()
        self.assertRaises(ValueError,piloto.comprobar_reloj,Canal(reloj),lambda:reloj.seg-30)

    def test_cota_no_coincide(self):
        reloj = Tiempo()
        self.assertRaises(ValueError,piloto.observar,None,Modelo(96,reloj),None,6)

    def test_rechaza_live_antes_de_conectar(self):
        with patch.dict(os.environ,{"MFP_TEST_KEY":"fp_live_solo_prueba"}),redirect_stdout(StringIO()):
            self.assertRaises(ValueError,datos.clave_prueba,iniciar.terminal_privada("MFP_TEST_KEY","clave"))

    def test_diario_persiste_al_escribir(self):
        with tempfile.TemporaryDirectory() as d:
            reg = piloto.Registro(d)
            reg({"tipo":"PRUEBA","n":1})
            self.assertEqual(json.loads((reg.ruta/"diario.jsonl").read_text())["n"],1)

    def test_faltan_claves_y_terminal(self):
        with patch.dict(os.environ,{},clear=True),patch("sys.stdin.isatty",return_value=False):
            self.assertRaises(ValueError,iniciar.terminal_privada,"MFP_TEST_KEY","clave")

    def test_tramo_inicial_cerca_de_cambio_de_minuto(self):
        r = Tiempo()
        r.seg -= 10
        with patch("datos.time.sleep",side_effect=r.avanzar):
            t,h = piloto.preparar(Canal(r),r.ahora,r.avanzar)
        self.assertTrue(0<r.ahora()-t<60)
        self.assertEqual(len(h["BTCUSDT"]),30)

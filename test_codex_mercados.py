"""Contratos de 0.3. Las pruebas no consumen el plan ni consultan proveedores."""
from contextlib import redirect_stdout
from decimal import Decimal as D
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agente
from ascent import escribir_csv, simular
import datos
from instrumentos import seleccionar, ficha
from motor import Motor, Vela, cargar
import piloto
from test_piloto import Tiempo, Canal


CTX = dict(mercados={"NAS100":[]},cuenta={"posicion":None})
NAS = agente.propuesta("LONG","NAS100",50,100,"Prueba de precio de marca")


def resultado(mensaje="",codigo=0):
    return subprocess.CompletedProcess(["cli"],codigo,"",mensaje)


def valida(args,**kw):
    if args[1]=="login":
        return resultado("Logged in using ChatGPT\n")
    assert args[1]=="exec"
    ruta = Path(args[args.index("--output-last-message")+1])
    ruta.write_text(json.dumps(NAS),encoding="utf-8")
    return resultado()


@patch("agente.ejecutable",return_value=["codex"])
class PruebaCodex(unittest.TestCase):
    @patch("agente.subprocess.run",side_effect=valida)
    def test_predeterminado_sin_claves(self,run,binario):
        modelo = agente.Codex("auto",1)
        with patch.dict(os.environ,{"MFP_TEST_KEY":"fp_test_nunca","OPENAI_API_KEY":"secreto",
                        "CODEX_API_KEY":"secreto","OPENAI_BASE_URL":"externa","CODEX_ACCESS_TOKEN":"secreto"}):
            self.assertEqual(modelo(CTX),NAS)
        self.assertEqual(run.call_count,2)
        for c in run.call_args_list:
            self.assertFalse(c.kwargs["shell"])
            for prohibida in ["MFP_TEST_KEY","CODEX_API_KEY","OPENAI_API_KEY","OPENAI_BASE_URL","CODEX_ACCESS_TOKEN"]:
                self.assertNotIn(prohibida,c.kwargs["env"])
        args = run.call_args.args[0]
        self.assertIn('forced_login_method="chatgpt"',args)
        self.assertNotIn("--model",args)
        self.assertIn("read-only",args)
        self.assertIn("--ignore-user-config",args)
        self.assertNotIn("fp_test_nunca",run.call_args.kwargs["input"])
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
        self.assertRaises(StopIteration,modelo,CTX)
        self.assertEqual(run.call_count,2)

    @patch("agente.subprocess.run",side_effect=valida)
    def test_modelo_elegido_explicito(self,run,binario):
        agente.Codex("modelo-de-prueba",1)(CTX)
        args=run.call_args.args[0]
        self.assertEqual(args[args.index("--model")+1],"modelo-de-prueba")

    @patch("agente.subprocess.run",return_value=resultado("Logged in using an API key"))
    def test_sesion_api_bloqueada(self,run,binario):
        modelo=agente.Codex("auto",2)
        self.assertRaises(agente.ErrorCodex,modelo,CTX)
        self.assertEqual((run.call_count,modelo.usadas),(1,0))

    @patch("agente.subprocess.run",return_value=resultado("Not logged in using ChatGPT",1))
    def test_no_autenticado(self,run,binario):
        self.assertRaises(agente.ErrorCodex,agente.verificar_sesion)

    @patch("agente.subprocess.run",side_effect=[resultado("Logged in using ChatGPT"),resultado("Usage limit reached",1)])
    def test_sin_reintento_ni_otro_proveedor(self,run,binario):
        with self.assertRaisesRegex(agente.ErrorCodex,"Límite"):
            agente.Codex("auto",6)(CTX)
        self.assertEqual(run.call_count,2)

    @patch("agente.subprocess.run",side_effect=[resultado("Logged in using ChatGPT"),subprocess.TimeoutExpired("cli",42)])
    def test_timeout(self,run,binario):
        self.assertRaises(agente.ErrorCodex,agente.Codex("auto",1),CTX)
        self.assertEqual(run.call_count,2)

    @patch("agente.subprocess.run",side_effect=[resultado("Logged in using ChatGPT"),resultado()])
    def test_sin_decision(self,run,binario):
        self.assertRaises(agente.ErrorCodex,agente.Codex("auto",1),CTX)

    @patch("agente.subprocess.run",side_effect=valida)
    def test_fuera_de_universo(self,run,binario):
        self.assertRaises(agente.ErrorCodex,agente.Codex("auto",1),dict(CTX,mercados={"BTCUSDT":[]}))

    def test_sin_opciones_en_modelo(self,binario):
        self.assertRaises(ValueError,agente.Codex,"--profile otra",2)

    @patch("agente.subprocess.run",side_effect=valida)
    def test_un_solo_mercado_prospectivo(self,run,binario):
        tiempo=Tiempo()
        eventos=[]
        modelo=agente.Codex("auto",1)
        r=piloto.observar(Canal(tiempo),modelo,eventos.append,1,tiempo.ahora,tiempo.avanzar,("NAS100",))
        self.assertEqual(r["estado"],"IA_VERIFICADA")
        self.assertEqual(eventos[0]["mercados"],("NAS100",))
        self.assertEqual(eventos[2]["decision"]["mercado"],"NAS100")
        self.assertEqual(r["operaciones_cerradas"],0)


class Mercados(unittest.TestCase):
    def test_seleccion(self):
        self.assertEqual(seleccionar(""),("NAS100","BTCUSDT","ETHUSDT"))
        self.assertEqual(seleccionar("nas100"),("NAS100",))
        self.assertEqual(seleccionar("NAS100, SP500, btcusdt"),("NAS100","SP500","BTCUSDT"))

    def test_cme_y_duplicados(self):
        for s in ("NQ","MNQ","NQH27","nas100, NAS100","XYZ100","BTC NAS100"):
            self.assertRaises(ValueError,seleccionar,s)

    @patch("datos.time.sleep")
    def test_rutas_de_mercado(self,espera):
        tiempo=Tiempo()
        ws=Canal(tiempo)
        d=datos.obtener(ws,("NAS100","SP500","BTCUSDT","ETHUSDT"),0,60)
        rutas = [(q["payload"]["provider"],q["payload"]["symbol"]) for q in ws.pedidos]
        self.assertEqual(rutas,[("composite","XYZ100"),("hyperliquid","xyz:SP500"),
                                ("binance","BTCUSDT"),("binance","ETHUSDT")])
        self.assertEqual(len(d[0]),4)

    def test_rechazo_de_fuente_erronea(self):
        v=dict(symbol="XYZ100",provider="binance",interval="1m",openTime=0,
               isFinal=True,open="100",high="100",low="100",close="100")
        self.assertRaises(ValueError,datos.procesar,
                          {"op":"res","id":1,"result":[v]},1,"NAS100",0,60)

    def test_no_sustituye_datos_ausentes(self):
        self.assertRaises(ValueError,datos.procesar,dict(op="res",id=1,result=[]),1,"NAS100",0,60)

    def test_costos_por_mercado(self):
        for s,fee,swap,fric in (("NAS100","0.000025","0.00015","0.000075"),
                                 ("SP500","0.000025","0.00015","0.000075"),
                                 ("BTCUSDT","0.0003","0.0003","0.0002")):
            m = Motor(3540)
            barras = {s:Vela(*[D(20000)]*4)}
            m.paso(3540,barras,dict(NAS,mercado=s))
            q=m.pos.cantidad
            self.assertLessEqual(D(m.eventos[-1]["riesgo_estimado"]),10)
            m.paso(3600,barras,agente.propuesta("CERRAR"))
            self.assertEqual(m.costos["comision"],q*40000*D(fee))
            self.assertEqual(m.costos["swap"],q*20000*D(swap)/24)
            self.assertEqual(m.costos["friccion"],q*40000*D(fric))
            self.assertEqual(D("5000")-m.saldo,sum(m.costos.values()))

    def test_tabla_que_recibe_el_modelo(self):
        c = Motor(0).contexto(0,["NAS100","BTCUSDT"])["costos_por_mercado"]
        self.assertEqual(D(c["NAS100"]["comision_pb_por_lado"]),D("0.25"))
        self.assertEqual(D(c["BTCUSDT"]["comision_pb_por_lado"]),D("3"))

    def test_replay_de_indice(self):
        v = Vela(*[D(20000)]*4)
        with tempfile.TemporaryDirectory() as d:
            archivo=Path(d)/"nas.csv"
            escribir_csv({t*60:{"NAS100":v} for t in range(31)},archivo)
            m=simular(cargar(archivo),lambda c:NAS)
            self.assertEqual(m.pos.simbolo,"NAS100")

    def test_fraccion_de_indice_sin_multiplicador_cme(self):
        m=Motor(0)
        m.paso(0,{"NAS100":Vela(*[D(20000)]*4)},NAS)
        self.assertLess(m.pos.cantidad,1)
        self.assertLessEqual(m.pos.cantidad*m.pos.entrada,2500)

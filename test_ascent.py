"""Pruebas reproducibles, sin salidas de red ni gastos."""
import json
import os
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import agente
from agente import propuesta,validar
from ascent import simular,ejemplo,Guion,escribir_csv
from motor import Motor,Vela,Posicion,PISO,PLAZO,SWAP,DIA,cargar
import datos
from escenarios import barreras

S = "BTCUSDT"
BASE = Path(__file__).parent
L = propuesta("LONG",S,50,100)
C = propuesta("SHORT",S,50,100)


def barra(o=100,h=100,l=100,c=100):
    return {S:Vela(*map(lambda x:D(str(x)),(o,h,l,c)))}


def posicion(m,saldo=5000):
    m.saldo = m.equity = m.base_dia = D(saldo)
    m.pos = Posicion(S,1,D(10),D(100),D(99),D(102),m.saldo)


class Reglas(unittest.TestCase):
    def test_piso_exacto_incluye_flotante(self):
        m = Motor(60)
        posicion(m,5000)
        m.paso(60,barra(75,80,74,77))
        self.assertEqual(m.estado,"PISO")
        self.assertFalse(m.pos)

    def test_salto_puede_superar_stop(self):
        m = Motor(60)
        m.paso(60,barra(),L)
        m.paso(120,barra(96,97,95,96))
        self.assertLess(m.saldo,4970)
        self.assertTrue(m.pausa)
        self.assertIsNone(m.pos)

    def test_reserva_interna_distinta_de_infraccion(self):
        m = Motor(60)
        posicion(m)
        m.paso(60,barra(77,80,74,79))
        self.assertEqual(m.estado,"CORTE_INTERNO")
        self.assertGreater(m.saldo,PISO)

    def test_plazo_sin_operaciones(self):
        m = Motor(0)
        for t in range(0,PLAZO,60):
            m.paso(t,{})
        self.assertEqual((m.estado,m.premio),("VENCIMIENTO",0))

    def test_al_vencer_no_hay_entrada(self):
        m = Motor(0)
        m.paso(PLAZO,barra(100,102,100,101),L)
        self.assertEqual(m.estado,"VENCIMIENTO")
        self.assertEqual(m.cierres,0)

    def test_nuevo_nivel_reinicia_saldo_y_tiempo(self):
        m = Motor(60)
        posicion(m,5240)
        m.paso(60,barra(100,101,100,100))
        self.assertEqual((m.nivel,m.saldo,m.vence,m.premio),(2,5000,120+PLAZO,0))

    def test_no_se_acumulan_premios(self):
        for hasta,premio in [(2,"112.50"),(3,"337.50"),(4,"1350"),(5,"6525")]:
            with self.subTest(hasta=hasta):
                m = Motor(0,hasta=hasta)
                for i in range(250):
                    m.paso(i*60,barra(100,102,100,101),L)
                    if m.estado!="EN_CURSO":
                        break
                self.assertEqual(m.premio,D(premio))
                self.assertEqual(m.nivel,hasta)
                self.assertEqual(len([x for x in m.eventos if x["tipo"]=="NIVEL_SUPERADO"]),hasta)
                self.assertRaises(ValueError,m.paso,i*60+60,barra())

    def test_perder_nivel_5_anula_cobro(self):
        m = Motor(0,hasta=5)
        for i in range(4):
            posicion(m,m.meta-10)
            m.paso(60*i,barra(100,102,100,101))
        self.assertEqual(m.nivel,5)
        posicion(m)
        m.paso(240,barra(70,71,69,70))
        self.assertEqual((m.estado,m.premio),("PISO",0))

    def test_seleccion_adversa_largo_y_corto(self):
        for d in [L,C]:
            m = Motor(0)
            m.paso(0,barra(100,102,98,100),d)
            self.assertEqual(m.ambiguas,1)
            self.assertEqual(m.eventos[-1]["motivo"],"STOP")
            self.assertTrue(D("4990")<=m.saldo<D("4991"))

    def test_swap_en_hito_y_no_al_abrir(self):
        m = Motor(0,offset=0)
        m.paso(0,barra(),C)
        q = m.pos.cantidad
        for i in range(1,60):
            m.paso(i*60,barra())
        self.assertEqual(m.costos["swap"],0)
        m.paso(3600,barra(),propuesta("CERRAR"))
        self.assertEqual(m.costos["swap"],q*100*SWAP)
        self.assertIsNone(m.pos)

    def test_costos_en_ambos_lados(self):
        m = Motor(0)
        m.paso(0,barra(),L)
        q = m.pos.cantidad
        m.paso(60,barra(),propuesta("CERRAR"))
        self.assertEqual(m.costos["comision"],q*200*D("0.0003"))
        self.assertEqual(m.costos["friccion"],q*200*D("0.0002"))
        self.assertEqual(5000-m.saldo,sum(m.costos.values()))

    def test_tres_perdidas_y_rearme(self):
        m = Motor(DIA-240)
        for i in [4,3,2]:
            m.paso(DIA-i*60,barra(100,100,98,99),L)
        self.assertTrue(m.pausa)
        m.paso(DIA-60,barra(),L)
        self.assertEqual(m.rechazos,1)
        m.paso(DIA,barra(),L)
        self.assertIsNotNone(m.pos)

    def test_tope_por_entrada_y_exposicion(self):
        for pb in (1,5,20,100,400,5000):
            m = Motor(0)
            m.paso(0,barra(),propuesta("LONG",S,pb,200))
            self.assertLessEqual(D(m.eventos[-1]["riesgo_estimado"]),10)
            self.assertLessEqual(m.pos.cantidad*m.pos.entrada,2500)

    def test_objetivo_menor_a_costos(self):
        m = Motor(0)
        m.paso(0,barra(),propuesta("SHORT",S,10,2))
        self.assertEqual(m.rechazos,1)
        self.assertIsNone(m.pos)


class Modelo(unittest.TestCase):
    def setUp(self):
        self.ctx = {"mercados":{S:[]},"cuenta":{"posicion":None}}

    def test_rechaza_campos_extra_y_ordenes_invalidas(self):
        for d in [dict(L,riesgo=999),dict(L,accion="COBRAR"),dict(L,stop_pb=True),
                  dict(L,stop_pb=0),dict(L,mercado="OTROUSDT"),dict(L,objetivo_pb=5001),
                  dict(L,fundamento=""),propuesta("CERRAR"),None]:
            with self.subTest(d=d):
                self.assertRaises(ValueError,validar,d,self.ctx)

    def test_prohibe_piramidar(self):
        self.ctx["cuenta"]["posicion"] = {"lado":"LONG"}
        self.assertRaises(ValueError,validar,C,self.ctx)
        self.assertEqual(validar(propuesta("CERRAR"),self.ctx)["accion"],"CERRAR")

    def test_sin_datos_futuros(self):
        d = ejemplo()
        entradas = []
        def guardar(c):
            entradas.append(c)
            return propuesta()
        simular(d,guardar,cada=300)
        t = list(d)[30]
        d[t]["AAAUSDT"] = Vela(*[D("12345")]*4)
        simular(d,guardar,cada=300)
        self.assertEqual(entradas[0],entradas[1])
        self.assertEqual(entradas[1]["mercados"]["AAAUSDT"][-1],d[t-60]["AAAUSDT"].datos())

    def test_respuesta_invalida_interrumpe(self):
        m = simular(ejemplo(),lambda c:{"accion":"LONG"})
        self.assertEqual((m.estado,m.cierres),("INTERRUMPIDO",0))
        self.assertIsNone(m.pos)

    def test_grabacion_exacta(self):
        m = simular(cargar(BASE/"muestra.csv"),agente.Grabacion(BASE/"ejemplo.jsonl"))
        self.assertEqual(m.eventos,simular(ejemplo(),Guion()).eventos)
        self.assertEqual(m.resumen()["equity_usd"],"5029.47")

    def test_grabacion_incompatible(self):
        with self.assertRaises(RuntimeError):
            simular(ejemplo(),agente.Grabacion(BASE/"ejemplo.jsonl"),friccion_pb=5)

    @patch("agente.verificar_sesion")
    def test_reusar_diario_no_consume(self,cliente):
        modelo = agente.Codex("auto",1,agente.Grabacion(BASE/"ejemplo.jsonl"))
        self.assertEqual(simular(ejemplo(),modelo).cierres,4)
        cliente.assert_not_called()


class Datos(unittest.TestCase):
    def test_rechazo_de_huecos_y_cambio_de_universo(self):
        for completo in (True,False):
            d = ejemplo()
            t = list(d)[55]
            if completo:
                del d[t]
            else:
                del d[t]["AAAUSDT"]
            with tempfile.TemporaryDirectory() as tmp:
                ruta = Path(tmp)/"datos.csv"
                escribir_csv(d,ruta)
                self.assertRaises(ValueError,cargar,ruta)

    def test_rechazo_de_precios(self):
        for v in [0,-1,"NaN","Infinity",101]:
            self.assertRaises(ValueError,barra,v)

    @patch.dict(os.environ,{"MFP_TEST_KEY":"fp_live_nunca"})
    def test_bloquea_credencial_de_desafio(self):
        self.assertRaises(ValueError,datos.clave_prueba)

    def test_historia_de_marcas_sin_red(self):
        ws = MagicMock()
        vela = dict(provider="binance",symbol=S,interval="1m",openTime=0,isFinal=True,
                    open="100",high="101",low="98",close="99")
        frame = dict(id=1,op="res",result=[vela])
        ws.recv.return_value = json.dumps(frame)
        self.assertEqual(datos.obtener(ws,[S],0,60)[0][S].c,99)
        request = json.loads(ws.send.call_args.args[0])
        self.assertEqual(request["method"],"candles.history")
        self.assertEqual(request["payload"]["priceKind"],"mark")
        for cambios in [dict(isFinal=False),dict(priceKind="trade"),dict(provider="bybit")]:
            mal = dict(frame,result=[dict(vela,**cambios)])
            self.assertRaises(ValueError,datos.procesar,mal,1,S,0,60)


class Escenarios(unittest.TestCase):
    def test_masa_total(self):
        for n in (30,60,90,150):
            for p in (0,.4,.5,.6,1):
                self.assertAlmostEqual(sum(barreras(250,p,n)),1)

    def test_minimo_de_48_ganadoras_en_quinto_nivel(self):
        self.assertEqual(barreras(950,1,47),(0,0,1))
        self.assertEqual(barreras(950,1,48),(1,0,0))

    def test_primer_toque_antes_de_final(self):
        self.assertEqual(barreras(20,.5,3),(.625,0,.375))

    def test_piso_inclusivo(self):
        self.assertEqual(barreras(250,0,25),(0,1,0))
        self.assertEqual(barreras(250,0,24),(0,0,1))


if __name__=="__main__":
    unittest.main()

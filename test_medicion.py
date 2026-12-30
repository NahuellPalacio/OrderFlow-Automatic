"""Método anterior y escáner con las mismas entradas simuladas. Sin red ni consumo del plan."""
import unittest

import medir_latencia
from simulacion import LENTA


class Medicion(unittest.TestCase):
    def test_linea_base_de_la_version_anterior(self):
        # Ocho mercados: siete pausas de 2,1 s por tanda, después de los 12 s de espera del cierre.
        self.assertAlmostEqual(7 * 2.1, 14.7)
        r = medir_latencia.anterior(8, 1, 34)
        self.assertEqual(r["consultas"], 1)
        self.assertGreater(r["arranque_en_frio_s"], 14.7)

    @LENTA
    def test_ocho_mercados_y_respuesta_de_34_segundos(self):
        c = medir_latencia.comparar(8, 6, 34)
        antes, ahora = c["anterior"], c["nuevo"]
        self.assertEqual((antes["consultas"], ahora["consultas"]), (6, 6))       # mismas consultas a Codex
        self.assertEqual((antes["descartes"], ahora["descartes"]), (6, 0))
        self.assertTrue(12 + 14.7 < antes["inicio_mediana_s"] < 12 + 14.7 + 3)
        self.assertEqual((ahora["inicio_mediana_s"], ahora["inicio_p95_s"]), (2.0, 2.0))
        self.assertLess(antes["margen_mediano_s"], 0)
        self.assertEqual(ahora["margen_mediano_s"], 23.0)
        self.assertEqual((antes["cobertura_pct"], ahora["cobertura_pct"]), (100.0, 100.0))
        self.assertEqual(ahora["rechazos_de_cuota"], 0)
        self.assertGreater(ahora["arranque_en_frio_s"], antes["arranque_en_frio_s"])   # el frío es más lento

    @LENTA
    def test_tres_mercados_no_empeoran_y_treinta_y_dos_solo_entran_con_el_escaner(self):
        tres = medir_latencia.comparar(3, 6, 34)
        self.assertEqual((tres["anterior"]["descartes"], tres["nuevo"]["descartes"]), (0, 0))
        self.assertLess(tres["nuevo"]["recepcion_mediana_s"], tres["anterior"]["recepcion_mediana_s"])
        muchos = medir_latencia.comparar(32, 6, 34)
        self.assertEqual(muchos["anterior"]["consultas"], 0)
        self.assertIn("Ventana vencida", muchos["anterior"]["nota"])
        self.assertEqual((muchos["nuevo"]["consultas"], muchos["nuevo"]["descartes"], muchos["nuevo"]["libros"]), (6, 0, 32))


if __name__ == "__main__":
    unittest.main()

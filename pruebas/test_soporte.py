"""Lectura de valores en soportes, con textos ficticios."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nucleo import soporte  # noqa: E402


class Montos(unittest.TestCase):
    def valores(self, t):
        return sorted(c["pesos"] for c in soporte.montos(t))

    def test_formatos(self):
        self.assertEqual(self.valores("valor $ 96.930.000,00 M/CTE"), [96930000])
        self.assertEqual(self.valores("valor $96,930,000.50"), [96930000.5])
        self.assertEqual(self.valores("total 96'930.000 pesos"), [96930000])
        self.assertEqual(self.valores("$ 96. 930. 000"), [96930000])

    def test_ignora_identificaciones(self):
        self.assertEqual(self.valores("C.C. 79.123.456 de Bogotá, NIT 830.111.222-1, cédula de ciudadanía No. 52.123.456"), [])
        self.assertEqual(self.valores("NIT 830.111.222-1 por valor de $ 5.000.000"), [5000000])

    def test_anio(self):
        c = dict(valor_smmlv=150.43, participacion=100.0)
        self.assertEqual(soporte.anio_coincidente(96930000, c), 2015)
        self.assertIsNone(soporte.anio_coincidente(96000000, c))
        self.assertIsNone(soporte.anio_coincidente(96930000, c, desde=2016))

    def test_anio_consorcio(self):  # el RUP trae la parte propia y el soporte el total
        self.assertEqual(soporte.anio_coincidente(64435000, dict(valor_smmlv=50.0, participacion=50.0)), 2015)


if __name__ == "__main__":
    unittest.main()

"""Pruebas con datos ficticios. Ejecutar: .venv/Scripts/python -m unittest discover pruebas"""
import itertools
import random
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nucleo import evaluacion as ev, secop  # noqa: E402


def contrato(n, valor, codigos, part=100.0):
    return dict(id=str(n), consecutivo=n, contratante=f"E{n}", contratista="X", valor_smmlv=valor,
                participacion=part, consorcio=part != 100.0, codigos=codigos)


def empresa(contratos=()):
    return dict(
        en_firme=True, fecha_certificado="2026-12-01", limite_representante_smmlv=600, contratos=list(contratos),
        indicadores=dict(liquidez=2.0, endeudamiento=0.5, cobertura_intereses=None,
                         rentabilidad_patrimonio=0.03, rentabilidad_activo=0.01),
        financiero=dict(activo_corriente=200.0, pasivo_corriente=100.0, activo_total=400.0, pasivo_total=200.0,
                        patrimonio=200.0, utilidad_operacional=7.6, gastos_intereses=0.0))


P = dict(precio_base=1000.0, cierre="2026-12-20T10:00:00")


def res(req, emp=None, p=P, smmlv=10):
    return ev.evaluar(emp or empresa(), req, p, smmlv)["resultado"]


class Financiero(unittest.TestCase):
    def test_limites_exactos(self):
        self.assertEqual(res(dict(liquidez=2, endeudamiento=.5, completo=True)), "cumple")
        self.assertEqual(res(dict(liquidez=2.01)), "no_cumple")
        self.assertEqual(res(dict(endeudamiento=.49)), "no_cumple")

    def test_parcial_y_vacio(self):
        self.assertEqual(res(dict(liquidez=1)), "parcial")
        self.assertEqual(res({}), "sin_requisitos")

    def test_redondeo_del_rup(self):  # certifica 0,03 y calcula 0,038
        self.assertEqual(res(dict(rentabilidad_patrimonio=.035)), "verificar")
        self.assertEqual(res(dict(rentabilidad_patrimonio=.04)), "no_cumple")

    def test_indeterminado(self):
        self.assertEqual(res(dict(cobertura_intereses=1)), "verificar")

    def test_capital_por_porcentaje(self):
        self.assertEqual(res(dict(capital_trabajo_pct=10)), "parcial")
        self.assertEqual(res(dict(capital_trabajo_pct=11)), "no_cumple")
        self.assertEqual(res(dict(capital_trabajo_pct=10), p=dict(P, precio_base=0)), "verificar")

    def test_representante_y_vigencia(self):
        self.assertEqual(res(dict(liquidez=1), p=dict(P, precio_base=6001)), "verificar")
        self.assertEqual(res(dict(liquidez=1), p=dict(P, cierre="2027-01-01T08:00:00")), "verificar")


class Experiencia(unittest.TestCase):
    A, B = "80101600", "93141500"

    def test_acumulado_con_maximo(self):
        e = empresa([contrato(1, 50, [self.A]), contrato(2, 40, [self.A]), contrato(3, 30, [self.A]),
                     contrato(4, 999, [self.B])])
        r = dict(exp_max_contratos=2, exp_codigos=[self.A])
        self.assertEqual(res(dict(r, exp_smmlv=90), e), "parcial")
        self.assertEqual(res(dict(r, exp_smmlv=91), e), "no_cumple")

    def test_valor_contra_presupuesto(self):  # presupuesto 1000 / SMMLV 10 = 100 SMMLV
        e = empresa([contrato(1, 60, [self.A]), contrato(2, 40, [self.A])])
        self.assertEqual(res(dict(exp_pct=100), e), "parcial")
        self.assertEqual(res(dict(exp_pct=101), e), "no_cumple")
        self.assertEqual(res(dict(exp_pct=100, exp_max_contratos=1), e), "no_cumple")
        self.assertEqual(res(dict(exp_pesos=1000), e), "parcial")
        self.assertEqual(res(dict(exp_pesos=1010), e), "no_cumple")
        self.assertEqual(res(dict(exp_un_contrato_pct=60), e), "parcial")
        self.assertEqual(res(dict(exp_un_contrato_pct=61), e), "no_cumple")
        self.assertEqual(res(dict(exp_un_contrato_pesos=610), e), "no_cumple")
        self.assertEqual(res(dict(exp_pct=100), e, p=dict(P, precio_base=0)), "verificar")
        self.assertEqual(res(dict(exp_un_contrato_pct=50), e, p=dict(P, precio_base=0)), "verificar")

    def test_informa_todas_las_condiciones(self):
        e = empresa([contrato(1, 60, [self.A]), contrato(2, 30, [self.B])])
        r = ev.evaluar(e, dict(exp_pct=100, exp_un_contrato_pct=70), P, 10)
        self.assertEqual([(f["tiene"], f["estado"]) for f in r["filas"]], [(60, "no_cumple"), (90, "no_cumple")])
        # Cada condición se puede cumplir por separado, pero no a la vez con un solo contrato.
        r = ev.evaluar(e, dict(exp_smmlv=50, exp_max_contratos=1, exp_codigos=[self.A, self.B], exp_modo="conjunto"), P, 10)
        self.assertEqual((r["resultado"], r["filas"][-1]["nombre"]), ("no_cumple", "Condiciones al mismo tiempo"))
        self.assertEqual(res(dict(exp_pct=100)), "no_cumple")

    def test_participacion(self):
        e = empresa([contrato(1, 100, [self.A], 60.0)])
        self.assertEqual(res(dict(exp_smmlv=60), e), "parcial")
        self.assertEqual(res(dict(exp_smmlv=61), e), "no_cumple")

    def test_modos(self):
        e = empresa([contrato(1, 50, [self.A]), contrato(2, 40, [self.B])])
        r = dict(exp_codigos=[self.A, self.B])
        self.assertEqual(res(dict(r, exp_modo="todos"), e), "no_cumple")
        self.assertEqual(res(dict(r, exp_modo="conjunto"), e), "parcial")
        self.assertEqual(res(dict(r, exp_modo="conjunto", exp_max_contratos=1), e), "no_cumple")

    def test_nivel_y_codigo_invalido(self):
        e = empresa([contrato(1, 50, ["80101600"])])
        self.assertEqual(res(dict(exp_codigos=["80101601"]), e), "parcial")
        self.assertEqual(res(dict(exp_codigos=["80101500"]), e), "no_cumple")
        self.assertEqual(res(dict(exp_codigos=["80101500"], exp_nivel="familia"), e), "parcial")
        self.assertEqual(res(dict(exp_codigos=["801"]), e), "verificar")

    def test_sin_experiencia_o_maximo_solo(self):
        self.assertEqual(res(dict(exp_smmlv=1)), "no_cumple")
        self.assertNotIn(res(dict(exp_max_contratos=3)), ("cumple", "parcial"))

    def test_combinacion_contra_fuerza_bruta(self):
        az = random.Random(7)
        univ = ["80101600", "93141500", "86101700", "55121700"]
        for _ in range(300):
            cs = [contrato(i, az.randint(1, 99), az.sample(univ, az.randint(1, 3))) for i in range(az.randint(1, 7))]
            cods, nmax, nmin = az.sample(univ, 2), az.randint(1, 5), az.randint(1, 2)
            uno, conj = az.choice([None, 60]), az.random() < .7
            mejor = None
            for k in range(nmin, min(nmax, len(cs)) + 1):
                for s in itertools.combinations(cs, k):
                    if conj and not {c[:6] for c in cods} <= {x[:6] for c in s for x in c["codigos"]}:
                        continue
                    if uno and max(c["valor_smmlv"] for c in s) < uno:
                        continue
                    mejor = max(mejor or 0, sum(c["valor_smmlv"] for c in s))
            r = ev.mejor_combinacion(cs, cods, 6, conj, uno, nmin, min(nmax, len(cs)))
            self.assertEqual(r and r[0], mejor)


class Agrupar(unittest.TestCase):
    TARDE = dict(fecha_de_publicacion_del="2026-12-05T08:00:00.000")

    def fila(self, **k):
        return {**dict(id_del_proceso="R1", id_del_portafolio="B1", estado_del_procedimiento="Publicado", adjudicado="No",
                       estado_de_apertura_del_proceso="Abierto", fecha_de_publicacion_del="2026-12-01T08:00:00.000",
                       fecha_de_recepcion_de="2026-12-20T10:00:00.000", codigo_principal_de_categoria="V1.80101601",
                       categorias_adicionales="V1.93141500"), **k}

    def fases(self, *f):
        return [p["fase"] for p in secop.agrupar(f, {"801016"}, datetime(2026, 12, 16))]

    def test_una_por_proceso_y_ultima_fase(self):
        self.assertEqual(self.fases(self.fila(fase="a"), self.fila(fase="b", **self.TARDE)), ["b"])

    def test_descarta(self):
        self.assertEqual(self.fases(self.fila(), self.fila(estado_del_procedimiento="Cancelado", **self.TARDE)), [])
        self.assertEqual(self.fases(self.fila(), self.fila(estado_de_apertura_del_proceso="Cerrado", **self.TARDE)), [])
        self.assertEqual(self.fases(self.fila(fecha_de_recepcion_de="2026-12-15T10:00:00.000")), [])
        self.assertEqual(self.fases(self.fila(codigo_principal_de_categoria="V1.10101500")), [])

    def test_borrador_no_publico_no_tapa(self):
        self.assertEqual(self.fases(self.fila(fase="a"),
                                    self.fila(fase="b", estado_del_procedimiento="Borrador", **self.TARDE)), ["a"])


if __name__ == "__main__":
    unittest.main()

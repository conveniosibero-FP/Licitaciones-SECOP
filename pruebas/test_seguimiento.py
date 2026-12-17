"""Seguimiento y procesos nuevos, con SECOP simulado."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as ap  # noqa: E402
from nucleo import secop  # noqa: E402


def fase(pid, **k):
    return {**dict(id_del_proceso="R" + pid, id_del_portafolio=pid, referencia_del_proceso="REF-" + pid, adjudicado="No",
                   estado_del_procedimiento="Publicado", estado_de_apertura_del_proceso="Abierto",
                   fecha_de_publicacion_del="2026-12-01T08:00:00.000", fecha_de_recepcion_de="2099-01-01T10:00:00.000",
                   codigo_principal_de_categoria="V1.80101600", precio_base="1000"), **k}


class Seguimiento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = ap.Aplicacion(self.tmp.name)
        self.app.db.guardar("ajustes", "empresa", dict(codigos=["80101600"], contratos=[]))
        self.filas = [fase("A"), fase("B")]

        def todas(where):
            if "id_del_portafolio in" in where:
                return [f for f in self.filas if f"'{f['id_del_portafolio']}'" in where]
            return [f for f in self.filas if f.get("zona", True)]
        p = mock.patch.object(secop, "_todas", todas)
        p.start()
        self.addCleanup(p.stop)

    def nuevos(self, d):
        return sorted(p["id"] for p in d["procesos"] if p["nuevo"])

    def uno(self, d, pid):
        return next((p for p in d["procesos"] if p["id"] == pid), None)

    def test_nuevos_hasta_marcarlos(self):
        self.assertEqual(self.nuevos(self.app.buscar()), ["A", "B"])
        self.assertEqual(self.nuevos(self.app.buscar()), ["A", "B"])  # repetir la búsqueda no los borra
        self.assertEqual(self.nuevos(self.app.marcar_vistos({"ids": ["A"]})), ["B"])
        self.app.marcar_vistos({"ids": ["B"]})
        self.filas.append(fase("C"))
        self.assertEqual(self.nuevos(self.app.buscar()), ["C"])
        self.assertEqual(self.nuevos(self.app.seguir(dict(id="C", estado="tentativo"))), [])

    def test_datos_anteriores_no_son_nuevos(self):
        self.app.buscar()
        viejo = self.app.db.leer("procesos", "A")
        for k in ("nuevo", "abierto"):  # como los guardaba la versión anterior
            viejo.pop(k)
        self.app.db.guardar("procesos", "A", viejo)
        self.assertTrue(self.uno(self.app.procesos(), "A")["vigente"])
        self.assertEqual(self.nuevos(self.app.buscar()), ["B"])

    def test_estados_y_quitar(self):
        self.app.buscar()
        s = lambda d: self.uno(d, "A")["seguimiento"]
        self.assertEqual(s(self.app.seguir(dict(id="A", estado="tentativo")))["estado"], "tentativo")
        self.assertEqual(s(self.app.seguir(dict(id="A", estado="presentado", fecha="2026-12-15"))),
                         dict(estado="presentado", fecha="2026-12-15"))
        self.assertIsNone(s(self.app.seguir(dict(id="A", estado=None))))
        for malo in (dict(id="A", estado="x"), dict(id="A", estado="presentado", fecha="2099-01-01"),
                     dict(id="A", estado="presentado", fecha="ayer"), dict(id="Z", estado="tentativo")):
            with self.assertRaises(ap.Error):
                self.app.seguir(malo)

    def test_presentado_sigue_visible_y_se_actualiza(self):
        self.app.buscar()
        self.app.seguir(dict(id="A", estado="presentado"))
        self.filas[0] = fase("A", estado_del_procedimiento="Seleccionado", adjudicado="Si", nombre_del_proveedor="ACME",
                             fecha_de_recepcion_de=None, zona=False)
        p = self.uno(self.app.buscar(), "A")
        self.assertEqual((p["estado"], p["proveedor"], p["vigente"], p["en_ultima"]), ("Seleccionado", "ACME", False, False))
        self.assertEqual(p["cierre"], "2099-01-01T10:00:00.000")  # conserva la fecha conocida

    def test_agregar_por_referencia(self):
        self.filas.append(fase("X", codigo_principal_de_categoria="V1.10101500", zona=False))
        with mock.patch.object(secop, "_pedir", lambda p: [dict(id_del_portafolio="X")]):
            self.assertEqual([p["id"] for p in self.app.buscar_referencia(dict(referencia="REF-X"))["hallados"]], ["X"])
        self.app.seguir(dict(id="X", estado="tentativo"))
        p = self.uno(self.app.buscar(), "X")
        self.assertEqual((p["vigente"], p["en_ultima"], p["nuevo"], p["coinciden"]), (True, False, False, []))

    def test_fallo_no_cambia_nada(self):
        self.app.buscar()
        antes = self.app.db.todos("procesos")
        with mock.patch.object(secop, "_todas", side_effect=secop.SecopNoDisponible("x")), self.assertRaises(ap.Error):
            self.app.buscar()
        self.assertEqual(self.app.db.todos("procesos"), antes)


if __name__ == "__main__":
    unittest.main()

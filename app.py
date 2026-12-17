"""Licitaciones SECOP: aplicativo local. Ejecutar con iniciar.bat"""
import json
import re
import sys
import threading
import urllib.parse
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from nucleo import evaluacion, rup, secop, soporte
from nucleo.datos import Datos

RAIZ = Path(__file__).resolve().parent
TIPOS = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
SOPORTES_OK = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
AJUSTES = {"smmlv": 1750905, "smmlv_anio": 2026,
           "departamentos": ["Distrito Capital de Bogotá", "Cundinamarca"]}
MAX_ARCHIVO = 30 * 1024 * 1024


class Error(Exception):
    def __init__(self, mensaje, codigo=400):
        super().__init__(mensaje)
        self.codigo = codigo


def num(v, nombre, minimo=0):
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < minimo or v > 1e15:
        raise Error(f"Valor no válido en {nombre}.")
    return v


class Aplicacion:
    def __init__(self, carpeta):
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.db = Datos(self.carpeta / "licitaciones.db")
        self.buscando = threading.Lock()
        self.hallados = {}  # procesos vistos al buscar por referencia, aún sin agregar

    def ajustes(self):
        return {**AJUSTES, **self.db.leer("ajustes", "general", {})}

    # --- empresa ---------------------------------------------------------
    def _soportes(self, cid):
        d = self.carpeta / "soportes" / cid
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    def _vista_empresa(self, e):
        if not e:
            return None
        e["calculados"] = rup.calculados(e["financiero"])
        for c in e["contratos"]:
            c["soportes"] = self._soportes(c["id"])
            c["valor_propio"] = evaluacion.valor_propio(c)
        return e

    def ver_empresa(self):
        aj = self.ajustes()
        return {"empresa": self._vista_empresa(self.db.leer("ajustes", "empresa")),
                "borrador": self._vista_empresa(self.db.leer("ajustes", "borrador")),
                "smmlv": {**soporte.SMMLV, aj["smmlv_anio"]: aj["smmlv"]}}

    def cargar_rup(self, contenido):
        try:
            e = rup.leer(contenido)
        except rup.RupInvalido as x:
            raise Error(str(x)) from x
        previos = {c["id"]: c for c in (self.db.leer("ajustes", "empresa") or {}).get("contratos", [])}
        for c in e["contratos"]:
            for k in ("objeto", "valor_pesos", "anio"):
                c[k] = previos.get(c["id"], {}).get(k) or c[k]
        self.db.guardar("ajustes", "borrador", e)
        return self.ver_empresa()

    def guardar_empresa(self, d):
        """Confirma el borrador o corrige la empresa. Solo se aceptan campos editables."""
        origen = "borrador" if d.get("borrador") else "empresa"
        e = self.db.leer("ajustes", origen)
        if not e:
            raise Error("No hay un RUP cargado.")
        for grupo in ("financiero", "indicadores"):
            for k in e[grupo]:
                if k in (d.get(grupo) or {}):
                    e[grupo][k] = num(d[grupo][k], k.replace("_", " "), -1e15)
        if "limite_representante_smmlv" in d:
            e["limite_representante_smmlv"] = num(d["limite_representante_smmlv"], "límite del representante")
        cambios = {c.get("id"): c for c in d.get("contratos") or []}
        for c in e["contratos"]:
            n = cambios.get(c["id"])
            if n:
                c["valor_smmlv"] = num(n.get("valor_smmlv"), f"contrato {c['consecutivo']}")
                c["participacion"] = num(n.get("participacion"), f"participación {c['consecutivo']}")
                if (c["participacion"] or 0) > 100:
                    raise Error(f"La participación del contrato {c['consecutivo']} supera 100%.")
                c["objeto"] = str(n.get("objeto") or "")[:3000]
                c["valor_pesos"] = num(n.get("valor_pesos"), f"valor en pesos {c['consecutivo']}")
                c["anio"] = num(n.get("anio"), f"año {c['consecutivo']}", 1990)
                if c["anio"] is not None and (c["anio"] != int(c["anio"]) or c["anio"] > secop.ahora().year):
                    raise Error(f"Revisa el año del contrato {c['consecutivo']}.")
        self.db.guardar("ajustes", "empresa", e)
        if origen == "borrador":
            self.db.borrar("ajustes", "borrador")
        return self.ver_empresa()

    def _contrato(self, cid):
        for clave in ("empresa", "borrador"):
            for c in (self.db.leer("ajustes", clave) or {}).get("contratos", []):
                if c["id"] == cid:
                    return c
        raise Error("No existe ese contrato.", 404)

    def ruta_soporte(self, cid, nombre):
        self._contrato(cid)
        nombre = re.sub(r"[^\w .()-]", "_", Path(nombre.replace("\\", "/")).name).strip(" .")[-120:]
        if Path(nombre).suffix.lower() not in SOPORTES_OK:
            raise Error("El soporte debe ser PDF, PNG o JPG.")
        return self.carpeta / "soportes" / cid / nombre

    def subir_soporte(self, cid, nombre, contenido):
        ruta = self.ruta_soporte(cid, nombre)
        if ruta.exists():
            raise Error("Ya hay un soporte con ese nombre en este contrato.")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        return {"soportes": self._soportes(cid)}

    def leer_soporte(self, cid, nombre):
        ruta = self.ruta_soporte(cid, nombre)
        if not ruta.is_file():
            raise Error("No existe ese soporte.", 404)
        try:
            return soporte.leer(ruta, self._contrato(cid))
        except soporte.LecturaFallida as x:
            raise Error(str(x)) from x

    # --- procesos --------------------------------------------------------
    def _evaluar(self, p, emp, aj):
        req = self.db.leer("evaluaciones", p["id"])
        if not req or not emp:
            return None
        return evaluacion.evaluar(emp, req, p, aj["smmlv"])

    @staticmethod
    def _vigente(p, ahora):
        return bool(p.get("abierto", p.get("en_ultima"))) and p["cierre"] > ahora

    def procesos(self):
        emp, aj, ahora = self.db.leer("ajustes", "empresa"), self.ajustes(), secop.ahora().isoformat()
        evaluados, seguidos = self.db.todos("evaluaciones"), self.db.todos("seguimiento")
        lista = []
        for p in self.db.todos("procesos").values():
            p["vigente"], p["seguimiento"] = self._vigente(p, ahora), seguidos.get(p["id"])
            p["nuevo"] = bool(p.get("nuevo")) and p["vigente"] and not p["seguimiento"]
            if not (p["vigente"] or p["seguimiento"] or p["id"] in evaluados):
                continue
            r = evaluacion.evaluar(emp, evaluados[p["id"]], p, aj["smmlv"]) if emp and p["id"] in evaluados else None
            p["resultado"] = r["resultado"] if r else None
            p["presupuesto_smmlv"] = p["precio_base"] / aj["smmlv"] if p["precio_base"] else None
            if emp:
                clases = {c[:6] for c in p["coinciden"]}
                afines = [c for c in emp["contratos"] if clases & {x[:6] for x in c["codigos"]}]
                p["afines"] = len(afines)
                p["afines_smmlv"] = sum(evaluacion.valor_propio(c) or 0 for c in afines)
            lista.append(p)
        lista.sort(key=lambda p: p["publicado"], reverse=True)
        return {"procesos": lista, "ultima": self.db.leer("ajustes", "ultima"), "ahora": ahora,
                "hay_empresa": bool(emp), "hay_borrador": bool(self.db.leer("ajustes", "borrador"))}

    def buscar(self):
        emp = self.db.leer("ajustes", "empresa")
        if not emp:
            raise Error("Primero confirma los datos del RUP en «Mi empresa»: de ahí salen los códigos.")
        if not self.buscando.acquire(blocking=False):
            raise Error("Ya hay una búsqueda en curso.", 409)
        try:
            nuevos, seguidos, revisados = secop.buscar(
                emp["codigos"], self.ajustes()["departamentos"], list(self.db.todos("seguimiento")))
            # Solo se llega aquí si toda la consulta respondió: un fallo no borra lo anterior.
            previos = self.db.todos("procesos")
            for p in previos.values():
                p["en_ultima"] = p["abierto"] = False
            listados = {p["id"] for p in nuevos}
            for p in [f for f in seguidos if f["id"] not in listados] + nuevos:
                previo = previos.get(p["id"], {})
                p["en_ultima"] = p["id"] in listados
                p["visto"] = previo.get("visto") or secop.ahora().isoformat()
                p["nuevo"] = previo.get("nuevo", False) if previo else True
                p["cierre"] = p["cierre"] or previo.get("cierre", "")
                previos[p["id"]] = p
            self.db.guardar_varios("procesos", previos)
            self.db.guardar("ajustes", "ultima", {"fecha": secop.ahora().isoformat(),
                                                  "revisados": revisados, "encontrados": len(nuevos)})
        except secop.SecopNoDisponible as x:
            raise Error(f"{x} Se conservan los resultados anteriores; intenta de nuevo en unos minutos.", 502) from x
        finally:
            self.buscando.release()
        return self.procesos()

    def buscar_referencia(self, d):
        texto = str(d.get("referencia") or "").strip()
        if not 5 <= len(texto) <= 100:
            raise Error("Escribe al menos los primeros 5 caracteres de la referencia.")
        emp = self.db.leer("ajustes", "empresa") or {"codigos": []}
        try:
            lista = secop.por_referencia(texto, emp["codigos"])
        except secop.SecopNoDisponible as x:
            raise Error(str(x), 502) from x
        seguidos, ahora = self.db.todos("seguimiento"), secop.ahora().isoformat()
        self.hallados = {p["id"]: dict(p) for p in lista}
        for p in lista:
            p["vigente"], p["seguimiento"] = self._vigente(p, ahora), seguidos.get(p["id"])
        return {"hallados": lista, "ahora": ahora}

    def seguir(self, d):
        """Marca un proceso como tentativo o presentado, o lo quita del seguimiento."""
        pid, estado = str(d["id"]), d.get("estado")
        p = self.db.leer("procesos", pid)
        if not p:
            p = self.hallados.get(pid)
            if not p:
                raise Error("No existe ese proceso.", 404)
            p = {**p, "en_ultima": False, "visto": secop.ahora().isoformat()}
        if estado is None:
            self.db.borrar("seguimiento", pid)
            return self.procesos()
        if estado not in ("tentativo", "presentado"):
            raise Error("Estado de seguimiento no válido.")
        hoy = secop.ahora().date()
        try:
            fecha = date.fromisoformat(d["fecha"]) if d.get("fecha") else hoy
        except (TypeError, ValueError):
            raise Error("La fecha no es válida.") from None
        if fecha > hoy:
            raise Error("La fecha de presentación no puede ser futura.")
        self.db.guardar("procesos", pid, {**p, "nuevo": False})
        self.db.guardar("seguimiento", pid, {"estado": estado, "fecha": fecha.isoformat()})
        return self.procesos()

    def marcar_vistos(self, d):
        ids = set(d["ids"])
        cambios = {k: {**p, "nuevo": False} for k, p in self.db.todos("procesos").items() if k in ids}
        self.db.guardar_varios("procesos", cambios)
        return self.procesos()

    def _proceso(self, pid):
        p = self.db.leer("procesos", pid)
        if not p:
            raise Error("No existe ese proceso.", 404)
        return p

    def ver_evaluacion(self, pid):
        p, aj, emp = self._proceso(pid), self.ajustes(), self.db.leer("ajustes", "empresa")
        p["vigente"] = self._vigente(p, secop.ahora().isoformat())
        p["seguimiento"] = self.db.leer("seguimiento", pid)
        return {"proceso": p, "requisitos": self.db.leer("evaluaciones", pid, {}),
                "evaluacion": self._evaluar(p, emp, aj), "smmlv": aj["smmlv"], "smmlv_anio": aj["smmlv_anio"],
                "empresa": {k: emp[k] for k in ("nombre", "nit", "fecha_certificado", "fecha_corte")} if emp else None}

    def guardar_evaluacion(self, pid, d):
        self._proceso(pid)
        req = {}
        for k in ("presupuesto", "capital_trabajo", "capital_trabajo_pct", "patrimonio", "patrimonio_pct",
                  "exp_smmlv", "exp_pct", "exp_pesos", "exp_max_contratos", "exp_min_contratos",
                  "exp_un_contrato_smmlv", "exp_un_contrato_pct", "exp_un_contrato_pesos",
                  *evaluacion.INDICADORES):
            req[k] = num(d.get(k), k.replace("_", " "))
        for k in ("exp_max_contratos", "exp_min_contratos"):
            if req[k] is not None and (req[k] < 1 or req[k] != int(req[k])):
                raise Error("El número de contratos debe ser un entero desde 1.")
        req["exp_codigos"] = [str(c)[:20] for c in (d.get("exp_codigos") or [])][:60]
        if d.get("exp_modo") == "conjunto" and len(req["exp_codigos"]) > 12:
            raise Error("Para cubrir códigos en conjunto, ingresa máximo 12 códigos.")
        req["exp_modo"] = d.get("exp_modo") if d.get("exp_modo") in ("alguno", "todos", "conjunto") else "alguno"
        req["exp_nivel"] = d.get("exp_nivel") if d.get("exp_nivel") in evaluacion.LARGO else "clase"
        req["otros"] = [{"texto": str(o.get("texto") or "")[:500], "estado": o.get("estado")}
                        for o in (d.get("otros") or [])[:60] if str(o.get("texto") or "").strip()]
        req["completo"] = bool(d.get("completo"))
        self.db.guardar("evaluaciones", pid, req)
        return self.ver_evaluacion(pid)

    def guardar_ajustes(self, d):
        smmlv, anio = num(d.get("smmlv"), "SMMLV", 1), num(d.get("smmlv_anio"), "año", 2000)
        if not smmlv or not anio:
            raise Error("Ingresa el valor y el año del SMMLV.")
        self.db.guardar("ajustes", "general", {"smmlv": smmlv, "smmlv_anio": int(anio)})
        return self.ajustes()


def crear_manejador(app):
    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, codigo, cuerpo, tipo, extra=()):
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(cuerpo)

        def _json(self, datos, codigo=200):
            self._enviar(codigo, json.dumps(datos, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _local(self):
            """Impide que otra página web abierta en el navegador use el aplicativo."""
            puerto = self.server.server_address[1]
            validos = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
            origen = self.headers.get("Origin")
            return self.headers.get("Host") in validos and (
                origen is None or origen in {"http://" + v for v in validos})

        def _atender(self, metodo):
            # El cuerpo se lee antes de responder para no cortar la conexión.
            try:
                largo = int(self.headers.get("Content-Length") or 0)
                if largo > MAX_ARCHIVO:
                    self.close_connection = True
                    return self._json({"error": "El archivo supera 30 MB."}, 413)
                cuerpo = self.rfile.read(largo) if largo else b""
                if not self._local():
                    return self._json({"error": "Origen no permitido."}, 403)
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                self._ruta(metodo, u.path, q, cuerpo)
            except Error as e:
                self._json({"error": str(e)}, e.codigo)
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                print("Solicitud no válida:", repr(e), file=sys.stderr)
                self._json({"error": "Solicitud no válida."}, 400)

        def _ruta(self, metodo, ruta, q, cuerpo):
            if metodo == "GET":
                if ruta == "/api/procesos":
                    return self._json(app.procesos())
                if ruta == "/api/empresa":
                    return self._json(app.ver_empresa())
                if ruta == "/api/ajustes":
                    return self._json(app.ajustes())
                if ruta == "/api/evaluacion":
                    return self._json(app.ver_evaluacion(q["id"]))
                if ruta == "/api/lectura":
                    return self._json(app.leer_soporte(q["contrato"], q["nombre"]))
                if ruta == "/api/soporte":
                    f = app.ruta_soporte(q["contrato"], q["nombre"])
                    if not f.is_file():
                        raise Error("No existe ese soporte.", 404)
                    return self._enviar(200, f.read_bytes(), SOPORTES_OK[f.suffix.lower()],
                                        [("Content-Disposition", "inline")])
                f = RAIZ / "web" / ("index.html" if ruta == "/" else ruta.lstrip("/"))
                if f.parent == RAIZ / "web" and f.suffix in TIPOS and f.is_file():
                    return self._enviar(200, f.read_bytes(), TIPOS[f.suffix] + "; charset=utf-8")
                raise Error("No encontrado.", 404)
            if ruta == "/api/rup":
                return self._json(app.cargar_rup(cuerpo))
            if ruta == "/api/soporte":
                return self._json(app.subir_soporte(q["contrato"], q["nombre"], cuerpo))
            if ruta == "/api/buscar":
                return self._json(app.buscar())
            d = json.loads(cuerpo or b"{}")
            if ruta == "/api/empresa":
                return self._json(app.guardar_empresa(d))
            if ruta == "/api/referencia":
                return self._json(app.buscar_referencia(d))
            if ruta == "/api/seguimiento":
                return self._json(app.seguir(d))
            if ruta == "/api/vistos":
                return self._json(app.marcar_vistos(d))
            if ruta == "/api/evaluacion":
                return self._json(app.guardar_evaluacion(q["id"], d))
            if ruta == "/api/ajustes":
                return self._json(app.guardar_ajustes(d))
            raise Error("No encontrado.", 404)

        def do_GET(self):
            self._atender("GET")

        def do_POST(self):
            self._atender("POST")

    return Manejador


def main():
    args = sys.argv[1:]
    puerto = int(args[args.index("--puerto") + 1]) if "--puerto" in args else 8765
    carpeta = args[args.index("--datos") + 1] if "--datos" in args else RAIZ / "datos"
    url = f"http://127.0.0.1:{puerto}"
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", puerto), crear_manejador(Aplicacion(carpeta)))
    except OSError:
        print(f"El puerto {puerto} está ocupado: es posible que el aplicativo ya esté abierto en {url}")
        if "--sin-navegador" not in args:
            webbrowser.open(url)
        return
    print(f"Aplicativo abierto en {url}\nCierra esta ventana para detenerlo.")
    if "--sin-navegador" not in args:
        webbrowser.open(url)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    # En Windows, SO_REUSEADDR permitiría dos copias en el mismo puerto.
    ThreadingHTTPServer.allow_reuse_address = sys.platform != "win32"
    main()

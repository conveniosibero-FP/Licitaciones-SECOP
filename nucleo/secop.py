"""Consulta SECOP II - Procesos de Contratación (datos.gov.co, SODA2)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://www.datos.gov.co/resource/p6dx-8zbt.json"
BOGOTA = timezone(timedelta(hours=-5))
SIN_UBICACION = "No Definido"
NO_PUBLICO = {"Borrador", "En aprobación", "Aprobado"}
TERMINADO = {"Cancelado", "Seleccionado", "Adjudicado"}
PAGINA = 5000
COLUMNAS = ("id_del_proceso,id_del_portafolio,referencia_del_proceso,entidad,departamento_entidad,ciudad_entidad,"
            "nombre_del_procedimiento,descripci_n_del_procedimiento,fase,estado_del_procedimiento,"
            "estado_de_apertura_del_proceso,adjudicado,fecha_de_publicacion_del,fecha_de_recepcion_de,precio_base,"
            "modalidad_de_contratacion,tipo_de_contrato,duracion,unidad_de_duracion,"
            "codigo_principal_de_categoria,categorias_adicionales,urlproceso,nombre_del_proveedor")


class SecopNoDisponible(RuntimeError):
    pass


def ahora():
    return datetime.now(BOGOTA).replace(tzinfo=None)


def _pedir(params, intentos=6):
    url = URL + "?" + urllib.parse.urlencode(params)
    error = ""
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=100) as r:
                datos = json.load(r)
            if isinstance(datos, list):
                return datos
            error = str(datos)[:200]
        except urllib.error.HTTPError as e:
            error = f"HTTP {e.code}"
            if e.code < 500 and e.code != 429:
                raise SecopNoDisponible(f"El portal rechazó la consulta ({error}).") from e
        except (OSError, ValueError) as e:
            error = str(e)
        if i < intentos - 1:
            time.sleep(2 + 2 * i)
    raise SecopNoDisponible(f"datos.gov.co no respondió tras {intentos} intentos ({error}).")


def _todas(where):
    filas, salto = [], 0
    while True:
        lote = _pedir({"$select": COLUMNAS, "$where": where, "$order": "id_del_proceso",
                       "$limit": PAGINA, "$offset": salto})
        filas += lote
        if len(lote) < PAGINA:
            return filas
        salto += PAGINA


def _lista(valores):
    return ",".join("'" + v.replace("'", "''") + "'" for v in valores)


def codigos_de(fila):
    texto = f"{fila.get('codigo_principal_de_categoria') or ''},{fila.get('categorias_adicionales') or ''}"
    salida = []
    for parte in texto.replace(";", ",").split(","):
        c = parte.strip().split("V1.")[-1]
        if len(c) == 8 and c.isdigit() and c not in salida:
            salida.append(c)
    return salida


def ficha(pid, fases, clases):
    """Resume un proceso a partir de su última fase pública. None si aún no tiene fases públicas."""
    publicas = [f for f in fases if f.get("estado_del_procedimiento") not in NO_PUBLICO]
    if not publicas:
        return None
    u = max(publicas, key=lambda f: f.get("fecha_de_publicacion_del") or "")
    codigos = codigos_de(u)
    principal = (u.get("codigo_principal_de_categoria") or "").split("V1.")[-1]
    enlace = u.get("urlproceso")
    enlace = enlace.get("url", "") if isinstance(enlace, dict) else (enlace or "")
    adjudicado = u.get("adjudicado") == "Si"
    proveedor = u.get("nombre_del_proveedor") or ""
    return {
        "id": pid, "referencia": (u.get("referencia_del_proceso") or "").split(" (")[0].strip(),
        "entidad": u.get("entidad"), "departamento": u.get("departamento_entidad"),
        "ciudad": u.get("ciudad_entidad"), "nombre": u.get("nombre_del_procedimiento"),
        "objeto": u.get("descripci_n_del_procedimiento"), "fase": u.get("fase"),
        "estado": u.get("estado_del_procedimiento"), "modalidad": u.get("modalidad_de_contratacion"),
        "tipo": u.get("tipo_de_contrato"),
        "duracion": f"{u.get('duracion') or ''} {u.get('unidad_de_duracion') or ''}".strip(),
        "publicado": min(f.get("fecha_de_publicacion_del") or "9999" for f in publicas),
        "fase_publicada": u.get("fecha_de_publicacion_del"), "cierre": u.get("fecha_de_recepcion_de") or "",
        "precio_base": float(u.get("precio_base") or 0), "codigos": codigos,
        "coinciden": [c for c in codigos if c[:6] in clases], "por_principal": principal[:6] in clases,
        "url": enlace if enlace.startswith("https://community.secop.gov.co/") else "",
        "adjudicado": adjudicado,
        "proveedor": proveedor if adjudicado and proveedor not in ("No Definido", "No Adjudicado") else "",
        "abierto": (u.get("estado_del_procedimiento") not in TERMINADO and not adjudicado
                    and u.get("estado_de_apertura_del_proceso") == "Abierto"),
    }


def fichas(filas, clases):
    """Une las fases de cada proceso en una sola ficha."""
    grupos = {}
    for f in filas:
        grupos.setdefault(f.get("id_del_portafolio") or f["id_del_proceso"], []).append(f)
    lista = [p for pid, fases in grupos.items() if (p := ficha(pid, fases, clases))]
    return sorted(lista, key=lambda p: p["publicado"], reverse=True)


def agrupar(filas, clases, momento):
    """Deja solo los procesos vigentes que tocan las clases dadas."""
    return [p for p in fichas(filas, clases)
            if p["abierto"] and p["coinciden"] and p["cierre"][:19] > momento.isoformat()[:19]]


def _fases_de(ids):
    filas = []
    for i in range(0, len(ids), 40):
        filas += _todas(f"id_del_portafolio in({_lista(ids[i:i + 40])})")
    return filas


def buscar(codigos, departamentos, seguidos=()):
    """Devuelve (vigentes con esos códigos, fichas al día de los seguidos, registros revisados)."""
    momento = ahora()
    clases = {c[:6] for c in codigos}
    deptos = list(departamentos) + [SIN_UBICACION]
    vigentes = _todas(f"departamento_entidad in({_lista(deptos)}) and "
                      f"fecha_de_recepcion_de>'{momento.isoformat()[:19]}'")
    candidatos = {f["id_del_portafolio"] for f in vigentes
                  if f.get("id_del_portafolio") and any(c[:6] in clases for c in codigos_de(f))}
    # Se traen todas las fases: la última puede estar cerrada o cancelada.
    fases = _fases_de(sorted(candidatos | set(seguidos)))
    sueltas = [f for f in vigentes if not f.get("id_del_portafolio")]
    propias = [f for f in fases if f["id_del_portafolio"] in candidatos]
    return (agrupar(sueltas + propias, clases, momento),
            fichas([f for f in fases if f["id_del_portafolio"] in set(seguidos)], clases), len(vigentes))


def por_referencia(texto, codigos):
    """Busca procesos de cualquier entidad cuya referencia empiece por el texto."""
    opciones = sorted({texto, texto.upper()})
    filas = _pedir({"$select": "id_del_portafolio", "$limit": 200, "$order": "fecha_de_publicacion_del DESC",
                    "$where": " or ".join(f"starts_with(referencia_del_proceso,{_lista([t])})" for t in opciones)})
    ids = list(dict.fromkeys(f["id_del_portafolio"] for f in filas if f.get("id_del_portafolio")))[:20]
    return fichas(_fases_de(ids), {c[:6] for c in codigos}) if ids else []

"""Compara los requisitos de un pliego con la empresa. Reglas fijas, sin IA."""
from datetime import date

from .rup import calculados

CUMPLE, NO, VERIFICAR = "cumple", "no_cumple", "verificar"
INDICADORES = {  # clave: (nombre, sentido)
    "liquidez": ("Índice de liquidez", ">="),
    "endeudamiento": ("Índice de endeudamiento", "<="),
    "cobertura_intereses": ("Razón de cobertura de intereses", ">="),
    "rentabilidad_patrimonio": ("Rentabilidad del patrimonio", ">="),
    "rentabilidad_activo": ("Rentabilidad del activo", ">="),
}
LARGO = {"clase": 6, "familia": 4, "segmento": 2}


def normalizar(codigo):
    d = "".join(ch for ch in str(codigo).split("V1.")[-1] if ch.isdigit())
    return d.ljust(8, "0") if len(d) in (2, 4, 6, 8) else None


def valor_propio(contrato):
    """SMMLV atribuibles a la empresa. En consorcio/UT aplica la participación (criterio prudente)."""
    if contrato["valor_smmlv"] is None or contrato.get("participacion") is None:
        return None
    return contrato["valor_smmlv"] * contrato["participacion"] / 100


def _coma(texto):
    """Punto decimal a coma, para textos sin separador de miles."""
    return texto.replace(".", ",")


def _fila(grupo, nombre, exigido, tiene, estado, detalle="", unidad="numero"):
    return dict(grupo=grupo, nombre=nombre, exigido=exigido, tiene=tiene,
                estado=estado, detalle=detalle, unidad=unidad)


def _ok(valor, sentido, limite):
    # Tolerancia mínima solo para el redondeo binario de los decimales.
    return valor >= limite - 1e-9 if sentido == ">=" else valor <= limite + 1e-9


def _indicadores(emp, req):
    filas, calc = [], calculados(emp["financiero"])
    for k, (nombre, sentido) in INDICADORES.items():
        lim = req.get(k)
        if lim is None:
            continue
        cert, cal = emp["indicadores"].get(k), calc[k]
        if cert is None:
            filas.append(_fila("Financiero", nombre, f"{sentido} {lim:g}", cal, VERIFICAR,
                               "El RUP no trae un valor numérico (puede ser indeterminado). "
                               "Revisa qué dice el pliego para ese caso."))
            continue
        a = _ok(cert, sentido, lim)
        b = a if cal is None else _ok(cal, sentido, lim)
        if a == b:
            dif = "" if a else "Diferencia: " + _coma(f"{abs(cert - lim):.4g}")
            filas.append(_fila("Financiero", nombre, f"{sentido} {lim:g}", cert, CUMPLE if a else NO, dif))
        else:
            filas.append(_fila("Financiero", nombre, f"{sentido} {lim:g}", cert, VERIFICAR,
                               f"El RUP certifica {_coma(f'{cert:g}')}, pero el cálculo con las cifras da {_coma(f'{cal:.4f}')}. "
                               "El resultado depende de cuál use la entidad."))
    return filas, calc


def _montos(emp, req, calc, presupuesto):
    filas = []
    for k, nombre, tiene in (("capital_trabajo", "Capital de trabajo", calc["capital_trabajo"]),
                             ("patrimonio", "Patrimonio", emp["financiero"].get("patrimonio"))):
        valor, pct = req.get(k), req.get(k + "_pct")
        if valor is None and pct is None:
            continue
        if valor is None:
            if not presupuesto:
                filas.append(_fila("Financiero", nombre, None, tiene, VERIFICAR,
                                   f"Pide {pct:g}% del presupuesto, pero falta el presupuesto.", "pesos"))
                continue
            valor = presupuesto * pct / 100
        nota = f"{pct:g}% del presupuesto. " if req.get(k) is None else ""
        if tiene is None:
            filas.append(_fila("Financiero", nombre, valor, None, VERIFICAR, nota + "Falta el dato de la empresa.", "pesos"))
        elif tiene >= valor:
            filas.append(_fila("Financiero", nombre, valor, tiene, CUMPLE, nota, "pesos"))
        else:
            filas.append(_fila("Financiero", nombre, valor, tiene, NO,
                               nota + f"Faltan ${valor - tiene:,.0f}".replace(",", "."), "pesos"))
    return filas


def mejor_combinacion(contratos, codigos, largo, conjunto, minimo_uno, n_min, n_max):
    """Elige los contratos de mayor valor que cumplen todas las condiciones a la vez.

    Exacto: best[(cantidad, condiciones cubiertas)] = (valor, contratos).
    """
    claves = sorted({c[:largo] for c in codigos}) if conjunto else []
    bit_uno = 1 << len(claves)
    meta = (bit_uno - 1) | (bit_uno if minimo_uno else 0)
    best = {(0, 0): (0.0, ())}
    for c in contratos:
        v = valor_propio(c)
        propios = {x[:largo] for x in c["codigos"]}
        m = sum(1 << i for i, k in enumerate(claves) if k in propios)
        if minimo_uno and v >= minimo_uno - 1e-9:
            m |= bit_uno
        for (n, mask), (s, sel) in list(best.items()):
            if n < n_max:
                clave, nuevo = (n + 1, mask | m), s + v
                if clave not in best or best[clave][0] < nuevo:
                    best[clave] = (nuevo, sel + (c,))
    posibles = [x for (n, mask), x in best.items() if n >= n_min and mask == meta]
    return max(posibles, key=lambda x: x[0]) if posibles else None


def _exigido_smmlv(req, clave, presupuesto, smmlv):
    """Lleva a SMMLV lo que pide el pliego en SMMLV, en pesos o como % del presupuesto.

    Devuelve (valor, origen). Si hay requisito pero falta un dato para convertirlo, valor es None.
    """
    if req.get(clave + "_smmlv") is not None:
        return req[clave + "_smmlv"], ""
    pesos, pct = req.get(clave + "_pesos"), req.get(clave + "_pct")
    if pesos is not None:
        return (pesos / smmlv if smmlv else None), "Valor fijo en pesos. "
    if pct is not None:
        return (presupuesto * pct / 100 / smmlv if presupuesto and smmlv else None), f"{_coma(f'{pct:g}')}% del presupuesto. "
    return None, None


def _experiencia(emp, req, presupuesto, smmlv):
    minimo, origen = _exigido_smmlv(req, "exp", presupuesto, smmlv)
    minimo_uno, origen_uno = _exigido_smmlv(req, "exp_un_contrato", presupuesto, smmlv)
    n_max, n_min = req.get("exp_max_contratos"), req.get("exp_min_contratos")
    crudos = req.get("exp_codigos") or []
    if all(x is None for x in (origen, origen_uno, n_max, n_min)) and not crudos:
        return [], []
    codigos = [normalizar(c) for c in crudos]
    if None in codigos:
        malos = ", ".join(str(c) for c, n in zip(crudos, codigos) if n is None)
        return [_fila("Experiencia", "Códigos UNSPSC", None, None, VERIFICAR, f"Códigos no válidos: {malos}")], []
    largo = LARGO[req.get("exp_nivel") or "clase"]
    modo = req.get("exp_modo") or "alguno"
    claves = {c[:largo] for c in codigos}
    usables, incompletos = [], []
    for c in emp["contratos"]:
        propios = {x[:largo] for x in c["codigos"]}
        if claves and not (claves <= propios if modo == "todos" else claves & propios):
            continue
        (incompletos if valor_propio(c) is None else usables).append(c)
    filas = []
    aviso = f" {len(incompletos)} contrato(s) sin valor o participación no se sumaron." if incompletos else ""

    def peor():  # si hay contratos con datos faltantes no se puede afirmar que no cumple
        return VERIFICAR if incompletos else NO

    n_min, tope = int(n_min or 1), min(int(n_max or len(usables)), len(usables))
    if codigos or req.get("exp_min_contratos"):
        texto = {"alguno": "con al menos uno de los códigos", "todos": "con todos los códigos en cada contrato",
                 "conjunto": "con al menos uno de los códigos"}[modo] if codigos else "registrados"
        filas.append(_fila("Experiencia", f"Contratos {texto}", f">= {n_min}", len(usables),
                           CUMPLE if len(usables) >= n_min else peor(), aviso.strip()))
    if n_max and n_min > n_max:
        filas.append(_fila("Experiencia", "Número de contratos", None, None, VERIFICAR,
                           "El mínimo de contratos es mayor que el máximo: revisa el pliego."))
        return filas, []
    if modo == "conjunto" and codigos:
        hay = {x[:largo] for c in usables for x in c["codigos"]}
        faltan = sorted(claves - hay)
        filas.append(_fila("Experiencia", "Cubrir todos los códigos entre los contratos", len(claves),
                           len(claves) - len(faltan), peor() if faltan else CUMPLE,
                           "Sin experiencia en: " + ", ".join(faltan) if faltan else ""))
    for falta, nombre in ((origen is not None and minimo is None, "Suma de los contratos"),
                          (origen_uno is not None and minimo_uno is None, "Un solo contrato de al menos")):
        if falta:
            filas.append(_fila("Experiencia", nombre, None, None, VERIFICAR,
                               "Falta el presupuesto o el SMMLV para calcular lo exigido.", "smmlv"))
    if minimo_uno is not None:
        mayor = max((valor_propio(c) for c in usables), default=0)
        filas.append(_fila("Experiencia", "Un solo contrato de al menos", minimo_uno, mayor,
                           CUMPLE if mayor >= minimo_uno - 1e-9 else peor(),
                           origen_uno + ("" if mayor >= minimo_uno - 1e-9 else f"Faltan {_coma(f'{minimo_uno - mayor:.2f}')} SMMLV.") + aviso, "smmlv"))
    mejor = mejor_combinacion(usables, codigos, largo, modo == "conjunto" and bool(codigos), minimo_uno, n_min, tope)
    if mejor is None:  # se informa igual la mejor suma posible, sin las demás condiciones
        total, elegidos = mejor_combinacion(usables, [], largo, False, None, 1, tope) or (0, ())
    else:
        total, elegidos = mejor
    if minimo is not None:
        ok = total >= minimo - 1e-9
        filas.append(_fila("Experiencia", f"Suma de los contratos (máx. {int(n_max)})" if n_max else "Suma de los contratos",
                           minimo, total, CUMPLE if ok else peor(),
                           origen + ("" if ok else f"Faltan {_coma(f'{minimo - total:.2f}')} SMMLV.") + aviso, "smmlv"))
    if mejor is None and all(f["estado"] == CUMPLE for f in filas):
        filas.append(_fila("Experiencia", "Condiciones al mismo tiempo", None, None, peor(),
                           f"Ninguna combinación de hasta {tope} contratos cumple todo a la vez."))
    if any(c["consorcio"] for c in elegidos):
        filas[-1]["detalle"] += " Incluye un consorcio/UT: se contó solo tu participación."
    return filas, [{"consecutivo": c["consecutivo"], "contratante": c["contratante"],
                    "valor": valor_propio(c), "pesos": c.get("valor_pesos"), "anio": c.get("anio")} for c in elegidos]


def _alertas(emp, presupuesto, smmlv, cierre):
    filas, lim = [], emp.get("limite_representante_smmlv")
    if lim and presupuesto and smmlv and presupuesto / smmlv > lim:
        filas.append(_fila("Jurídico", "Facultades del representante legal", lim, presupuesto / smmlv, VERIFICAR,
                           "El valor supera el límite que fija el RUP: se necesita autorización del órgano competente.", "smmlv"))
    if emp.get("fecha_certificado") and cierre:
        dias = (date.fromisoformat(cierre[:10]) - date.fromisoformat(emp["fecha_certificado"])).days
        if dias > 30:
            filas.append(_fila("Jurídico", "Fecha de expedición del RUP", "<= 30 días", dias, VERIFICAR,
                               "Al cierre tendrá más de 30 días. Muchos pliegos piden uno más reciente."))
    if not emp.get("en_firme"):
        filas.append(_fila("Jurídico", "RUP en firme", "Sí", "No consta", VERIFICAR))
    return filas


def evaluar(emp, req, proceso, smmlv):
    presupuesto = req.get("presupuesto") or proceso.get("precio_base")
    filas, calc = _indicadores(emp, req)
    filas += _montos(emp, req, calc, presupuesto)
    exp, elegidos = _experiencia(emp, req, presupuesto, smmlv)
    filas += exp
    for o in req.get("otros") or []:
        if (o.get("texto") or "").strip():
            e = o.get("estado") if o.get("estado") in (CUMPLE, NO) else VERIFICAR
            filas.append(_fila("Otros", o["texto"].strip(), None, None, e, "Marcado por ti."))
    if not filas:
        return {"resultado": "sin_requisitos", "filas": [], "contratos": []}
    filas += _alertas(emp, presupuesto, smmlv, proceso.get("cierre"))
    estados = {f["estado"] for f in filas}
    if NO in estados:
        r = NO
    elif VERIFICAR in estados:
        r = VERIFICAR
    else:
        r = CUMPLE if req.get("completo") else "parcial"
    return {"resultado": r, "filas": filas, "contratos": elegidos}

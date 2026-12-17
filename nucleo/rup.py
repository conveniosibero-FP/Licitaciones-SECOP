"""Lee el certificado RUP (Cámara de Comercio) y lo convierte en datos verificables.

Nada se adivina: lo que no se encuentra queda en None y genera una advertencia.
"""
import hashlib
import io
import re

from pypdf import PdfReader

from .soporte import anio_coincidente

MESES = {m: i + 1 for i, m in enumerate(
    "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE".split())}
FILA_CODIGO = re.compile(r"\|\s*(\d\d)\s*\|\s*(\d\d)\s*\|\s*(\d\d)\s*\|\s*(\d\d)\s*\|")

FINANCIEROS = {
    "activo_corriente": r"ACTIVO CORRIENTE",
    "activo_total": r"ACTIVO TOTAL",
    "pasivo_corriente": r"PASIVO CORRIENTE",
    "pasivo_total": r"PASIVO TOTAL",
    "patrimonio": r"PATRIMONIO",
    "utilidad_operacional": r"UTILIDAD/P[EÉ]RDIDA OPERACIONAL",
    "gastos_intereses": r"GASTOS DE INTERESES",
}
INDICADORES = {
    "liquidez": r"[IÍ]NDICE DE LIQUIDEZ",
    "endeudamiento": r"[IÍ]NDICE DE ENDEUDAMIENTO",
    "cobertura_intereses": r"RAZ[OÓ]N DE COR?BERTURA DE INTERESES",
    "rentabilidad_patrimonio": r"RENTABILIDAD DEL PATRIMONIO",
    "rentabilidad_activo": r"RENTABILIDAD DEL ACTIVO",
}


class RupInvalido(ValueError):
    pass


def numero(texto):
    """'1.186,21' -> 1186.21 (formato colombiano)."""
    return float(texto.replace(".", "").replace(",", "."))


def _limpio(texto):
    return re.sub(r"\s+", " ", texto).strip()


def texto_pdf(contenido):
    try:
        paginas = [p.extract_text() or "" for p in PdfReader(io.BytesIO(contenido)).pages]
    except Exception as e:
        raise RupInvalido(f"No se pudo abrir el PDF: {e}") from e
    return "\n".join(paginas)


def _sin_encabezados(texto):
    """Quita el encabezado que se repite en cada hoja y que parte tablas y contratos."""
    return re.sub(
        r"C[AÁ]MARA DE COMERCIO DE [^\n]*\n\s*SEDE VIRTUAL.*?P[AÁ]GINA:\s*\d+ DE \d+\s*\n[ *]*\n",
        "\n", texto, flags=re.S)


def _valor(etiqueta, texto):
    m = re.search(rf"^\s*{etiqueta}:\s*\$?\s*([^\n]*)", texto, re.M)
    if not m:
        return None
    v = m.group(1).strip()
    return numero(v) if re.fullmatch(r"-?[\d.]+(,\d+)?", v) else None


def _codigos(texto):
    vistos = []
    for partes in FILA_CODIGO.findall(texto):
        c = "".join(partes)
        if c not in vistos:
            vistos.append(c)
    return vistos


def id_contrato(contratante, valor, codigos):
    base = f"{contratante}|{valor}|{','.join(sorted(codigos))}"
    return hashlib.sha1(base.encode()).hexdigest()[:12]


def _contratos(texto, avisos):
    bloque = re.search(
        r"CONTRATOS EJECUTADOS EL PROPONENTE REPORT[OÓ]:(.*?)"
        r"(?:ESTA INFORMACI[OÓ]N FUE OBJETO|LA ANTERIOR INFORMACI[OÓ]N|\Z)", texto, re.S)
    if not bloque:
        avisos.append("No se encontró la sección de experiencia.")
        return []
    partes = re.split(r"NUMERO CONSECUTIVO DEL REPORTE DEL CONTRATO EJECUTADO:\s*(\d+)", bloque.group(1))
    salida = []
    for n, cuerpo in zip(partes[1::2], partes[2::2]):
        def campo(patron):
            m = re.search(patron, cuerpo, re.S)
            return _limpio(m.group(1)) if m else None
        contratista = campo(r"NOMBRE\s+DEL\s+CONTRATISTA:(.*?)NOMBRE\s+DEL\s+CONTRATANTE:")
        contratante = campo(r"NOMBRE\s+DEL\s+CONTRATANTE:(.*?)VALOR\s+DEL\s+CONTRATO")
        valor = campo(r"EXPRESADO\s+EN\s+SMMLV:\s*([\d.,]+)")
        particip = campo(r"UNIONES\s+TEMPORALES:\s*([\d.,]+)\s*%")
        valor = numero(valor) if valor else None
        codigos = _codigos(cuerpo)
        plural = bool(re.search(r"CONSORCIO,\s+UNI[OÓ]N\s+TEMPORAL", cuerpo))
        if not contratante or valor is None or not codigos:
            avisos.append(f"Contrato {n}: faltan datos; revísalo contra el PDF.")
        if plural and not particip:
            avisos.append(f"Contrato {n}: es consorcio/UT pero no se leyó la participación.")
        salida.append({
            "id": id_contrato(contratante, valor, codigos), "consecutivo": int(n),
            "contratista": contratista, "contratante": contratante, "valor_smmlv": valor,
            "participacion": numero(particip) if particip else (None if plural else 100.0),
            "consorcio": plural, "codigos": codigos, "objeto": "",
            "valor_pesos": None, "anio": None,
        })
    numeros = [c["consecutivo"] for c in salida]
    if numeros != list(range(1, len(numeros) + 1)):
        avisos.append(f"La numeración de contratos no es continua: {numeros}.")
    return salida


def _pesos_reportados(texto, contratos):
    """Completa los pesos con los contratos que reportaron las entidades en el mismo RUP.

    Solo asigna cuando pesos / SMMLV del año da exactamente el valor certificado y no hay ambigüedad.
    """
    inicio = re.search(r"QUE HAN REPORTADO LAS ENTIDADES", re.sub(r"[ \t]+", " ", texto))
    if not inicio:
        return
    for parte in re.sub(r"[ \t]+", " ", texto)[inicio.end():].split("ENTIDAD CONTRATANTE:")[1:]:
        valor = re.search(r"PAGADO \(EN PESOS\): ([\d.,]+)", parte) or \
            re.search(r"VALOR DEL CONTRATO \(EN PESOS\): ([\d.,]+)", parte)
        fecha = re.search(r"FECHA INICIO: (\d{4})", parte)
        if not valor or not fecha:
            continue
        pesos = numero(valor[1])
        hallados = [(c, a) for c in contratos if (a := anio_coincidente(pesos, c, int(fecha[1])))]
        if len(hallados) == 1 and hallados[0][0]["valor_pesos"] is None:
            c, anio = hallados[0]
            c["valor_pesos"], c["anio"] = pesos, anio
            num = re.search(r"NUMERO DEL CONTRATO: ([^\n]+)", parte)
            if num:
                c["objeto"] = f"Contrato {num[1].strip()}"


def calculados(f):
    """Indicadores recalculados desde las cifras, para contrastar con los certificados."""
    def div(a, b):
        return None if f.get(a) is None or not f.get(b) else f[a] / f[b]
    ct = None
    if f.get("activo_corriente") is not None and f.get("pasivo_corriente") is not None:
        ct = f["activo_corriente"] - f["pasivo_corriente"]
    return {
        "liquidez": div("activo_corriente", "pasivo_corriente"),
        "endeudamiento": div("pasivo_total", "activo_total"),
        "cobertura_intereses": div("utilidad_operacional", "gastos_intereses"),
        "rentabilidad_patrimonio": div("utilidad_operacional", "patrimonio"),
        "rentabilidad_activo": div("utilidad_operacional", "activo_total"),
        "capital_trabajo": ct,
    }


def leer(contenido):
    original = texto_pdf(contenido)
    if not re.search(r"REGISTRO\s+[UÚ]NICO\s+DE\s+PROPONENTES", original):
        raise RupInvalido("El PDF no parece un certificado RUP con texto seleccionable "
                          "(puede ser un escaneo u otro documento).")
    avisos = []
    hojas = re.findall(r"P[AÁ]GINA:\s*(\d+) DE (\d+)", original)
    if hojas and {int(a) for a, _ in hojas} != set(range(1, int(hojas[0][1]) + 1)):
        avisos.append(f"Al certificado le faltan hojas: se leyeron {len(hojas)} de {hojas[0][1]}.")
    t = _sin_encabezados(original)

    def uno(patron, texto=t):
        m = re.search(patron, texto, re.S)
        return _limpio(m.group(1)) if m else None

    fecha = re.search(r"(\d{1,2}) DE ([A-Z]+) DE (\d{4})\s+HORA", original)
    corte = re.search(r"FECHA DE CORTE DE LA INFORMACI[OÓ]N FINANCIERA:\s*(\d\d)/(\d\d)/(\d{4})", t)
    limite = re.search(r"CAPACIDAD\s+DE\s+CONTRATACI[OÓ]N\s+ES\s+POR\s+([\d.]+)\s+S[LM]+V", t)
    clasif = re.search(r"TERCER NIVEL \(CLASE\).*?(?=CERTIFICA:)", t, re.S)

    emp = {
        "nombre": uno(r"QUE:\s*(.*?)\s*NIT:"),
        "nit": uno(r"NIT:\s*([\d ]+)"),
        "tamano": uno(r"SE CLASIFIC[OÓ] COMO:\s*(.*?)\s*CERTIFICA:"),
        "fecha_certificado": f"{fecha[3]}-{MESES[fecha[2]]:02d}-{int(fecha[1]):02d}"
                             if fecha and fecha[2] in MESES else None,
        "fecha_corte": f"{corte[3]}-{corte[2]}-{corte[1]}" if corte else None,
        "en_firme": bool(re.search(r"YA SE ENCUENTRA EN FIRME", t)),
        "limite_representante_smmlv": numero(limite[1]) if limite else None,
        "financiero": {k: _valor(p, t) for k, p in FINANCIEROS.items()},
        "indicadores": {k: _valor(p, t) for k, p in INDICADORES.items()},
        "codigos": _codigos(clasif.group(0)) if clasif else [],
        "contratos": _contratos(t, avisos),
    }
    _pesos_reportados(t, emp["contratos"])
    for k in ("nombre", "nit", "fecha_certificado", "fecha_corte"):
        if not emp[k]:
            avisos.append(f"No se encontró: {k.replace('_', ' ')}.")
    for grupo in ("financiero", "indicadores"):
        for k, v in emp[grupo].items():
            if v is None:
                avisos.append(f"Sin valor numérico en el RUP: {k.replace('_', ' ')}.")
    f = emp["financiero"]
    if None not in (f["activo_total"], f["pasivo_total"], f["patrimonio"]) and \
            abs(f["activo_total"] - f["pasivo_total"] - f["patrimonio"]) > 1:
        avisos.append("Activo total no es igual a pasivo más patrimonio.")
    calc = calculados(f)
    for k, v in emp["indicadores"].items():
        if v is not None and calc[k] is not None and abs(v - calc[k]) >= 0.0101:
            avisos.append(f"{k.replace('_', ' ')}: el RUP dice {v} y el cálculo da {calc[k]:.4f}.")
    if not emp["codigos"]:
        avisos.append("No se leyeron códigos UNSPSC.")
    if not emp["en_firme"]:
        avisos.append("El certificado no indica que la información esté en firme.")
    emp["avisos"] = avisos
    return emp

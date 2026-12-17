"""Lee el valor en pesos de un soporte y lo contrasta con los SMMLV del RUP.

Todo ocurre en este equipo: texto del PDF y, si es un escaneo, el OCR incluido en Windows.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

from pypdf import PdfReader

# Salario mínimo mensual de cada año, en pesos.
SMMLV = {2000: 260100, 2001: 286000, 2002: 309000, 2003: 332000, 2004: 358000, 2005: 381500, 2006: 408000,
         2007: 433700, 2008: 461500, 2009: 496900, 2010: 515000, 2011: 535600, 2012: 566700, 2013: 589500,
         2014: 616000, 2015: 644350, 2016: 689455, 2017: 737717, 2018: 781242, 2019: 828116, 2020: 877803,
         2021: 908526, 2022: 1000000, 2023: 1160000, 2024: 1300000, 2025: 1423500, 2026: 1750905}

MONTO = re.compile(r"(?<![\d.,])(\$?)\s*(\d{1,3}(?:\s?[.,'’]\s?\d{3}){2,})(?:\s?[.,]\s?(\d{1,2}))?(?![\d]|[.,]\d)")
IDENTIFICACION = re.compile(r"(C\.?\s?C\.?|NIT|c[eé]dula|identificad[oa]|ciudadan[ií]a|tarjeta|tel[eé]fono)[^$\n]{0,30}$", re.I)
VALOR_FINAL = re.compile(r"valor\s+(total|final|ejecutado|pagado|liquidado|definitivo)|total\s+(ejecutado|pagado)|valor\s+del\s+(contrato|convenio)", re.I)

_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$metodos = [System.WindowsRuntimeSystemExtensions].GetMethods()
$conRes = $metodos | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$sinRes = $metodos | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Esperar-Valor($op, $tipo) { $t = $conRes.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(); $t.Result }
function Esperar-Fin($op) { $sinRes.Invoke($null, @($op)).Wait() }
$motor = $null
foreach ($l in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) { if ($l.LanguageTag -like 'es*') { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($l); break } }
if (-not $motor) { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
function Leer-Imagen($flujo) {
  $dec = Esperar-Valor ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($flujo)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp = Esperar-Valor ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $res = Esperar-Valor ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  foreach ($linea in $res.Lines) { [Console]::Out.WriteLine($linea.Text) }
}
$archivo = Esperar-Valor ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:SOPORTE_RUTA)) ([Windows.Storage.StorageFile])
if ($env:SOPORTE_RUTA -like '*.pdf') {
  $pdf = Esperar-Valor ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($archivo)) ([Windows.Data.Pdf.PdfDocument])
  for ($i = 0; $i -lt [Math]::Min($pdf.PageCount, 20); $i++) {
    $pag = $pdf.GetPage($i)
    $op = New-Object Windows.Data.Pdf.PdfPageRenderOptions
    $op.DestinationWidth = 2200
    $mem = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    Esperar-Fin ($pag.RenderToStreamAsync($mem, $op))
    Leer-Imagen $mem
  }
} else {
  $f = Esperar-Valor ($archivo.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  Leer-Imagen $f
}
"""


class LecturaFallida(RuntimeError):
    pass


def _ocr(ruta):
    if sys.platform != "win32":
        raise LecturaFallida("El soporte es una imagen y el OCR solo está disponible en Windows.")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _OCR],
                           env={**os.environ, "SOPORTE_RUTA": str(Path(ruta).resolve())}, capture_output=True,
                           timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise LecturaFallida("No se pudo leer el escaneo. Escribe el valor a mano.") from e
    if r.returncode or not r.stdout.strip():
        print("OCR:", r.stderr.decode("utf-8", "replace")[:800], file=sys.stderr)
        raise LecturaFallida("No se pudo leer texto en el escaneo. Escribe el valor a mano.")
    return r.stdout.decode("utf-8", "replace")


def texto(ruta):
    """Devuelve (texto, usó_ocr)."""
    if Path(ruta).suffix.lower() == ".pdf":
        try:
            paginas = [p.extract_text() or "" for p in PdfReader(str(ruta)).pages]
        except Exception as e:
            raise LecturaFallida("El PDF está dañado o protegido. Escribe el valor a mano.") from e
        # Si alguna hoja casi no tiene texto es un escaneo, y el valor puede estar en ella.
        if paginas and all(len(p.strip()) >= 80 for p in paginas):
            return "\n".join(paginas), False
        try:
            return "\n".join(paginas) + "\n" + _ocr(ruta), True
        except LecturaFallida:
            if any(len(p.strip()) >= 80 for p in paginas):
                return "\n".join(paginas), False
            raise
    return _ocr(ruta), True


def anio_coincidente(pesos, contrato, desde=2000):
    """Año cuyo SMMLV convierte los pesos en el valor que certifica el RUP, o None."""
    rup, part = contrato.get("valor_smmlv"), contrato.get("participacion")
    if not rup or not pesos:
        return None
    metas = [rup] + ([rup * 100 / part] if part and part < 100 else [])
    for anio, s in SMMLV.items():
        if anio >= desde and any(abs(pesos / s - m) <= 0.0101 for m in metas):
            return anio
    return None


def montos(t):
    """Valores en pesos desde un millón, sin cédulas, NIT ni teléfonos."""
    salida = {}
    for m in MONTO.finditer(t):
        antes = t[max(0, m.start() - 60):m.start()]
        despues = t[m.end():m.end() + 4]
        if not m[1] and (IDENTIFICACION.search(antes) or re.match(r"\s?-\s?\d", despues)):
            continue
        pesos = int(re.sub(r"\D", "", m[2])) + (int(m[3].ljust(2, "0")) / 100 if m[3] else 0)
        if pesos < 1_000_000:
            continue
        contexto = re.sub(r"\s+", " ", t[max(0, m.start() - 70):m.end() + 20]).strip()
        previo = salida.get(pesos)
        puntos = (2 if VALOR_FINAL.search(antes) else 0) + (1 if m[1] else 0)
        if not previo or puntos > previo["puntos"]:
            salida[pesos] = {"pesos": pesos, "contexto": contexto, "puntos": puntos}
    return list(salida.values())


def leer(ruta, contrato):
    t, ocr = texto(ruta)
    candidatos = montos(t)
    for c in candidatos:
        c["anio"] = anio_coincidente(c["pesos"], contrato)
    candidatos.sort(key=lambda c: (c["anio"] is None, -c["puntos"], -c["pesos"]))
    return {"ocr": ocr, "candidatos": [{k: c[k] for k in ("pesos", "anio", "contexto")} for c in candidatos[:6]]}

"""
Extractor especializado para HDI Seguros (autos) — FASE 1 de 3.

Campos de esta fase: documento, desde, hasta, nombre_cliente y rfc.

La carátula es una tabla "Datos generales" (el rótulo vertical sale como texto
invertido: "selareneg sotad") y el texto de pdfplumber la entrega en este orden:

    PÓLIZA DE SEGURO
    Ramo: VEHÍCULOS RESIDENTES HDI Autos y Pick Ups
    <párrafo "HDI SEGUROS, S.A. DE C.V., que en lo sucesivo...">  (4-5 líneas)
    NOMBRE O RAZÓN SOCIAL          <- sin etiqueta, 1-2 líneas
    RFC: XXXX000000XXX
    <dirección> ... Tel: ...
    Vigencia: Desde las 12:00 hrs. del DD/MM/AAAA Hasta las 12:00 hrs. del DD/MM/AAAA
    ...
    Póliza: 13-182312-1            <- "Póliza Anterior :..." es otro campo

El nombre no tiene etiqueta: es el bloque justo antes de "RFC:", que se acota
hacia atrás hasta topar con el párrafo introductorio.
"""
from __future__ import annotations
import re

from .figuras_juridicas import es_persona_moral_por_nombre, normalizar_siglas_razon_social

_MESES = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")

# Producto impreso tras "Ramo: VEHÍCULOS RESIDENTES" → subramo del catálogo. Se compara
# por prefijo; un producto sin respaldo en PDFs reales devuelve None (se rechaza).
_PRODUCTO_A_SUBRAMO = [
    ("HDI AUTOS", "Automóviles"),
    ("AUTOS", "Automóviles"),
    ("CAMIONES", "Camiones"),
]

_RE_FIRMA = re.compile(r"HDI\s+SEGUROS,?\s+S\.?\s?A\.?\s+DE\s+C\.?\s?V", re.IGNORECASE)
_RE_RFC_LINEA = re.compile(r"^RFC:", re.IGNORECASE)
# Líneas del párrafo introductorio (el nombre empieza después de la última).
_RE_INTRO = re.compile(
    r"HDI\s+SEGUROS|conformidad|continuaci[oó]n|responsabilidad\s+m[aá]xima|l[ií]mite\s+de|P[ÓO]LIZA\s+DE\s+SEGURO|^Ramo:",
    re.IGNORECASE,
)
_RE_FECHA = r"(\d{2})/(\d{2})/(\d{4})"
_RE_VIGENCIA = re.compile(
    rf"Desde\s+las\s+\d{{1,2}}:\d{{2}}\s*hrs\.?\s*del\s+{_RE_FECHA}\s+Hasta\s+las\s+\d{{1,2}}:\d{{2}}\s*hrs\.?\s*del\s+{_RE_FECHA}",
    re.IGNORECASE,
)


def es_poliza_auto_hdi(texto: str) -> bool:
    return bool(_RE_FIRMA.search(texto)) and bool(re.search(r"Ramo:\s*VEH[ÍI]CULOS", texto, re.IGNORECASE))


def _lineas(texto: str) -> list[str]:
    return [l.strip() for l in texto.split("\n")]


def extraer_numero_poliza(texto: str) -> str | None:
    # "Póliza:" pegado al número; "Póliza Anterior :" y "Derecho de Póliza" no coinciden.
    m = re.search(r"P[oó]liza:[ \t]*(\d+(?:-\d+)+)", texto)
    return m.group(1) if m else None


def extraer_vigencia(texto: str) -> dict[str, str]:
    """desde/hasta en el formato DD/MMM/AAAA de las otras aseguradoras (HDI imprime DD/MM/AAAA)."""
    m = _RE_VIGENCIA.search(texto)
    if not m:
        return {}
    d1, m1, a1, d2, m2, a2 = m.groups()
    if not all(1 <= int(x) <= 12 for x in (m1, m2)):
        return {}
    return {"desde": f"{d1}/{_MESES[int(m1) - 1]}/{a1}", "hasta": f"{d2}/{_MESES[int(m2) - 1]}/{a2}"}


def extraer_rfc(texto: str) -> str | None:
    m = re.search(r"RFC:[ \t]*([A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3})\b", texto)
    return m.group(1) if m else None


def extraer_nombre_cliente(texto: str) -> str | None:
    """Bloque (máx. 2 líneas) inmediatamente anterior a la línea 'RFC:'."""
    lineas = _lineas(texto)
    i = next((n for n, l in enumerate(lineas) if _RE_RFC_LINEA.match(l)), None)
    if i is None:
        return None
    nombre: list[str] = []
    for l in reversed(lineas[max(0, i - 2):i]):
        if not l or _RE_INTRO.search(l):
            break
        nombre.insert(0, l)
    limpio = re.sub(r"\s+", " ", " ".join(nombre)).strip()
    if limpio and es_persona_moral_por_nombre(limpio):
        limpio = normalizar_siglas_razon_social(limpio)
    return limpio or None


def detectar_subramo_por_titulo_hdi(texto: str) -> str | None:
    """Subramo según el producto del título 'Ramo: VEHÍCULOS RESIDENTES <producto>', o None."""
    m = re.search(r"Ramo:\s*VEH[ÍI]CULOS\s+RESIDENTES[ \t]+(.+)", texto, re.IGNORECASE)
    producto = m.group(1).strip().upper() if m else ""
    return next((sub for prefijo, sub in _PRODUCTO_A_SUBRAMO if producto.startswith(prefijo)), None)


def extraer(texto: str, pdf_bytes: bytes | None = None) -> dict[str, str]:
    """Punto de entrada del extractor especializado (nivel 1): solo los
    campos que logró encontrar; el resto queda para el motor de reglas."""
    if not es_poliza_auto_hdi(texto):
        return {}
    candidatos = {
        "documento": extraer_numero_poliza(texto),
        "rfc": extraer_rfc(texto),
        "nombre_cliente": extraer_nombre_cliente(texto),
        **extraer_vigencia(texto),
    }
    return {k: v for k, v in candidatos.items() if v}

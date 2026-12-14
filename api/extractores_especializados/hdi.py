"""
Extractor especializado para HDI Seguros (autos) — FASE 1 de 3.

Campos: documento, desde, hasta, nombre_cliente, rfc (fase 1) y direccion_completa,
cp, colonia y municipio (validados contra el catálogo de Correos de México), y
(fase 2) descripcion_veh, modelo, tipo_vehiculo, serie, motor y placas, y (fase 3)
forma_pago, moneda y las primas (prima_neta, descuento, recargos, derechos, iva,
prima_total, sub_total).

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

from .ana import _colonia_tras_numero, extraer_subtotal
from .catalogo_cp import _catalogo, _normalizar, colonia_al_final, validar_direccion_cp
from .gnp import _VALORES_PLACA_ESPECIALES, _formatear_placa, _validar_placa
from .figuras_juridicas import es_persona_moral_por_nombre, normalizar_siglas_razon_social

_MESES = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")

# Producto impreso tras "Ramo: VEHÍCULOS RESIDENTES" → subramo del catálogo. Se compara
# por prefijo; un producto sin respaldo en PDFs reales devuelve None (se rechaza).
_PRODUCTO_A_SUBRAMO = [
    ("HDI AUTOS", "Automóviles"),
    ("AUTOS", "Automóviles"),
    ("CAMIONES", "Camiones"),
]

# Pólizas de daños: "Tipo de Póliza:" → subramo (se busca por contenido, en orden).
_TIPO_DANOS = [
    ("RESPONSABILIDAD CIVIL PROFESIONAL", "Responsabilidad Civil Profesional"),
    ("RESPONSABILIDAD CIVIL", "Responsabilidad Civil"),
    ("EMPRESARIAL", "Empresariales"),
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
    return bool(_RE_FIRMA.search(texto)) and detectar_ramo_subramo_hdi(texto)[0] == "Vehículos"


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


def extraer_direccion(texto: str) -> str | None:
    """Líneas entre 'RFC:' y 'Vigencia:' (la dirección se parte en 1-2 líneas), unidas con espacio."""
    lineas = _lineas(texto)
    i = next((n for n, l in enumerate(lineas) if _RE_RFC_LINEA.match(l)), None)
    if i is None:
        return None
    bloque = []
    for l in lineas[i + 1:i + 5]:
        if re.match(r"Vigencia:", l, re.IGNORECASE):
            break
        bloque.append(l)
    return re.sub(r"\s+", " ", " ".join(bloque)).strip() or None


def _colonia_sin_letra_suelta(antes: str) -> str | None:
    """Respaldo sin catálogo: lo que sigue al último número ('No. Ext. 106 A RENACIMIENTO' →
    'RENACIMIENTO'); una letra suelta pegada al número es parte del número exterior/interior."""
    col = _colonia_tras_numero(antes)
    return re.sub(r"^(?:[A-Z]\s+)+(?=\S{2,})", "", col) if col else None


def extraer_colonia_municipio_cp(direccion: str | None) -> dict[str, str]:
    """cp, colonia y municipio de 'CALLE No. Ext. N [No. Int: X] COLONIA, C.P 00000 Tel: 000 MUNICIPIO, ESTADO'."""
    m = re.search(r"C\.?P\.?\s*(\d{5})", direccion or "")
    if not m:
        return {}
    cp = m.group(1)
    antes = direccion[: m.start()].rstrip(" ,")
    mun = re.search(r"Tel:\s*\d*\s*([^,]+)", direccion[m.end():])
    municipio = mun.group(1).strip() if mun and mun.group(1).strip() else None
    colonia = colonia_al_final(cp, antes)
    if colonia and _normalizar(antes[-len(colonia):]) == _normalizar(colonia):
        colonia = antes[-len(colonia):]  # escritura del PDF
    colonia = colonia or _colonia_sin_letra_suelta(antes)
    r = validar_direccion_cp(cp, colonia, municipio)
    entrada = _catalogo().get(cp)
    # El valor del PDF manda cuando coincide con Correos (se conserva su escritura); si el PDF no
    # trae colonia, se toma la primera del C.P. en Correos (shortcut: un C.P. con varias colonias es una suposición).
    if entrada and municipio and _normalizar(municipio) == _normalizar(entrada["municipio"]):
        r["municipio"] = municipio
    if entrada and not colonia and entrada["colonias"]:
        r["colonia"] = entrada["colonias"][0]
    return r


# Bloque del vehículo (fase 2): dos líneas "MARCA, MODELO AÑO Clave: X Puertas: N" y
# "versión: ... Transmisión: ..." (en camiones no hay Transmisión: la versión llega hasta "Placas:").
_RE_DESCRIPCION = re.compile(
    r"^(.+?Clave:[ \t]*\S+)(?:[ \t]+Puertas:[^\n]*)?\n(Versi[oó]n:[ \t]*.+?)(?=[ \t]*(?:Transmisi[oó]n:|Placas:)|$)",
    re.MULTILINE | re.IGNORECASE,
)


def extraer_descripcion_y_modelo(texto: str) -> dict[str, str]:
    """descripcion_veh = las dos líneas unidas; modelo = el año que precede a 'Clave:'."""
    m = _RE_DESCRIPCION.search(texto)
    if not m:
        return {}
    version = re.sub(r"^(Versi[oó]n:)\s*", r"\1 ", m.group(2).strip(), flags=re.IGNORECASE)
    anio = re.search(r"\b(\d{4})\s+Clave:", m.group(1))
    return {"descripcion_veh": f"{m.group(1).strip()} {version}", **({"modelo": anio.group(1)} if anio else {})}


def _valor_etiqueta(texto: str, etiqueta: str) -> str | None:
    """Valor tras 'Etiqueta:' en la misma línea (primera aparición). Vacío o seguido de otra
    etiqueta ('No Motor: Uso: ...') es sin dato; un 'SN' / 'S/N' impreso se conserva."""
    m = re.search(rf"{etiqueta}:[ \t]*(\S*)", texto)
    return m.group(1) if m and m.group(1) and not m.group(1).endswith(":") else None


def extraer_tipo_vehiculo(texto: str) -> str | None:
    m = re.search(r"Uso:[ \t]*(.+?)(?=[ \t]+Aire\s+Acondicionado:|$)", texto, re.MULTILINE)
    return m.group(1).strip() or None if m else None


def normalizar_placa(valor: str | None) -> str | None:
    """Mismo criterio que GNP/Quálitas: valores especiales ('S/N', 'PERMISO'...) en mayúsculas,
    placa con formato reconocido con guion, y cualquier otro valor tal cual venga en el PDF."""
    if not valor:
        return None
    if valor.lower() in _VALORES_PLACA_ESPECIALES:
        return valor.upper()
    limpia = re.sub(r"[^A-Z0-9]", "", valor.upper())
    return _formatear_placa(limpia) if _validar_placa(limpia) else valor


def extraer_datos_vehiculo(texto: str) -> dict[str, str | None]:
    return {
        **extraer_descripcion_y_modelo(texto),
        "tipo_vehiculo": extraer_tipo_vehiculo(texto),
        "serie": _valor_etiqueta(texto, "Serie"),
        "motor": _valor_etiqueta(texto, r"(?:No\.?|N[úu]m\.?\s+de)\s*Motor"),
        "placas": normalizar_placa(_valor_etiqueta(texto, "Placas")),
    }


# Tabla "datos pago" (fase 3). El texto trae los rótulos revueltos (pdfplumber mezcla los de
# dos renglones), así que no se leen: la fila de valores va siempre en el mismo orden, con 8 montos:
# Prima Neta, Descuento, Prima de Módulos, Recargo Pago Fraccionado, Reducción Autorizada,
# Derecho de Póliza, I.V.A., Total a pagar. La forma de pago es el renglón en mayúsculas encima.
_RE_MONTO = r"-?[\d,]+\.\d{2}"
_RE_FILA_PAGO = re.compile(rf"^{_RE_MONTO}(?:\s+{_RE_MONTO}){{7}}$")
_RE_ROTULO_PAGO = re.compile(r"Prima\s+Neta\s+Descuento", re.IGNORECASE)
_MONEDA_HDI = "Pesos"  # shortcut: ningún PDF de HDI trae la moneda; cambiar si aparece un dato que la determine.


def extraer_pago(texto: str) -> dict[str, str]:
    lineas = _lineas(texto)
    i = next((n for n, l in enumerate(lineas) if _RE_ROTULO_PAGO.search(l)), None)
    if i is None or i + 1 >= len(lineas) or not _RE_FILA_PAGO.match(lineas[i + 1]):
        return {}
    v = [m.replace(",", "") for m in re.findall(_RE_MONTO, lineas[i + 1])]
    forma = next((l for l in reversed(lineas[max(0, i - 2):i]) if re.fullmatch(r"[A-ZÁÉÍÓÚÑ ]{4,}", l)), None)
    # El descuento va impreso en negativo; se guarda como magnitud (Sub Total = Prima Neta - Descuento + ...).
    return {
        "prima_neta": v[0], "descuento": v[1].lstrip("-"), "recargos": v[3], "derechos": v[5],
        "iva": v[6], "prima_total": v[7], "sub_total": extraer_subtotal(v[7], v[6]),
        "forma_pago": forma.title() if forma else None, "moneda": _MONEDA_HDI,
    }


def extraer_agente(texto: str) -> dict[str, str]:
    """'Agente: 058444 JIRO Y ASOCIADOS AGENTE DE SEGUROS Y FIANZAS SA DE CV Tarifa: 1' → clave y nombre
    (la repetición del pie de página, partida en dos líneas, no trae 'Tarifa:' y no cuenta)."""
    m = re.search(r"Agente:[ \t]*(\d+)[ \t]+(.+?)[ \t]+Tarifa:", texto)
    return {"agente_clave": m.group(1), "agente_nombre": m.group(2)} if m else {}


def detectar_ramo_subramo_hdi(texto: str) -> tuple[str | None, str | None]:
    """(ramo, subramo) del catálogo según el encabezado de la póliza, o (None, None).
    Vehículos: 'Ramo: VEHÍCULOS RESIDENTES <producto>' o 'Ramo: CAMIONES'.
    Daños: 'Operación: Daños' + 'Tipo de Póliza: <tipo>'. Un producto sin respaldo en PDFs
    reales devuelve el ramo con subramo None (se rechaza y va al Entrenador)."""
    cabecera = texto[:600]  # "Ramo:" también aparece más adelante en pólizas de daños
    m = re.search(r"Ramo:[ \t]*(?:VEH[ÍI]CULOS[ \t]+RESIDENTES[ \t]+)?(.+)", cabecera, re.IGNORECASE)
    if m and re.search(r"Ramo:[ \t]*(?:VEH[ÍI]CULOS|CAMIONES)", cabecera, re.IGNORECASE):
        producto = m.group(1).strip().upper()
        return "Vehículos", next((sub for pref, sub in _PRODUCTO_A_SUBRAMO if producto.startswith(pref)), None)
    if re.search(r"Operaci[oó]n:[ \t]*Da[ñn]os", cabecera, re.IGNORECASE):
        tipo = re.search(r"Tipo\s+de\s+P[oó]liza:[ \t]*(.+)", texto, re.IGNORECASE)
        tipo = tipo.group(1).upper() if tipo else ""
        return "Daños", next((sub for clave, sub in _TIPO_DANOS if clave in tipo), None)
    return None, None


def detectar_subramo_por_titulo_hdi(texto: str) -> str | None:
    return detectar_ramo_subramo_hdi(texto)[1]


def extraer(texto: str, pdf_bytes: bytes | None = None) -> dict[str, str]:
    """Punto de entrada del extractor especializado (nivel 1): solo los
    campos que logró encontrar; el resto queda para el motor de reglas."""
    if not es_poliza_auto_hdi(texto):
        return {}
    direccion = extraer_direccion(texto)
    candidatos = {
        "direccion_completa": direccion,
        "documento": extraer_numero_poliza(texto),
        "rfc": extraer_rfc(texto),
        "nombre_cliente": extraer_nombre_cliente(texto),
        **extraer_vigencia(texto),
        **extraer_colonia_municipio_cp(direccion),
        **extraer_datos_vehiculo(texto),
        **extraer_pago(texto),
        **extraer_agente(texto),
    }
    return {k: v for k, v in candidatos.items() if v}

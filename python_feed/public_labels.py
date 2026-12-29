"""Public workshop labels. Private descriptions never belong in the static feed."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import urlsplit


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Include established workshop abbreviations and historic spellings. Unrecognized
# free text falls back to a general label. Never maintain a list of people's names.
_WORK = _words("""
    a absoluto arreglo banco bis blanco bucaro capilla champagne colmbario colum
    columbario columnas cornisa corte de doble dolble especial espejo fecha fechas
    florero indicado iniciales jardinera jardineras junquillo junquillos lap lapida
    losa marmol modelo nicho nichos numero panteon pata pequena pergamino pieza
    piezas placa porcelana portada ref reforama reforma reformas refrorma
    repeticion repisa reposicion rotulo s sin solera suyo tabica tablero tap tapa
    tapan tapanicho trabajo urna varios y
""")
_MATERIAL = _words("""
    a ab abs absoluto acabado b balmoral bc belgica bl blanco brillante brillo c
    cantos carrara champa champagne champaigne champaan champan claro cm columnas
    compac con crema de degro diseno doble existente fondo foto ganito graanito
    graito granito gris ibiza indicado it italia italiano labrador libre macael
    marfil marmol multicolor n negro no nrgro nubes ochavo oliva olivo pendiente
    pi piedra porcelana porrino precio puro quintana reforma regruesado rojo rosa
    ruivina s secos segun serrados sudafrica suya suyo t tezal tono uintana verde y
""")
_STATUS = _words("""
    albaran archivado cabecera cerrado con conciliable conciliado conflicto
    contabilizacion correcto corregidos corte curso de definitivo descripcion descargada
    diferenciada discrepancia documental documento en enlace entrega entregado
    errata estadillo excepcion falta fecha ficha historico identificable manual
    mes numero pdf pedido pendiente plantilla posterior pvp recuperado registro
    revisar revision sin trabajo validada validados verificado y
""")
_EXPENSE = _words("""
    abono accesorios agua bronce burofax clasificar completar compra consumibles correo coste
    de directo diseno disponible electricidad elemento estimado externo factura
    ferreteria funerarios gasto general herrajes internet mantenimiento maquinaria
    material media no pago pendiente piedra porcelana portes proveedor prorrateado
    real reparacion residuos servicio servicios simplificada sin stock taller
    terminado transportes vectorial verificado vincular y
""")
_MOVEMENT = _WORK | _words("""
    acuanta acuenta ajuste cuenta entraga entrega entregado material otro
    transferencia compra
""")
_MEASURE = _words("anotadas cm laterales verticales y")
_MOVEMENT_TYPES = frozenset({"TRABAJO ENTREGADO", "ENTREGA A CUENTA", "AJUSTE / OTRO", "GASTO"})
_WORK_FALLBACKS = {
    "reforma": "REFORMA", "tapanicho": "TAPANICHO", "lapida": "LÁPIDA",
    "columbario": "COLUMBARIO", "repisa": "REPISA", "placa": "PLACA",
    "jardinera": "JARDINERA", "losa": "LOSA",
}
_LABELS = {
    "model": (_WORK, "Sin modelo indicado"),
    "material": (_MATERIAL, "No indicado"),
    "materialNormalized": (_MATERIAL | _words("ref variedad sin especificar"), ""),
    "stepMeasures": (_MEASURE, ""),
    "status": (_STATUS, ""),
    "deliveryReviewStatus": (_STATUS, "Revisión manual"),
    "category": (_EXPENSE, "Sin clasificar"),
    "nature": (_EXPENSE, "Sin clasificar"),
}
_DATE = re.compile(r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4})")
_FORMATS = {
    "id": re.compile(r"[0-9]{4}|—|TEST"),
    "ref": re.compile(r"[0-9]{4}|—|REF [0-9]{4} · sin conciliar"),
    "month": re.compile(r"[0-9]{4}-[0-9]{2}"),
    "reference": re.compile(
        r"[0-9][0-9 /.-]*|[A-Z]{1,3}[/_-]?[0-9]+(?:/[0-9]+)?|"
        r"[A-Z]{2}[0-9][A-Z]{4}[0-9]{3}(?:[0-9]{4}|X{4})|"
        r"[A-Z][0-9]{2}[A-Z][0-9]+|[0-9]{4}[A-Z][0-9]+|TEST-[0-9]+"
    ),
    **{k: _DATE for k in (
        "date", "orderDate", "receiptDate", "deliveredDate",
        "deliveryDocumentDate", "invoiceDate", "sourceDate",
    )},
}
_SOURCE = {"source": "Proveedor/servicio (identidad reservada)", "emailEvidence": "Evidencia documental privada"}


def _terms(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(c for c in normalized if not unicodedata.combining(c))
    return re.findall(r"[^\W\d_]+", plain)


def public_text(row: dict) -> dict:
    """Filter only text, preserving numeric amounts, dimensions and accounting order."""
    out = dict(row)
    for field, value in row.items():
        if value is None or value == "":
            continue
        if field in _SOURCE:
            out[field] = _SOURCE[field]
        elif field in _FORMATS:
            if not _FORMATS[field].fullmatch(str(value)):
                if field == "id":
                    raise RuntimeError("Public feed privacy guard: invalid work ID")
                out[field] = "—" if field == "ref" else ""
        elif field in _LABELS:
            vocab, fallback = _LABELS[field]
            if not isinstance(value, str) or not set(_terms(value)) <= vocab:
                out[field] = fallback
        elif field == "type":
            out[field] = value if value in _MOVEMENT_TYPES else "AJUSTE / OTRO"
        elif field == "concept":
            tokens = _terms(value) if isinstance(value, str) else []
            if not isinstance(value, str) or not set(tokens) <= _MOVEMENT:
                prefix = tokens[0] if tokens else ""
                out[field] = _WORK_FALLBACKS.get(prefix, "—")
    return out


# Three retired Drive targets were unavailable both to the authorized account
# and anonymously. Match the exact destinations, never the order or its folder.
# Replacement links with a different ID remain eligible.
_RETIRED_TARGETS = frozenset({
    "ca5126156a3f249c6da9924cc4bad9f16718855926e57dba63c7e26a3416d2a8",
    "af395cc340d7c147c66f3cf01aedfe6bb8fdb7a69c956f17b693e68b95528c08",
    "6648c959036836daf9b37c2acb79930795c5dcbeb622f86f260233cf72ced66e",
})
_DRIVE_PATHS = {
    "drive.google.com": re.compile(r"/(?:file/d/([A-Za-z0-9_-]+)/view|drive/folders/([A-Za-z0-9_-]+))"),
    "docs.google.com": re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)/edit"),
}


def public_link(value: str) -> str:
    """Keep the original file ID, removing account and tracking parameters."""
    if value in ("", None):
        return ""
    if not isinstance(value, str):
        raise RuntimeError("Public feed privacy guard: invalid link type")
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        raise RuntimeError("Public feed privacy guard: invalid link") from None
    pattern = _DRIVE_PATHS.get(parts.netloc)
    match = pattern.fullmatch(parts.path) if pattern and parts.scheme == "https" else None
    if not match:
        raise RuntimeError("Public feed privacy guard: unexpected document destination")
    target = next(group for group in match.groups() if group)
    if hashlib.sha256(target.encode("ascii")).hexdigest() in _RETIRED_TARGETS:
        return ""
    return f"https://{parts.netloc}{parts.path}"

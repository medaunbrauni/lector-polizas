"""
Campos globales estándar para exportación a mesa de control (Sicas).
Se insertan en todos los subramos como base común de extracción.
"""
from sqlalchemy.orm import Session
from ..models.db_models import CampoGlobal, CampoDefinido, Subramo, Ramo, Compania


CAMPOS = [
    dict(nombre="entidad",           label="Entidad",              tipo="catalogo", orden=1,  requerido=True,
         descripcion="Auto-derivado del RFC: 13 chars → Persona Física · 12 chars → Persona Moral"),
    # "Cliente" (nombre_cliente, por subramo) ya cubre nombre completo o
    # razón social para ambos tipos de persona — no se agregan
    # apellido_paterno/apellido_materno/nombre/razon_social por separado.
    dict(nombre="rfc",               label="R.F.C.",               tipo="texto",    orden=6),
    dict(nombre="grupo",             label="Grupo",                tipo="texto",    orden=7,
         valor_fijo="General"),
    dict(nombre="tipo_documento",    label="Tipo Documento",       tipo="catalogo", orden=10,
         valor_fijo="Poliza", descripcion="Poliza | Fianza"),
    dict(nombre="documento",         label="Documento",            tipo="texto",    orden=11, requerido=True,
         descripcion="Número de póliza"),
    # "agente" (clave+nombre combinados) fue reemplazado por los campos
    # agente_clave/agente_nombre por subramo — ver CampoDefinido de GNP/Qualitas.
    dict(nombre="forma_pago",        label="Forma Pago",           tipo="catalogo", orden=13,
         descripcion="Según catálogo Sicas"),
    dict(nombre="moneda",            label="Moneda",               tipo="catalogo", orden=14,
         descripcion="Según catálogo Sicas"),
    dict(nombre="sub_ramo_sicas",    label="Sub Ramo",             tipo="catalogo", orden=15,
         descripcion="Según catálogo Sicas"),
    dict(nombre="renovacion",        label="Renovación",           tipo="numero",   orden=17,
         valor_fijo="0", descripcion="Número de renovaciones; 0 para pólizas nuevas"),
    dict(nombre="desde",             label="Desde",                tipo="fecha",    orden=19, requerido=True,
         descripcion="Inicio de vigencia  dd/mm/aaaa"),
    dict(nombre="hasta",             label="Hasta",                tipo="fecha",    orden=20, requerido=True,
         descripcion="Fin de vigencia  dd/mm/aaaa"),
    dict(nombre="estatus",           label="Estatus",              tipo="numero",   orden=21,
         valor_fijo="0", descripcion="0 = Vigente"),
    dict(nombre="prima_neta",        label="Prima Neta",           tipo="moneda",   orden=22, requerido=True),
    dict(nombre="descuento",         label="Descuento",            tipo="moneda",   orden=23),
    dict(nombre="recargos",          label="Recargos",             tipo="moneda",   orden=24),
    dict(nombre="derechos",          label="Derechos",             tipo="moneda",   orden=25),
    dict(nombre="sub_total",         label="Sub Total",            tipo="moneda",   orden=26,
         descripcion="Campo calculado: Prima Neta - Descuento + Recargos + Derechos (no se extrae del PDF)"),
    dict(nombre="iva",               label="IVA",                  tipo="moneda",   orden=27),
    dict(nombre="prima_total",       label="Prima Total",          tipo="moneda",   orden=28, requerido=True),
    dict(nombre="serie",             label="Serie",                tipo="texto",    orden=30, grupo="vehiculos"),
    dict(nombre="descripcion_veh",   label="Descripción",          tipo="texto",    orden=31, grupo="vehiculos"),
    dict(nombre="modelo",            label="Modelo",               tipo="numero",   orden=32, grupo="vehiculos",
         descripcion="Año del vehículo"),
    dict(nombre="motor",             label="Motor",                tipo="texto",    orden=33, grupo="vehiculos"),
    dict(nombre="placas",            label="Placas",               tipo="texto",    orden=34, grupo="vehiculos"),
]


def sembrar_campos_globales(db: Session) -> None:
    """Inserta o actualiza los campos globales estándar. Idempotente."""
    for datos in CAMPOS:
        existente = db.query(CampoGlobal).filter(CampoGlobal.nombre == datos["nombre"]).first()
        if existente:
            for k, v in datos.items():
                setattr(existente, k, v)
        else:
            db.add(CampoGlobal(**datos))
    db.commit()


def _sembrar_campos_compania(db: Session, compania: str, campos: tuple) -> None:
    """Da de alta (nombre, label, orden) en todos los subramos de la compañía que aún no los
    tengan: el extractor ya los entrega, pero sin el CampoDefinido no aparecen en el Entrenador."""
    subramos = (
        db.query(Subramo.id).join(Ramo, Ramo.id == Subramo.ramo_id).join(Compania, Compania.id == Ramo.compania_id)
        .filter(Compania.nombre == compania).all()
    )
    for (sid,) in subramos:
        tiene = {n for (n,) in db.query(CampoDefinido.nombre).filter(CampoDefinido.subramo_id == sid)}
        for nombre, label, orden in campos:
            if nombre not in tiene:
                db.add(CampoDefinido(subramo_id=sid, nombre=nombre, label=label, orden=orden))
    db.commit()


def sembrar_agente_ana(db: Session) -> None:
    """agente_clave/agente_nombre en los subramos de ANA Seguros. Idempotente."""
    _sembrar_campos_compania(db, "ANA Seguros", (("agente_clave", "Clave del Agente", 24), ("agente_nombre", "Nombre del Agente", 25)))


def sembrar_campos_hdi(db: Session) -> None:
    """direccion_completa y agente_clave/agente_nombre en los subramos de HDI Seguros. Idempotente."""
    _sembrar_campos_compania(db, "HDI Seguros", (("direccion_completa", "Dirección completa", 22),
                                          ("agente_clave", "Clave del Agente", 24), ("agente_nombre", "Nombre del Agente", 25)))

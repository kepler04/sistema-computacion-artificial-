"""Capa 5 · esquema de persistencia.

documentos   lo que entró por la ingesta (Capas 1-2) y lo que hizo la Capa 3
analisis     cada veredicto de la Capa 4, con su JSON completo y su model_version (un documento puede
             tener varios: reanálisis con otro modelo o calibración; los doc_score solo se comparan
             dentro de la misma model_version)
revisiones   el dictamen humano (la Capa 4 nunca cierra casos: final_decision = HUMANA)
auditoria    registro de solo-añadir con cada evento del documento
lecturas_texto  lo que se leyó de la boleta (OCR), sus cuentas y la consulta al emisor: ayuda al revisor, no veredicto
"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


# Estados del documento en la cola
EN_COLA, ANALIZANDO, ANALIZADO, ERROR = 'EN_COLA', 'ANALIZANDO', 'ANALIZADO', 'ERROR'
# Decisiones de la Capa 4 (contrato) y dictámenes humanos (Capa 6)
DECISIONES = ('REVISAR', 'SIN_EVIDENCIA', 'ERROR')
DICTAMENES = ('ALTERADO', 'SIN_ALTERACION', 'NO_CONCLUYENTE')
# Tickets de reclamo: estado y respuesta del revisor al cliente
TICKET_ABIERTO, TICKET_RESPONDIDO = 'ABIERTO', 'RESPONDIDO'
RESOLUCIONES = ('PROCEDE', 'NO_PROCEDE', 'FALTA_INFO')


class Documento(Base):
    __tablename__ = 'documentos'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)   # CP-2026-000417
    nombre_archivo: Mapped[str] = mapped_column(String(255))
    formato_original: Mapped[str] = mapped_column(String(10))          # jpeg | png | pdf | webp | ...
    tamano_original: Mapped[int] = mapped_column(Integer)
    sha256_original: Mapped[str] = mapped_column(String(64), index=True)   # hash de lo que se capturó (Capa 1)
    ruta_original: Mapped[str] = mapped_column(String(500))
    # lo que se envía a la Capa 4 (puede ser el mismo archivo si no hubo conversión)
    sha256_jpeg: Mapped[str | None] = mapped_column(String(64))
    ruta_jpeg: Mapped[str | None] = mapped_column(String(500))
    ancho: Mapped[int | None] = mapped_column(Integer)
    alto: Mapped[int | None] = mapped_column(Integer)
    preproceso: Mapped[dict | None] = mapped_column(JSON)              # qué hizo la Capa 3 (se declara a la Capa 4)
    opciones: Mapped[dict | None] = mapped_column(JSON)                # modo_contexto, alpha, fpr_objetivo
    origen: Mapped[str] = mapped_column(String(40), default='web')     # web | camara | api
    estado: Mapped[str] = mapped_column(String(20), default=EN_COLA, index=True)
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    ultimo_error: Mapped[dict | None] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)

    analisis: Mapped[list['Analisis']] = relationship(back_populates='documento', order_by='Analisis.id',
                                                      cascade='all, delete-orphan')
    revisiones: Mapped[list['Revision']] = relationship(back_populates='documento', order_by='Revision.id',
                                                        cascade='all, delete-orphan')
    texto: Mapped['LecturaTexto | None'] = relationship(back_populates='documento', uselist=False,
                                                    cascade='all, delete-orphan')


class Analisis(Base):
    __tablename__ = 'analisis'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey('documentos.id', ondelete='CASCADE'), index=True)
    model_version: Mapped[str | None] = mapped_column(String(200), index=True)
    decision: Mapped[str] = mapped_column(String(20), index=True)      # REVISAR | SIN_EVIDENCIA | ERROR
    doc_score: Mapped[float | None] = mapped_column(Float)
    umbral_aplicado: Mapped[float | None] = mapped_column(Float)
    captura_degradada: Mapped[bool | None] = mapped_column(Boolean)
    n_regiones: Mapped[int | None] = mapped_column(Integer)
    tiempo_ms: Mapped[int | None] = mapped_column(Integer)
    informe: Mapped[dict] = mapped_column(JSON)                        # JSON completo de la Capa 4, tal cual
    ruta_mascara: Mapped[str | None] = mapped_column(String(500))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    documento: Mapped[Documento] = relationship(back_populates='analisis')


class Revision(Base):
    __tablename__ = 'revisiones'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    documento_id: Mapped[int] = mapped_column(ForeignKey('documentos.id', ondelete='CASCADE'), index=True)
    analisis_id: Mapped[int | None] = mapped_column(ForeignKey('analisis.id', ondelete='SET NULL'))
    revisor: Mapped[str] = mapped_column(String(120))
    dictamen: Mapped[str] = mapped_column(String(20))                  # ALTERADO | SIN_ALTERACION | NO_CONCLUYENTE
    region_confirmada: Mapped[int | None] = mapped_column(Integer)     # índice (0 = principal) de la región que el revisor confirma
    comentario: Mapped[str | None] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    documento: Mapped[Documento] = relationship(back_populates='revisiones')


class Ticket(Base):
    """Reclamo de un cliente que llega con la foto de su boleta. El revisor no lo crea: entra por la API
    (POST /api/tickets, el canal del cliente). Su boleta se analiza como cualquier documento y el revisor responde."""
    __tablename__ = 'tickets'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    codigo: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)   # TK-2026-000012
    cliente_nombre: Mapped[str] = mapped_column(String(160))
    cliente_email: Mapped[str] = mapped_column(String(254))
    motivo: Mapped[str] = mapped_column(Text)
    canal: Mapped[str] = mapped_column(String(40), default='web')
    documento_id: Mapped[int] = mapped_column(ForeignKey('documentos.id', ondelete='CASCADE'), index=True)
    estado: Mapped[str] = mapped_column(String(20), default=TICKET_ABIERTO, index=True)
    resolucion: Mapped[str | None] = mapped_column(String(20))         # PROCEDE | NO_PROCEDE | FALTA_INFO
    respuesta: Mapped[str | None] = mapped_column(Text)                # texto enviado al cliente
    revisor: Mapped[str | None] = mapped_column(String(120))
    revision_id: Mapped[int | None] = mapped_column(ForeignKey('revisiones.id', ondelete='SET NULL'))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    respondido_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    documento: Mapped[Documento] = relationship()
    correos: Mapped[list['Correo']] = relationship(back_populates='ticket', order_by='Correo.id',
                                                   cascade='all, delete-orphan')


class Correo(Base):
    """Bandeja de salida. En la demo los correos son SIMULADOS: se guardan tal como saldrían y no se envían."""
    __tablename__ = 'correos'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey('tickets.id', ondelete='CASCADE'), index=True)
    para: Mapped[str] = mapped_column(String(254))
    asunto: Mapped[str] = mapped_column(String(255))
    cuerpo: Mapped[str] = mapped_column(Text)
    modo: Mapped[str] = mapped_column(String(20), default='SIMULADO')
    enviado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    ticket: Mapped[Ticket] = relationship(back_populates='correos')


class EventoAuditoria(Base):
    __tablename__ = 'auditoria'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    documento_id: Mapped[int | None] = mapped_column(ForeignKey('documentos.id', ondelete='SET NULL'), index=True)
    evento: Mapped[str] = mapped_column(String(40), index=True)
    detalle: Mapped[dict | None] = mapped_column(JSON)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)


LEYENDO, LISTA = 'LEYENDO', 'LISTA'


class LecturaTexto(Base):
    """Lectura automática de la boleta (Capa 6, lado servidor). Se hace una vez por documento, en segundo plano."""
    __tablename__ = 'lecturas_texto'

    documento_id: Mapped[int] = mapped_column(ForeignKey('documentos.id', ondelete='CASCADE'), primary_key=True)
    estado: Mapped[str] = mapped_column(String(12), default=LEYENDO)     # LEYENDO | LISTA | ERROR
    motor: Mapped[str | None] = mapped_column(String(60))
    lineas: Mapped[list | None] = mapped_column(JSON)        # [{texto, caja [x,y,w,h], conf}] en píxeles del JPEG analizado
    campos: Mapped[dict | None] = mapped_column(JSON)        # ruc, serie, fecha, items, gravada, igv, total (con su caja)
    cuentas: Mapped[list | None] = mapped_column(JSON)       # [{regla, ok, texto}]
    emisor: Mapped[dict | None] = mapped_column(JSON)        # consulta al emisor (SIMULADA en la demo)
    error: Mapped[str | None] = mapped_column(Text)
    segundos: Mapped[float | None] = mapped_column(Float)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    documento: Mapped[Documento] = relationship(back_populates='texto')

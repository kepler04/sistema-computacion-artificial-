"""API del sistema (capas 1-3 y 5) que consume la web del revisor (Capa 6).

POST /api/documentos                  subir un comprobante (Capas 1-3) -> queda EN_COLA para la Capa 4
GET  /api/documentos                  bandeja de revisión (filtros: estado, decision, revisado, q)
GET  /api/documentos/{id}             detalle: documento, análisis (JSON completo), revisiones
GET  /api/documentos/{id}/imagen      el JPEG que analizó la Capa 4 (las coordenadas de regions se refieren a él)
GET  /api/documentos/{id}/original    el archivo tal como se capturó
GET  /api/documentos/{id}/mascara     máscara PNG del último análisis (o ?analisis_id=)
GET  /api/documentos/{id}/vista/{t}   ayudas para verificar a mano: ela (nivel de error JPEG) o ruido (ruido local)
POST /api/documentos/{id}/reanalizar  vuelve a la cola, opcionalmente con otras opciones
POST /api/documentos/{id}/revision    dictamen humano
GET  /api/documentos/{id}/auditoria   eventos del documento
GET  /api/estadisticas                conteos para el tablero
GET  /api/calibracion                 umbral frente a los dictámenes humanos, por model_version (.csv: los datos)
GET  /api/salud                       backend + Capa 4 (/salud y /version)

Tickets de reclamo (el cliente reclama con su boleta; el revisor la verifica y responde):
POST /api/tickets                     entra un ticket con la boleta (canal del cliente; el revisor no los crea)
GET  /api/tickets                     pendientes (ABIERTO) o historial (RESPONDIDO), con su documento
GET  /api/tickets/{id}                ticket, documento y correos enviados
POST /api/tickets/{id}/responder      resolución + dictamen sobre la boleta + correo al cliente (simulado)
"""
import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import timezone

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from . import capa1_2_ingesta as c12
from . import capa3_preproceso as c3
from . import capa4_cliente
from . import capa5_persistencia as c5
from . import inspeccion, lectura_texto, verificacion
from .config import config
from .db import crear_tablas, get_db
from .models import (ANALIZANDO, DICTAMENES, EN_COLA, RESOLUCIONES, TICKET_ABIERTO, TICKET_RESPONDIDO, Analisis, Correo,
                     Documento, EventoAuditoria, Revision, Ticket, ahora)

log = logging.getLogger('sistema.api')

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(levelname)s %(message)s')


@asynccontextmanager
async def ciclo(app: FastAPI):
    crear_tablas()
    parar = None
    if config.worker_activo:
        from .worker import iniciar_hilo
        parar = iniciar_hilo()
    parar_lector = None
    if config.ocr_activo:
        from .lector import iniciar_hilo as iniciar_lector
        parar_lector = iniciar_lector()
    yield
    for p in (parar, parar_lector):
        if p:
            p.set()


app = FastAPI(title='Sistema de localización de alteraciones · capas 1-3, 5', version='1.0.0', lifespan=ciclo)
app.add_middleware(CORSMiddleware, allow_origins=config.cors_origenes, allow_methods=['*'], allow_headers=['*'])


# ---------------------------------------------------------------- serialización
def _iso(d):
    """Fecha en ISO con zona. Todo se guarda en UTC, pero SQLite devuelve la fecha sin zona y el navegador la leería
    como hora local (5 h de desfase en Lima): se marca explícitamente como UTC."""
    if not d:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


def resumen_analisis(a: Analisis | None) -> dict | None:
    if a is None:
        return None
    return {'id': a.id, 'decision': a.decision, 'doc_score': a.doc_score, 'umbral_aplicado': a.umbral_aplicado,
            'captura_degradada': a.captura_degradada, 'n_regiones': a.n_regiones, 'model_version': a.model_version,
            'tiempo_ms': a.tiempo_ms, 'tiene_mascara': bool(a.ruta_mascara), 'creado_en': _iso(a.creado_en)}


def resumen_revision(r: Revision | None) -> dict | None:
    if r is None:
        return None
    return {'id': r.id, 'analisis_id': r.analisis_id, 'revisor': r.revisor, 'dictamen': r.dictamen,
            'region_confirmada': r.region_confirmada, 'comentario': r.comentario, 'creado_en': _iso(r.creado_en)}


def resumen_documento(d: Documento) -> dict:
    ultimo = d.analisis[-1] if d.analisis else None
    return {
        'id': d.id, 'doc_id': d.doc_id, 'nombre_archivo': d.nombre_archivo, 'formato_original': d.formato_original,
        'tamano_original': d.tamano_original, 'sha256_original': d.sha256_original, 'sha256_jpeg': d.sha256_jpeg,
        'ancho': d.ancho, 'alto': d.alto, 'origen': d.origen, 'estado': d.estado, 'intentos': d.intentos,
        'ultimo_error': d.ultimo_error, 'opciones': d.opciones, 'preproceso': d.preproceso,
        'creado_en': _iso(d.creado_en), 'actualizado_en': _iso(d.actualizado_en),
        'ultimo_analisis': resumen_analisis(ultimo),
        'ultima_revision': resumen_revision(d.revisiones[-1] if d.revisiones else None),
    }


def _doc(db: Session, doc_id: int) -> Documento:
    d = db.get(Documento, doc_id, options=[selectinload(Documento.analisis), selectinload(Documento.revisiones)])
    if d is None:
        raise HTTPException(404, 'documento no encontrado')
    return d


# ---------------------------------------------------------------- Capas 1-3: subir
def ingresar(db: Session, datos: bytes, nombre: str | None, sha256_captura: str | None, origen: str,
             modo_contexto: str = 'rescore', alpha: float = 0.5) -> Documento:
    """Capas 1-3 para cualquier entrada (subida del revisor o boleta de un ticket): valida, preprocesa, guarda y
    deja el documento EN_COLA. No hace commit: quien llama decide qué más va en la misma transacción."""
    try:
        sha, formato = c12.validar(datos, sha256_captura)
    except c12.ErrorIngesta as e:
        c5.auditar(db, None, 'RECHAZADO_INGESTA', codigo=e.codigo, nombre=nombre)
        db.commit()
        raise HTTPException(400 if e.codigo != 'ARCHIVO_GRANDE' else 413, {'codigo': e.codigo, 'mensaje': str(e)})

    try:
        res = c3.preprocesar(datos, formato)
    except c3.ErrorPreproceso as e:
        c5.auditar(db, None, 'RECHAZADO_PREPROCESO', codigo=e.codigo, nombre=nombre, sha256=sha)
        db.commit()
        raise HTTPException(422, {'codigo': e.codigo, 'mensaje': str(e)})

    ruta_original = c12.guardar_original(datos, sha, formato)
    sha_jpeg = c12.sha256(res.jpeg)
    ruta_jpeg = ruta_original if res.jpeg is datos else c12.guardar(f'jpeg/{sha_jpeg[:2]}/{sha_jpeg}.jpg', res.jpeg)

    doc = Documento(
        nombre_archivo=(nombre or 'sin_nombre')[:255], formato_original=formato, tamano_original=len(datos),
        sha256_original=sha, ruta_original=ruta_original, sha256_jpeg=sha_jpeg, ruta_jpeg=ruta_jpeg,
        ancho=res.ancho, alto=res.alto, preproceso=res.preproceso, origen=origen[:40],
        opciones=capa4_cliente.normalizar_opciones({'modo_contexto': modo_contexto, 'alpha': alpha}), estado=EN_COLA,
    )
    db.add(doc)
    db.flush()
    c5.asignar_doc_id(doc)
    c5.auditar(db, doc.id, 'RECIBIDO', nombre=doc.nombre_archivo, formato=formato, bytes=len(datos), sha256=sha,
               hash_verificado_en_captura=bool(sha256_captura), origen=doc.origen)
    c5.auditar(db, doc.id, 'PREPROCESADO', **res.preproceso, sha256_jpeg=sha_jpeg)
    return doc


# def (no async): el preproceso es trabajo de CPU y así corre en el pool de hilos sin frenar las demás peticiones
@app.post('/api/documentos', status_code=201)
def subir(
    archivo: UploadFile = File(...),
    sha256_captura: str | None = Form(None, description='SHA-256 calculado en la captura (Capa 1)'),
    origen: str = Form('web'),
    modo_contexto: str = Form('rescore'),
    alpha: float = Form(0.5),
    db: Session = Depends(get_db),
):
    doc = ingresar(db, archivo.file.read(), archivo.filename, sha256_captura, origen, modo_contexto, alpha)
    db.commit()
    return resumen_documento(_doc(db, doc.id))


# ---------------------------------------------------------------- Capa 6: bandeja y detalle
@app.get('/api/documentos')
def listar(
    estado: str | None = None, decision: str | None = None, revisado: bool | None = None,
    q: str | None = None, limite: int = Query(100, le=500), desplazamiento: int = 0,
    db: Session = Depends(get_db),
):
    consulta = select(Documento).options(selectinload(Documento.analisis), selectinload(Documento.revisiones))
    if estado:
        consulta = consulta.where(Documento.estado == estado)
    if q:
        patron = f'%{q}%'
        consulta = consulta.where(or_(Documento.doc_id.ilike(patron), Documento.nombre_archivo.ilike(patron),
                                      Documento.sha256_original.ilike(patron)))
    docs = db.execute(consulta.order_by(Documento.id.desc())).scalars().all()
    filas = [resumen_documento(d) for d in docs]
    if decision:
        filas = [f for f in filas if (f['ultimo_analisis'] or {}).get('decision') == decision]
    if revisado is not None:
        filas = [f for f in filas if (f['ultima_revision'] is not None) == revisado]

    # orden de trabajo del revisor: REVISAR sin revisar primero (por doc_score), luego el resto por fecha
    def clave(f):
        a, rev = f['ultimo_analisis'] or {}, f['ultima_revision']
        prioridad = 0 if a.get('decision') == 'REVISAR' and rev is None else 1 if rev is None else 2
        return (prioridad, -(a.get('doc_score') or 0) if prioridad == 0 else 0, -f['id'])
    filas.sort(key=clave)
    return {'total': len(filas), 'documentos': filas[desplazamiento:desplazamiento + limite]}


@app.get('/api/documentos/{doc_id}')
def detalle(doc_id: int, db: Session = Depends(get_db)):
    d = _doc(db, doc_id)
    salida = resumen_documento(d)
    salida['analisis'] = [{**resumen_analisis(a), 'informe': a.informe} for a in d.analisis]
    salida['revisiones'] = [resumen_revision(r) for r in d.revisiones]
    img = _imagen_pil(d)
    salida['lectura'] = _lectura(d, img)
    salida['texto'] = _texto(d)
    salida['calidad_jpeg'] = verificacion.calidad_jpeg(img) if img is not None else None
    return salida


def _texto(d: Documento) -> dict:
    """Lo leído de la boleta (OCR), sus cuentas y la consulta al emisor. PENDIENTE mientras el lector no llega."""
    t = d.texto
    if t is None:
        return {'estado': 'PENDIENTE' if config.ocr_activo and lectura_texto.disponible() else 'NO_DISPONIBLE'}
    return {'estado': t.estado, 'motor': t.motor, 'campos': t.campos, 'cuentas': t.cuentas, 'emisor': t.emisor,
            'segundos': t.segundos, 'error': t.error, 'n_lineas': len(t.lineas or [])}


def _imagen_pil(d: Documento) -> Image.Image | None:
    ruta = os.path.join(config.almacen_dir, d.ruta_jpeg) if d.ruta_jpeg else None
    if not ruta or not os.path.exists(ruta):
        return None
    return Image.open(ruta)


def _lectura(d: Documento, img: Image.Image | None) -> list | None:
    """Lectura de las regiones del último análisis: ¿texto o papel en blanco?, ¿dónde?, ¿qué dato (si ya se leyó)?"""
    an = d.analisis[-1] if d.analisis else None
    regiones = (an.informe or {}).get('regions') if an else None
    if not regiones or img is None:
        return None
    campos = d.texto.campos if d.texto is not None and d.texto.estado == 'LISTA' else None
    try:
        return verificacion.lectura_regiones(img, regiones, campos)
    except Exception:                       # una ayuda que falla no debe tumbar el detalle
        log.exception('lectura de regiones de %s', d.doc_id)
        return None


def _archivo(rel: str | None, tipo: str):
    if not rel:
        raise HTTPException(404, 'archivo no disponible')
    ruta = os.path.join(config.almacen_dir, rel)
    if not os.path.exists(ruta):
        raise HTTPException(404, 'archivo no encontrado en el almacén')
    return FileResponse(ruta, media_type=tipo, headers={'Cache-Control': 'private, max-age=3600'})


@app.get('/api/documentos/{doc_id}/imagen')
def imagen(doc_id: int, db: Session = Depends(get_db)):
    return _archivo(_doc(db, doc_id).ruta_jpeg, 'image/jpeg')


def _inspeccion(d: Documento, mascara: bytes | None):
    if not d.ruta_jpeg or not d.sha256_jpeg:
        raise HTTPException(409, 'el documento todavía no tiene el JPEG que se envía a la Capa 4')
    try:
        datos = inspeccion.obtener(d.sha256_jpeg, d.ruta_jpeg, mascara)
    except inspeccion.InspeccionNoDisponible as e:
        raise HTTPException(503, str(e))
    base = f'/api/documentos/{d.id}/inspeccion/figura'
    return {**datos, 'figuras': {k: f'{base}/{v}' for k, v in datos['figuras'].items()}}


@app.get('/api/documentos/{doc_id}/inspeccion')
def ver_inspeccion(doc_id: int, db: Session = Depends(get_db)):
    """Niveles internos de FFDN (entradas, mosaicos, mapa, máscara, contexto, tiempos). No cambia el veredicto."""
    return _inspeccion(_doc(db, doc_id), None)


@app.post('/api/documentos/{doc_id}/inspeccion')
async def inspeccion_con_referencia(doc_id: int, mascara: UploadFile = File(...), db: Session = Depends(get_db)):
    """Lo mismo, comparado con una máscara de referencia (blanco = alterado): añade F1, IoU, precisión y recobrado."""
    datos = await mascara.read()
    if len(datos) > 20 * 2**20 or not (datos[:8] == b'\x89PNG\r\n\x1a\n' or datos[:2] == b'\xff\xd8'):
        raise HTTPException(400, 'la máscara debe ser un PNG o JPEG')
    d = _doc(db, doc_id)
    return await asyncio.to_thread(_inspeccion, d, datos)


@app.get('/api/documentos/{doc_id}/inspeccion/figura/{clave}/{nombre}')
def figura_inspeccion(doc_id: int, clave: str, nombre: str, db: Session = Depends(get_db)):
    d = _doc(db, doc_id)
    rel = inspeccion.ruta_figura(d.sha256_jpeg or '', clave, nombre)
    if rel is None:
        raise HTTPException(404, 'figura no encontrada')
    return _archivo(rel, 'image/jpeg' if nombre.endswith('.jpg') else 'image/png')


@app.get('/api/documentos/{doc_id}/original')
def original(doc_id: int, db: Session = Depends(get_db)):
    d = _doc(db, doc_id)
    tipos = {'jpeg': 'image/jpeg', 'png': 'image/png', 'pdf': 'application/pdf', 'webp': 'image/webp',
             'tiff': 'image/tiff', 'bmp': 'image/bmp'}
    return _archivo(d.ruta_original, tipos.get(d.formato_original, 'application/octet-stream'))


@app.get('/api/documentos/{doc_id}/mascara')
def mascara(doc_id: int, analisis_id: int | None = None, db: Session = Depends(get_db)):
    d = _doc(db, doc_id)
    an = next((a for a in d.analisis if a.id == analisis_id), None) if analisis_id else (d.analisis[-1] if d.analisis else None)
    return _archivo(an.ruta_mascara if an else None, 'image/png')


@app.get('/api/documentos/{doc_id}/vista/{tipo}')
def vista(doc_id: int, tipo: str, db: Session = Depends(get_db)):
    if tipo not in verificacion.VISTAS:
        raise HTTPException(404, f'vista desconocida; use una de {", ".join(verificacion.VISTAS)}')
    img = _imagen_pil(_doc(db, doc_id))
    if img is None:
        raise HTTPException(404, 'archivo no encontrado en el almacén')
    return Response(verificacion.vista(img, tipo), media_type='image/png',
                    headers={'Cache-Control': 'private, max-age=3600'})


class PeticionReanalisis(BaseModel):
    modo_contexto: str | None = None
    alpha: float | None = None


@app.post('/api/documentos/{doc_id}/reanalizar')
def reanalizar(doc_id: int, p: PeticionReanalisis | None = None, db: Session = Depends(get_db)):
    d = _doc(db, doc_id)
    if d.estado in ('EN_COLA', 'ANALIZANDO'):
        raise HTTPException(409, 'el documento ya está en la cola')
    op = dict(d.opciones or {})
    if p:
        op.update({k: v for k, v in p.model_dump().items() if v is not None})
    d.opciones = capa4_cliente.normalizar_opciones(op)
    d.estado, d.intentos, d.ultimo_error = EN_COLA, 0, None
    c5.auditar(db, d.id, 'REANALISIS_SOLICITADO', opciones=d.opciones)
    db.commit()
    return resumen_documento(_doc(db, doc_id))


class PeticionRevision(BaseModel):
    revisor: str = Field(min_length=1, max_length=120)
    dictamen: str
    comentario: str | None = Field(None, max_length=4000)
    region_confirmada: int | None = Field(None, ge=0, le=19)


@app.post('/api/documentos/{doc_id}/revision', status_code=201)
def revisar(doc_id: int, p: PeticionRevision, db: Session = Depends(get_db)):
    if p.dictamen not in DICTAMENES:
        raise HTTPException(422, f'dictamen debe ser uno de {", ".join(DICTAMENES)}')
    d = _doc(db, doc_id)
    if not d.analisis:
        raise HTTPException(409, 'el documento todavía no tiene análisis')
    an = d.analisis[-1]
    r = Revision(documento_id=d.id, analisis_id=an.id, revisor=p.revisor.strip(), dictamen=p.dictamen,
                 comentario=(p.comentario or '').strip() or None, region_confirmada=p.region_confirmada)
    db.add(r)
    db.flush()
    c5.auditar(db, d.id, 'REVISION', revision_id=r.id, analisis_id=an.id, revisor=r.revisor, dictamen=r.dictamen,
               decision_capa4=an.decision, doc_score=an.doc_score, model_version=an.model_version)
    db.commit()
    return resumen_revision(r)


@app.get('/api/documentos/{doc_id}/auditoria')
def auditoria(doc_id: int, db: Session = Depends(get_db)):
    _doc(db, doc_id)
    evs = db.execute(select(EventoAuditoria).where(EventoAuditoria.documento_id == doc_id)
                     .order_by(EventoAuditoria.id)).scalars().all()
    return [{'id': e.id, 'evento': e.evento, 'detalle': e.detalle, 'creado_en': _iso(e.creado_en)} for e in evs]


@app.get('/api/estadisticas')
def estadisticas(db: Session = Depends(get_db)):
    por_estado = dict(db.execute(select(Documento.estado, func.count()).group_by(Documento.estado)).all())
    docs = db.execute(select(Documento).options(selectinload(Documento.analisis),
                                                 selectinload(Documento.revisiones))).scalars().all()
    por_decision, pendientes, dictamenes = {}, 0, {}
    for d in docs:
        if d.analisis:
            dec = d.analisis[-1].decision
            por_decision[dec] = por_decision.get(dec, 0) + 1
            if dec == 'REVISAR' and not d.revisiones:
                pendientes += 1
        if d.revisiones:
            dic = d.revisiones[-1].dictamen
            dictamenes[dic] = dictamenes.get(dic, 0) + 1
    return {'total': len(docs), 'por_estado': por_estado, 'por_decision': por_decision,
            'revisar_pendientes': pendientes, 'dictamenes': dictamenes}


# ---------------------------------------------------------------- calibración con los dictámenes (punto 6)
def _pares_dictamen(db: Session) -> list[dict]:
    """Un par (puntuación de la Capa 4, dictamen humano) por documento: el último dictamen concluyente y el análisis
    que vio el revisor. Los NO_CONCLUYENTE no cuentan."""
    docs = db.execute(select(Documento).options(selectinload(Documento.analisis), selectinload(Documento.revisiones))).scalars().all()
    pares = []
    for d in docs:
        rev = next((r for r in reversed(d.revisiones) if r.dictamen in ('ALTERADO', 'SIN_ALTERACION')), None)
        if rev is None:
            continue
        an = next((a for a in d.analisis if a.id == rev.analisis_id), None) or (d.analisis[-1] if d.analisis else None)
        if an is None or an.decision == 'ERROR' or an.doc_score is None:
            continue
        pares.append({'documento': d.doc_id, 'sha256_jpeg': d.sha256_jpeg, 'model_version': an.model_version,
                      'doc_score': an.doc_score, 'umbral_aplicado': an.umbral_aplicado, 'decision': an.decision,
                      'dictamen': rev.dictamen, 'revisor': rev.revisor, 'fecha': _iso(rev.creado_en)})
    return pares


@app.get('/api/calibracion')
def calibracion(objetivo_fpr: float = Query(0.05, gt=0, lt=1), db: Session = Depends(get_db)):
    """¿Cuántas alteradas atrapa y cuántas sin alteración marca la Capa 4, según los revisores, y qué umbral daría
    como mucho objetivo_fpr de falsas alarmas en estos datos? Las puntuaciones solo se comparan dentro de un mismo
    model_version. Es una sugerencia para el equipo de la Capa 4: el sistema no cambia su umbral."""
    por_modelo = {}
    for p in _pares_dictamen(db):
        por_modelo.setdefault(p['model_version'], []).append(p)
    salida = []
    for mv, ps in por_modelo.items():
        alt = [p['doc_score'] for p in ps if p['dictamen'] == 'ALTERADO']
        aut = [p['doc_score'] for p in ps if p['dictamen'] == 'SIN_ALTERACION']
        actual = next((p['umbral_aplicado'] for p in ps if p['umbral_aplicado'] is not None), None)

        def en(u):
            return {'umbral': round(u, 3), 'alteradas_detectadas': sum(x >= u for x in alt),
                    'falsas_alarmas': sum(x >= u for x in aut)}
        curva = [en(u / 100) for u in range(50, 100)]
        sugerido = None
        if aut:
            ok = [c for c in curva if c['falsas_alarmas'] / len(aut) <= objetivo_fpr]
            sugerido = ok[0] if ok else None
        avisos = []
        if len(alt) < 30 or len(aut) < 30:
            avisos.append(f'Muestra chica ({len(alt)} alteradas y {len(aut)} sin alteración): hacen falta al menos 30 de '
                          f'cada una para que la sugerencia sea fiable. Con {len(aut)} sin alteración, cada falsa alarma '
                          f'pesa {100 / len(aut):.0f} %.' if aut else 'No hay boletas dictaminadas sin alteración todavía.')
        if str(mv).startswith('SIMULADA'):
            avisos.append('Es la Capa 4 SIMULADA: sus puntuaciones son inventadas y no sirven para calibrar.')
        salida.append({'model_version': mv, 'n_alteradas': len(alt), 'n_sin_alteracion': len(aut),
                       'umbral_actual': actual, 'actual': en(actual) if actual is not None else None,
                       'objetivo_fpr': objetivo_fpr, 'sugerido': sugerido, 'curva': curva, 'avisos': avisos})
    return {'modelos': salida, 'n_dictamenes': sum(m['n_alteradas'] + m['n_sin_alteracion'] for m in salida)}


@app.get('/api/calibracion.csv', response_class=PlainTextResponse)
def calibracion_csv(db: Session = Depends(get_db)):
    """Los pares (puntuación, dictamen) para que el equipo de la Capa 4 recalibre con boletas peruanas."""
    import csv
    import io
    b = io.StringIO()
    campos = ['documento', 'sha256_jpeg', 'model_version', 'doc_score', 'umbral_aplicado', 'decision', 'dictamen', 'revisor', 'fecha']
    w = csv.DictWriter(b, fieldnames=campos)
    w.writeheader()
    w.writerows(_pares_dictamen(db))
    return PlainTextResponse(b.getvalue(), media_type='text/csv',
                             headers={'Content-Disposition': 'attachment; filename="dictamenes_capa4.csv"'})


@app.get('/api/salud')
def salud(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {'backend': {'ok': True, 'base_de_datos': config.database_url.split(':', 1)[0]},
            'capa4': capa4_cliente.salud()}


# ---------------------------------------------------------------- Tickets de reclamo
_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def resumen_ticket(t: Ticket, con_documento: bool = True) -> dict:
    salida = {'id': t.id, 'codigo': t.codigo, 'cliente_nombre': t.cliente_nombre, 'cliente_email': t.cliente_email,
              'motivo': t.motivo, 'canal': t.canal, 'documento_id': t.documento_id, 'estado': t.estado,
              'resolucion': t.resolucion, 'respuesta': t.respuesta, 'revisor': t.revisor,
              'revision_id': t.revision_id, 'creado_en': _iso(t.creado_en), 'respondido_en': _iso(t.respondido_en)}
    if con_documento:
        salida['documento'] = resumen_documento(t.documento)
    return salida


def _ticket(db: Session, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id, options=[
        selectinload(Ticket.correos),
        selectinload(Ticket.documento).selectinload(Documento.analisis),
        selectinload(Ticket.documento).selectinload(Documento.revisiones)])
    if t is None:
        raise HTTPException(404, 'ticket no encontrado')
    return t


@app.post('/api/tickets', status_code=201)
def recibir_ticket(
    archivo: UploadFile = File(..., description='foto o PDF de la boleta'),
    cliente_nombre: str = Form(..., min_length=1, max_length=160),
    cliente_email: str = Form(..., max_length=254),
    motivo: str = Form(..., min_length=1, max_length=4000),
    canal: str = Form('web'),
    sha256_captura: str | None = Form(None),
    db: Session = Depends(get_db),
):
    if not _EMAIL.match(cliente_email.strip()):
        raise HTTPException(422, {'codigo': 'EMAIL_INVALIDO', 'mensaje': 'el correo del cliente no es válido'})
    doc = ingresar(db, archivo.file.read(), archivo.filename, sha256_captura, origen='ticket')
    t = Ticket(cliente_nombre=cliente_nombre.strip(), cliente_email=cliente_email.strip(), motivo=motivo.strip(),
               canal=canal[:40], documento_id=doc.id, estado=TICKET_ABIERTO)
    db.add(t)
    db.flush()
    t.codigo = f'TK-{t.creado_en.year}-{t.id:06d}'
    c5.auditar(db, doc.id, 'TICKET_RECIBIDO', ticket=t.codigo, canal=t.canal)
    db.commit()
    return resumen_ticket(_ticket(db, t.id))


@app.get('/api/tickets')
def listar_tickets(estado: str | None = None, q: str | None = None, db: Session = Depends(get_db)):
    consulta = select(Ticket).options(
        selectinload(Ticket.documento).selectinload(Documento.analisis),
        selectinload(Ticket.documento).selectinload(Documento.revisiones))
    if estado:
        consulta = consulta.where(Ticket.estado == estado)
    if q:
        patron = f'%{q}%'
        consulta = consulta.where(or_(Ticket.codigo.ilike(patron), Ticket.cliente_nombre.ilike(patron),
                                      Ticket.cliente_email.ilike(patron), Ticket.motivo.ilike(patron)))
    tickets = db.execute(consulta).scalars().all()
    # pendientes en orden de llegada (el más antiguo primero); el historial, lo último respondido primero
    abiertos = sorted((t for t in tickets if t.estado == TICKET_ABIERTO), key=lambda t: t.id)
    respondidos = sorted((t for t in tickets if t.estado != TICKET_ABIERTO),
                         key=lambda t: (t.respondido_en.timestamp() if t.respondido_en else 0, t.id), reverse=True)
    conteos = dict(db.execute(select(Ticket.estado, func.count()).group_by(Ticket.estado)).all())
    return {'total': len(tickets), 'conteos': conteos,
            'tickets': [resumen_ticket(t) for t in abiertos + respondidos]}


@app.get('/api/tickets/{ticket_id}')
def detalle_ticket(ticket_id: int, db: Session = Depends(get_db)):
    t = _ticket(db, ticket_id)
    salida = resumen_ticket(t)
    salida['correos'] = [{'id': c.id, 'para': c.para, 'asunto': c.asunto, 'cuerpo': c.cuerpo, 'modo': c.modo,
                          'enviado_en': _iso(c.enviado_en)} for c in t.correos]
    return salida


class PeticionRespuesta(BaseModel):
    revisor: str = Field(min_length=1, max_length=120)
    resolucion: str
    respuesta: str = Field(min_length=1, max_length=8000)
    dictamen: str | None = None
    region_confirmada: int | None = Field(None, ge=0, le=19)


@app.post('/api/tickets/{ticket_id}/responder')
def responder_ticket(ticket_id: int, p: PeticionRespuesta, db: Session = Depends(get_db)):
    if p.resolucion not in RESOLUCIONES:
        raise HTTPException(422, f'resolucion debe ser una de {", ".join(RESOLUCIONES)}')
    if p.dictamen is not None and p.dictamen not in DICTAMENES:
        raise HTTPException(422, f'dictamen debe ser uno de {", ".join(DICTAMENES)}')
    t = _ticket(db, ticket_id)
    if t.estado != TICKET_ABIERTO:
        raise HTTPException(409, 'el ticket ya fue respondido')
    d = t.documento
    if d.estado in (EN_COLA, ANALIZANDO):
        raise HTTPException(409, 'la boleta todavía se está analizando')

    revisor = p.revisor.strip()
    an = d.analisis[-1] if d.analisis else None
    if p.dictamen:   # la decisión humana sobre la boleta queda registrada como cualquier dictamen
        r = Revision(documento_id=d.id, analisis_id=an.id if an else None, revisor=revisor, dictamen=p.dictamen,
                     region_confirmada=p.region_confirmada if p.dictamen == 'ALTERADO' else None,
                     comentario=f'Ticket {t.codigo}: {p.resolucion}')
        db.add(r)
        db.flush()
        t.revision_id = r.id
        c5.auditar(db, d.id, 'REVISION', revision_id=r.id, analisis_id=an.id if an else None, revisor=revisor,
                   dictamen=r.dictamen, decision_capa4=an.decision if an else None,
                   doc_score=an.doc_score if an else None, model_version=an.model_version if an else None,
                   ticket=t.codigo)

    t.estado, t.resolucion, t.respuesta = TICKET_RESPONDIDO, p.resolucion, p.respuesta.strip()
    t.revisor, t.respondido_en = revisor, ahora()
    correo = Correo(para=t.cliente_email, asunto=f'Respuesta a su reclamo {t.codigo}', cuerpo=t.respuesta,
                    modo='SIMULADO')   # demo: se guarda tal como saldría; no se envía
    t.correos.append(correo)
    db.flush()
    c5.auditar(db, d.id, 'TICKET_RESPONDIDO', ticket=t.codigo, resolucion=t.resolucion, revisor=revisor,
               correo_id=correo.id, correo_modo=correo.modo, para=correo.para)
    db.commit()
    return detalle_ticket(t.id, db)

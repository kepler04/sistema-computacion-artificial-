import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import InspeccionFFDN from './InspeccionFFDN.jsx'
import { DECISION, DICTAMEN, MODO_CONTEXTO, bytes, fecha, puntaje, resumenParaRevisor } from '../textos.js'

// Informe de auditoría técnica de un comprobante subido: cada capa del sistema, en vivo mientras trabaja,
// con las pruebas que hizo y una conclusión. Es la vista para mostrar el proceso completo (y para imprimirlo).
// La conclusión es una RECOMENDACIÓN del sistema: la decisión final (y la anulación) es siempre del revisor.
export default function InformeAuditoria({ id, salud, onAbrirMesa, onCerrar, onCambio }) {
  const [doc, setDoc] = useState(null)
  const [eventos, setEventos] = useState([])
  const [error, setError] = useState(null)
  const estadoPrevio = useRef(null)   // para avisar a la bandeja una sola vez, cuando el análisis termina

  useEffect(() => {
    let vivo = true, t
    estadoPrevio.current = null
    const cargar = async () => {
      try {
        const [d, ev] = await Promise.all([api.detalle(id), api.auditoria(id)])
        if (!vivo) return
        if (estadoPrevio.current && ['EN_COLA', 'ANALIZANDO'].includes(estadoPrevio.current) && !['EN_COLA', 'ANALIZANDO'].includes(d.estado)) onCambio?.()
        estadoPrevio.current = d.estado
        setDoc(d)
        setEventos(ev); setError(null)
        const sigue = ['EN_COLA', 'ANALIZANDO'].includes(d.estado) || ['PENDIENTE', 'LEYENDO'].includes(d.texto?.estado)
        if (sigue) t = setTimeout(cargar, 1200)
      } catch (e) { if (vivo) setError(e.message) }
    }
    cargar()
    return () => { vivo = false; clearTimeout(t) }
  }, [id, onCambio])

  if (error) return <section className="informe-pagina"><p className="error-linea">No se pudo abrir el informe: {error}</p></section>
  if (!doc) return <section className="informe-pagina"><p className="tenue">Cargando…</p></section>

  const an = doc.analisis.at(-1)
  const inf = an?.informe
  const procesando = ['EN_COLA', 'ANALIZANDO'].includes(doc.estado)
  const leyendo = ['PENDIENTE', 'LEYENDO'].includes(doc.texto?.estado)
  const terminado = !procesando && !leyendo
  const regiones = (!procesando && inf?.regions) || []
  const resumen = !procesando && an ? resumenParaRevisor({ doc, an, regiones, lectura: doc.lectura }) : null
  const conclusion = terminado && an ? concluir(doc, an, resumen) : null
  const ev = (nombre) => eventos.filter(e => e.evento === nombre).at(-1)
  const capa4 = salud?.capa4
  const simulada = String(an?.model_version || capa4?.model_version || '').startsWith('SIMULADA')

  return (
    <section className="informe-pagina">
      <div className="informe-acciones no-imprimir">
        <button className="boton fantasma" onClick={onCerrar}>← Documentos</button>
        <span className="tenue">{terminado ? 'Informe completo' : 'Análisis en curso: el informe se completa solo'}</span>
        <button className="boton" onClick={onAbrirMesa}>Abrir en la mesa de revisión</button>
        <button className="boton primario" onClick={() => window.print()} disabled={!terminado}>Imprimir o guardar en PDF</button>
      </div>

      <article className="informe" aria-labelledby="titulo-informe">
        <header className="informe-cabecera">
          <div>
            <p className="informe-sobretitulo">Informe de auditoría técnica</p>
            <h2 id="titulo-informe">{doc.doc_id}</h2>
            <p className="tenue">{doc.nombre_archivo} · recibido {fecha(doc.creado_en)}</p>
          </div>
          <Sello doc={doc} an={an} procesando={procesando} conclusion={conclusion} />
        </header>
        {simulada && (
          <p className="franja ambar"><strong>Capa 4 SIMULADA:</strong> los resultados del detector de este informe son inventados y no miden ningún modelo.</p>
        )}

        {/* 1. el proceso, capa por capa */}
        <Seccion n="1" titulo="Proceso de análisis">
          <ol className="proceso">
            <Paso estado={ev('RECIBIDO') ? 'hecho' : 'curso'} titulo="Captura y huella digital" capa="Capa 1"
                  hora={ev('RECIBIDO')?.creado_en}>
              {ev('RECIBIDO')?.detalle?.hash_verificado_en_captura
                ? 'La huella SHA-256 se calculó en el navegador antes de enviar y el servidor la verificó: el archivo llegó íntegro.'
                : 'El servidor calculó la huella SHA-256 al recibir el archivo (el navegador no pudo calcularla antes).'}
            </Paso>
            <Paso estado={ev('RECIBIDO') ? 'hecho' : 'pendiente'} titulo="Ingesta y registro" capa="Capa 2" hora={ev('RECIBIDO')?.creado_en}>
              Archivo {(doc.formato_original || '').toUpperCase()} de {bytes(doc.tamano_original)} registrado como {doc.doc_id}, con su huella y cada evento en el registro de auditoría.
            </Paso>
            <Paso estado={ev('PREPROCESADO') ? 'hecho' : 'pendiente'} titulo="Preproceso" capa="Capa 3" hora={ev('PREPROCESADO')?.creado_en}>
              {textoPreproceso(doc.preproceso)}
            </Paso>
            <Paso estado={doc.estado === 'ERROR' ? 'error' : procesando ? 'curso' : 'hecho'} titulo="Análisis forense con IA" capa="Capa 4"
                  hora={ev('ANALIZADO')?.creado_en || ev('ENVIADO_CAPA4')?.creado_en}
                  duracion={an && !procesando ? an.tiempo_ms / 1000 : null}>
              {procesando
                ? (doc.estado === 'EN_COLA' ? 'Esperando turno en la Capa 4…' : 'La red neuronal está examinando la imagen bloque por bloque…')
                : doc.estado === 'ERROR' ? 'La Capa 4 no pudo analizar la imagen.'
                : `Red FFDN afinada en documentos alterados (RTM)${capa4?.device === 'cuda' ? ', en la GPU' : capa4?.device ? `, en ${capa4.device}` : ''}: examinó la imagen y sus coeficientes de compresión JPEG, y marcó ${regiones.length === 1 ? '1 zona' : `${regiones.length} zonas`}.`}
            </Paso>
            <Paso estado={procesando ? 'pendiente' : leyendo ? 'curso' : 'hecho'} titulo="Pruebas complementarias" capa="verificación"
                  duracion={doc.texto?.segundos}>
              {procesando ? 'Se hacen cuando termine el análisis de la IA.' : leyendo ? 'Leyendo el texto del comprobante para comprobar sus cuentas…'
                : 'Mapa de nivel de error, ruido local, calidad de compresión, lectura del texto (OCR), cuentas y consulta al emisor.'}
            </Paso>
            <Paso estado={terminado ? 'hecho' : 'pendiente'} titulo="Conclusión y decisión humana" capa="Capa 6">
              {terminado ? 'El sistema emite su recomendación; la decisión final la toma un revisor.' : 'Se emite al terminar las pruebas.'}
            </Paso>
          </ol>
        </Seccion>

        {/* 2. identificación y cadena de custodia */}
        <Seccion n="2" titulo="Identificación y cadena de custodia">
          <dl className="datos informe-datos">
            <dt>Documento</dt><dd>{doc.doc_id}</dd>
            <dt>Archivo recibido</dt><dd>{doc.nombre_archivo} · {(doc.formato_original || '').toUpperCase()} · {bytes(doc.tamano_original)} · {doc.ancho}×{doc.alto} px</dd>
            <dt>Origen</dt><dd>{doc.origen === 'camara' ? 'cámara del dispositivo' : doc.origen === 'ticket' ? 'ticket de reclamo' : 'subido desde la web'}</dd>
            <dt>SHA-256 del archivo recibido</dt><dd className="partible mono">{doc.sha256_original}</dd>
            <dt>SHA-256 de la imagen analizada</dt>
            {doc.sha256_jpeg === doc.sha256_original ? <dd>el mismo: se analizó el archivo original, sin tocarlo</dd> : <dd className="partible mono">{doc.sha256_jpeg}</dd>}
            <dt>Preproceso</dt><dd>{textoPreproceso(doc.preproceso)}</dd>
          </dl>
        </Seccion>

        {/* 3. lo que encontró la IA */}
        <Seccion n="3" titulo="Análisis forense (Capa 4)">
          {procesando ? <p className="tenue"><span className="girando" aria-hidden="true" /> Analizando…</p>
            : !an ? <p className="tenue">Sin análisis.</p>
            : an.decision === 'ERROR' ? <p>No analizable: {(inf?.error || doc.ultimo_error)?.mensaje || 'error desconocido'}.</p>
            : <>
                <Medidor valor={an.doc_score} umbral={an.umbral_aplicado} />
                <div className="informe-figuras">
                  <Figura doc={doc} regiones={regiones} titulo="Imagen analizada con las zonas marcadas" />
                  {an.tiene_mascara && <figure className="informe-figura"><img src={api.urlMascara(doc, an.id)} alt="Mapa de píxeles sospechosos" /><figcaption>Mapa de píxeles sospechosos (blanco = sospechoso)</figcaption></figure>}
                </div>
                {regiones.length > 0 ? (
                  <table className="tabla-informe">
                    <thead><tr><th>Zona</th><th>Ubicación (x, y, ancho, alto)</th><th>Área</th><th>Detector</th><th>Contexto</th><th>Qué hay debajo</th></tr></thead>
                    <tbody>{regiones.map((r, i) => {
                      const l = doc.lectura?.[i]
                      return (
                        <tr key={i} className={r.ffdn != null && r.ffdn >= an.umbral_aplicado ? 'fila-sospechosa' : ''}>
                          <td>{i + 1}</td><td className="mono">{r.bbox.join(', ')}</td><td>{r.area.toLocaleString('es-PE')} px</td>
                          <td>{puntaje(r.ffdn ?? r.score)}</td><td>{puntaje(r.ctx)}</td>
                          <td>{l ? (l.datos?.length ? l.datos.join(', ') : `${l.sobre_texto ? 'texto impreso' : 'papel en blanco'}, ${l.zona}`) : '—'}</td>
                        </tr>
                      )
                    })}</tbody>
                  </table>
                ) : <p className="tenue">El detector no marcó ninguna zona.</p>}
                <p className="nota">
                  La puntuación del documento es la del detector (0 a 1). Si supera el umbral calibrado ({puntaje(an.umbral_aplicado)}, fijado para que como máximo
                  5 % de los documentos auténticos dé falsa alarma), el documento va a revisión. El contexto solo reordena las zonas ({MODO_CONTEXTO[inf?.context_module?.mode] || '—'}).
                </p>
              </>}
        </Seccion>

        {/* 4. la red por dentro, nivel por nivel */}
        <Seccion n="4" titulo="Procesamiento interno de la red FFDN, nivel por nivel">
          {procesando ? <p className="tenue">Se muestra al terminar el análisis.</p>
            : !an || an.decision === 'ERROR' ? <p className="tenue">No hay análisis que inspeccionar.</p>
            : simulada ? <p className="tenue">La Capa 4 simulada no tiene red neuronal: esta sección solo existe con el modelo real.</p>
            : <InspeccionFFDN doc={doc} />}
        </Seccion>

        {/* 5. pruebas complementarias */}
        <Seccion n="5" titulo="Pruebas complementarias">
          {procesando ? <p className="tenue">Se hacen al terminar el análisis.</p> : <Complementarias doc={doc} an={an} inf={inf} resumen={resumen} />}
        </Seccion>

        {/* 6. conclusión */}
        <Seccion n="6" titulo="Hallazgos y conclusión">
          {!conclusion ? <p className="tenue"><span className="girando" aria-hidden="true" /> Se emite al terminar todas las pruebas…</p> : (
            <>
              {conclusion.hallazgos.length > 0 && (
                <ol className="hallazgos">{conclusion.hallazgos.map(h => <li key={h.texto} className={h.grave ? 'grave' : ''}>{h.texto}</li>)}</ol>
              )}
              <div className={`conclusion tono-${conclusion.tono}`}>
                <p className="conclusion-titulo">{conclusion.titulo}</p>
                <p>{conclusion.texto}</p>
                <p className="conclusion-recomendacion"><strong>Recomendación del sistema:</strong> {conclusion.recomendacion}</p>
              </div>
              <Decision doc={doc} />
            </>
          )}
        </Seccion>

        {/* 7. trazabilidad */}
        <Seccion n="7" titulo="Trazabilidad">
          <dl className="datos informe-datos">
            {an && <><dt>Modelo</dt><dd className="partible mono">{an.model_version}</dd></>}
            {inf?.calibration && <><dt>Calibración</dt><dd>temperatura {inf.calibration.temperature} · umbral de píxel {inf.calibration.pixel_threshold} · umbral documental {inf.calibration.doc_threshold_aplicado ?? inf.calibration.doc_threshold_fpr5}</dd></>}
            {capa4?.device && <><dt>Ejecución</dt><dd>{capa4.device === 'cuda' ? 'GPU (CUDA)' : capa4.device}{an?.tiempo_ms != null && ` · ${seg(an.tiempo_ms / 1000)}`}{inf && ` · coeficientes DCT ${inf.dct_aproximada ? 'aproximados' : 'leídos del archivo'}`}</dd></>}
            {doc.analisis.length > 1 && <><dt>Análisis anteriores</dt><dd>{doc.analisis.length - 1} (se conservan; un reanálisis no borra el anterior)</dd></>}
          </dl>
          <h4>Registro de eventos</h4>
          <ol className="historial historial-informe">
            {eventos.map(e => <li key={e.id}><span>{new Date(e.creado_en).toLocaleString('es-PE', { dateStyle: 'short', timeStyle: 'medium' })}</span><span>{NOMBRE_EVENTO[e.evento] || e.evento}</span><span className="tenue">{e.detalle?.decision || e.detalle?.dictamen || ''}</span></li>)}
          </ol>
        </Seccion>

        <footer className="informe-pie">
          Generado por el sistema de revisión de comprobantes el {fecha(new Date().toISOString())}. Este informe es una ayuda técnica: no certifica la autenticidad
          del documento, y la decisión final corresponde a un revisor humano.
        </footer>
      </article>
    </section>
  )
}

const NOMBRE_EVENTO = {
  RECIBIDO: 'Recibido (Capas 1-2)', PREPROCESADO: 'Preprocesado (Capa 3)', ENVIADO_CAPA4: 'Enviado a la Capa 4', ANALIZADO: 'Analizado (Capa 4)',
  ERROR_SERVICIO: 'Capa 4 no disponible', ERROR_CAPA4: 'Error de la Capa 4', ERROR_INTERNO: 'Error interno', REANALISIS_SOLICITADO: 'Reanálisis solicitado',
  REVISION: 'Dictamen del revisor', TICKET_RECIBIDO: 'Llegó con un ticket', TICKET_RESPONDIDO: 'Ticket respondido',
}

const seg = (s) => `${s.toFixed(1).replace('.', ',')} s`

function textoPreproceso(p) {
  if (!p) return '—'
  const partes = []
  if (p.formato_original === 'pdf') partes.push(`PDF rasterizado${p.pdf_paginas > 1 ? ` (primera de ${p.pdf_paginas} páginas)` : ''} y convertido a JPEG ${p.calidad_jpeg}`)
  else if (p.formato_original !== 'jpeg') partes.push(`${p.formato_original.toUpperCase()} convertido a JPEG ${p.calidad_jpeg}, el formato que analiza la Capa 4`)
  if (p.enderezado) partes.push('enderezado según la orientación de la cámara')
  if (p.reescalado) partes.push(`reducido al ${Math.round(p.reescalado * 100)} % (lado mayor de 4000 px)`)
  return partes.length ? partes.join('; ') + '.' : 'Ninguno: el JPEG se analizó con sus bytes originales, para no borrar la evidencia de compresión.'
}

function Seccion({ n, titulo, children }) {
  return <section className="informe-seccion"><h3><span className="informe-n">{n}</span>{titulo}</h3>{children}</section>
}

function Paso({ estado, titulo, capa, hora, duracion, children }) {
  return (
    <li className={`paso paso-${estado}`}>
      <span className="paso-marca" aria-hidden="true">{estado === 'hecho' ? '✓' : estado === 'error' ? '!' : estado === 'curso' ? '' : ''}</span>
      <div>
        <p className="paso-titulo">{titulo} <span className="tenue">· {capa}</span>
          {hora && <span className="paso-hora">{new Date(hora).toLocaleTimeString('es-PE')}</span>}
          {duracion != null && <span className="paso-hora">{seg(duracion)}</span>}
        </p>
        <p className="paso-texto">{estado === 'curso' && <span className="girando" aria-hidden="true" />}{children}</p>
      </div>
    </li>
  )
}

function Sello({ doc, an, procesando, conclusion }) {
  if (procesando) return <div className="informe-sello"><span className="sello neutro"><span className="girando" aria-hidden="true" />Analizando</span></div>
  if (!an) return null
  const dec = DECISION[an.decision]
  return (
    <div className="informe-sello">
      <span className={`sello ${conclusion?.tono || dec.tono}`}>{conclusion?.sello || dec.texto}</span>
      {an.decision !== 'ERROR' && <span className="cifra"><strong>{puntaje(an.doc_score)}</strong><small>umbral {puntaje(an.umbral_aplicado)}</small></span>}
    </div>
  )
}

function Medidor({ valor, umbral }) {
  const v = Math.max(0, Math.min(1, valor || 0)), u = umbral ?? 1
  return (
    <div className="medidor" role="img" aria-label={`Puntuación ${puntaje(valor)} frente al umbral ${puntaje(umbral)}`}>
      <div className="medidor-barra"><span className={`medidor-valor ${v >= u ? 'sobre' : ''}`} style={{ width: `${v * 100}%` }} />
        <span className="medidor-umbral" style={{ left: `${u * 100}%` }}><span>umbral {puntaje(umbral)}</span></span></div>
      <div className="medidor-escala"><span>0</span><span>puntuación del documento: <strong>{puntaje(valor)}</strong></span><span>1</span></div>
    </div>
  )
}

// la imagen con las cajas encima, en un SVG con las coordenadas del JPEG analizado: imagen y cajas escalan juntas,
// así no se desalinean cuando la imagen queda centrada con márgenes (vertical en un marco ancho, o al imprimir)
function Figura({ doc, regiones, titulo, url, nota }) {
  const W = doc.ancho, H = doc.alto
  const letra = Math.max(W, H) * 0.022
  return (
    <figure className="informe-figura">
      <svg className="figura-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={titulo}>
        <image href={url || api.urlImagen(doc)} x="0" y="0" width={W} height={H} />
        {regiones.map((r, i) => {
          const [x, y, w, h] = r.bbox
          const ty = y - letra * 1.25 < 0 ? y + h : y - letra * 1.25   // la etiqueta abajo si no cabe arriba
          return (
            <g key={i}>
              <rect x={x} y={y} width={w} height={h} fill="none" stroke="#fff" strokeWidth="4" vectorEffect="non-scaling-stroke" />
              <rect x={x} y={y} width={w} height={h} fill="none" stroke="#C2262E" strokeWidth="2" vectorEffect="non-scaling-stroke" />
              <rect x={x} y={ty} width={letra * (String(i + 1).length * 0.65 + 0.7)} height={letra * 1.25} fill="#C2262E" />
              <text x={x + letra * 0.35} y={ty + letra * 0.98} fontSize={letra} fontWeight="700" fill="#fff">{i + 1}</text>
            </g>
          )
        })}
      </svg>
      <figcaption>{titulo}{nota && <> · {nota}</>}</figcaption>
    </figure>
  )
}

function Complementarias({ doc, an, inf, resumen }) {
  const cap = inf?.capture
  const t = doc.texto
  const c = t?.campos || {}
  const esBoleta = t?.estado === 'LISTA' && Boolean(c.total || c.ruc || (t.cuentas || []).length)
  return (
    <div className="complementarias">
      <div className="informe-figuras tres">
        <Figura doc={doc} regiones={[]} url={api.urlVista(doc, 'ela')} titulo="Nivel de error (ELA)" nota="las zonas pegadas suelen brillar distinto" />
        <Figura doc={doc} regiones={[]} url={api.urlVista(doc, 'ruido')} titulo="Ruido local" nota="una zona con otro ruido delata un empalme" />
        <Figura doc={doc} regiones={[]} titulo="Original" />
      </div>
      <table className="tabla-informe">
        <thead><tr><th>Prueba</th><th>Resultado</th><th>Qué significa</th></tr></thead>
        <tbody>
          <tr><td>Calidad de compresión</td><td>JPEG ≈ {doc.calidad_jpeg ?? '—'}</td>
            <td>{doc.calidad_jpeg != null && doc.calidad_jpeg < 80 ? 'Muy comprimida (como al reenviar por WhatsApp): se pierde evidencia y el detector puede fallar.' : 'Suficiente para analizar la compresión.'}</td></tr>
          {cap && <tr className={an?.captura_degradada ? 'fila-aviso' : ''}><td>Nitidez de la captura</td><td>{cap.sharpness_lapvar?.toFixed(0) ?? '—'}</td>
            <td>{an?.captura_degradada ? 'Desenfocada (< 150): el veredicto es menos fiable.' : 'Nítida (≥ 150).'}</td></tr>}
          {cap && <tr><td>Ruido de la imagen</td><td>{cap.noise_std?.toFixed(1) ?? '—'}</td><td>Informativo (el papel térmico tiene textura propia).</td></tr>}
          <tr><td>Lectura del texto (OCR)</td>
            <td>{t?.estado === 'LISTA' ? `${t.n_lineas ?? '—'} líneas` : t?.estado === 'NO_DISPONIBLE' ? 'no disponible' : t?.estado === 'ERROR' ? 'falló' : 'leyendo…'}</td>
            <td>{t?.estado === 'LISTA' ? (esBoleta ? `Se identificaron datos de boleta: ${['ruc', 'serie', 'fecha', 'total'].filter(k => c[k]).map(k => k === 'ruc' ? 'RUC' : k).join(', ')}.` : 'No se reconoció el formato de una boleta peruana: las cuentas y el emisor no aplican.') : t?.error || '—'}</td></tr>
          {(t?.cuentas || []).map(x => (
            <tr key={x.regla} className={x.ok ? '' : 'fila-sospechosa'}><td>Cuentas: {NOMBRE_REGLA[x.regla] || x.regla}</td><td>{x.ok ? '✓ cuadra' : '✗ no cuadra'}</td><td>{x.texto}</td></tr>
          ))}
          {t?.emisor && esBoleta && (
            <tr className={t.emisor.consultado && !(t.emisor.encontrado && t.emisor.coincide) ? 'fila-sospechosa' : ''}>
              <td>Consulta al emisor <span className="tenue">(simulada)</span></td>
              <td>{!t.emisor.consultado ? 'no se pudo' : t.emisor.encontrado && t.emisor.coincide ? '✓ coincide' : '✗ no coincide'}</td><td>{t.emisor.texto}</td></tr>
          )}
        </tbody>
      </table>
      {resumen?.avisos?.length > 0 && resumen.avisos.filter(a => !a.startsWith('Consulta al emisor') && !a.startsWith('No se pudieron leer')).map(a => <p key={a} className="nota">{a}</p>)}
    </div>
  )
}

const NOMBRE_REGLA = { suma_items: 'suma de productos', gravada_mas_igv: 'gravada + IGV', igv_18: 'IGV 18 %' }

// Junta lo encontrado en una conclusión. No decide: recomienda. La anulación la decide el revisor.
function concluir(doc, an, resumen) {
  const hallazgos = []
  const regiones = an.informe?.regions || []
  const fuertes = regiones.filter(r => (r.ffdn ?? r.score) >= (an.umbral_aplicado ?? 1))
  if (an.decision === 'REVISAR') {
    hallazgos.push({ grave: true, texto: `El detector dio ${puntaje(an.doc_score)}, por encima del umbral calibrado (${puntaje(an.umbral_aplicado)}): la imagen tiene huellas de edición.` })
    ;(doc.lectura || []).forEach((l, i) => {
      if (!regiones[i]) return
      const donde = l.datos?.length ? `sobre ${l.datos.join(', ')}` : l.sobre_texto ? `sobre texto impreso (${l.zona})` : `sobre papel en blanco (${l.zona})`
      hallazgos.push({ grave: Boolean(l.datos?.length || l.sobre_texto), texto: `Zona ${i + 1} (detector ${puntaje(regiones[i].ffdn ?? regiones[i].score)}): ${donde}.` })
    })
  } else if (an.decision === 'SIN_EVIDENCIA') {
    hallazgos.push({ grave: false, texto: `El detector dio ${puntaje(an.doc_score)}, por debajo del umbral calibrado (${puntaje(an.umbral_aplicado)}).` })
  }
  const fallas = (resumen?.pruebas || []).filter(p => !p.ok)
  fallas.forEach(p => hallazgos.push({ grave: true, texto: p.texto }))
  ;(resumen?.pruebas || []).filter(p => p.ok).forEach(p => hallazgos.push({ grave: false, texto: p.texto }))
  if (doc.calidad_jpeg != null && doc.calidad_jpeg < 80) hallazgos.push({ grave: false, texto: `Imagen muy comprimida (JPEG ≈ ${doc.calidad_jpeg}): parte de la evidencia se perdió antes de llegar.` })
  if (an.captura_degradada) hallazgos.push({ grave: false, texto: 'La foto está desenfocada: el resultado es menos fiable.' })

  if (an.decision === 'ERROR') {
    return { tono: 'ambar', sello: 'No analizable', titulo: 'No se pudo analizar el comprobante', hallazgos,
      texto: 'El sistema no pudo examinar la imagen, así que no puede opinar sobre su autenticidad.',
      recomendacion: 'pedir el archivo original o una foto nueva, nítida y completa, y volver a analizarlo.' }
  }
  if (an.decision === 'REVISAR') {
    const datos = fuertes.length && fallas.length
    return { tono: 'rojo', sello: 'Indicios de alteración', hallazgos,
      titulo: fallas.length ? 'Indicios de alteración confirmados por varias pruebas' : 'Indicios de alteración',
      texto: fallas.length
        ? 'El detector encontró huellas de edición y, además, los datos del comprobante no son coherentes. Las pruebas apuntan en la misma dirección.'
        : 'El detector encontró huellas de edición en la imagen. Conviene confirmar en la lupa si la zona marcada cambia un dato del comprobante.',
      recomendacion: datos || fallas.length
        ? 'considerar la ANULACIÓN del comprobante y no aceptarlo como válido. La anulación la confirma el revisor con su dictamen.'
        : 'no aceptar el comprobante hasta que un revisor confirme la zona marcada; si cambia un dato (monto, fecha, cantidad, producto), considerar su anulación.' }
  }
  if (fallas.length) {
    return { tono: 'rojo', sello: 'Inconsistencias', hallazgos, titulo: 'El detector no ve huellas, pero los datos no cuadran',
      texto: 'Una alteración bien hecha puede no dejar huellas de compresión, pero las cuentas o el registro del emisor no coinciden con lo impreso.',
      recomendacion: 'no aceptar el comprobante como válido y verificarlo con el emisor; si se confirma la diferencia, considerar su anulación.' }
  }
  return { tono: 'neutro', sello: 'Sin evidencia de alteración', hallazgos, titulo: 'No se encontró evidencia de alteración',
    texto: 'Ninguna prueba encontró indicios. Esto no certifica que el comprobante sea auténtico: una alteración muy cuidada podría no detectarse.',
    recomendacion: 'puede continuar el trámite; si el caso depende de un dato concreto, verificarlo en la imagen.' }
}

function Decision({ doc }) {
  const r = doc.ultima_revision
  if (!r) return <p className="nota decision-pendiente">Decisión del revisor: <strong>pendiente</strong>. Se registra desde la mesa de revisión.</p>
  const d = DICTAMEN[r.dictamen]
  return <p className="decision-registrada">Decisión del revisor ({r.revisor}, {fecha(r.creado_en)}): <span className={`sello ${d?.tono}`}>{d?.texto || r.dictamen}</span>{r.comentario && <> · {r.comentario}</>}</p>
}

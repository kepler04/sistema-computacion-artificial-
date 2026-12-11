import { useState } from 'react'
import { api } from '../api.js'
import { EVENTO, MODO_CONTEXTO, fecha, puntaje } from '../textos.js'

// Lo que hace auditable un veredicto: modelo, calibración, hashes, captura, preproceso e historial.
export default function Tecnico({ doc, onCambio }) {
  const an = doc.analisis.at(-1)
  const inf = an?.informe
  const cap = inf?.capture
  const procesando = doc.estado === 'EN_COLA' || doc.estado === 'ANALIZANDO'

  return (
    <>
      {cap && (
        <details className="bloque plegable">
          <summary>Cómo llegó la imagen</summary>
          <dl className="datos">
            <dt>Nitidez</dt><dd>{cap.sharpness_lapvar?.toFixed(0) ?? '—'} <span className="tenue">(desenfocada si &lt; 150)</span></dd>
            <dt>Ruido</dt><dd>{cap.noise_std?.toFixed(1) ?? '—'} <span className="tenue">(informativo)</span></dd>
            <dt>Calidad JPEG estimada</dt><dd>{cap.jpeg_quality_est ?? '—'}</dd>
            <dt>Tamaño analizado</dt><dd>{cap.width}×{cap.height} px</dd>
            <dt>Preproceso</dt><dd>{resumenPreproceso(doc.preproceso)}</dd>
          </dl>
        </details>
      )}

      {!procesando && <Reanalizar doc={doc} onCambio={onCambio} />}

      <details className="bloque plegable">
        <summary>Datos para auditoría</summary>
        <dl className="datos">
          {an && <><dt>Modelo</dt><dd className="partible">{an.model_version}</dd></>}
          {inf?.calibration && <><dt>Calibración</dt><dd>temperatura {inf.calibration.temperature}, umbral de píxel {inf.calibration.pixel_threshold}, umbral documental {inf.calibration.doc_threshold_aplicado ?? inf.calibration.doc_threshold_fpr5}</dd></>}
          {inf?.context_module && <><dt>Contexto</dt><dd>{MODO_CONTEXTO[inf.context_module.mode] || inf.context_module.mode}{inf.context_module.alpha != null && `, α ${inf.context_module.alpha}`}</dd></>}
          <dt>SHA-256 capturado</dt><dd className="partible">{doc.sha256_original}</dd>
          {doc.sha256_jpeg !== doc.sha256_original && <><dt>SHA-256 analizado</dt><dd className="partible">{doc.sha256_jpeg}</dd></>}
          {an?.tiempo_ms != null && <><dt>Tiempo de análisis</dt><dd>{(an.tiempo_ms / 1000).toFixed(1).replace('.', ',')} s</dd></>}
          {inf?.dct_aproximada && <><dt>Aviso</dt><dd>coeficientes DCT aproximados (sin jpegio)</dd></>}
        </dl>
        {doc.analisis.length > 1 && (
          <>
            <h4>Análisis anteriores</h4>
            <ol className="historial">
              {doc.analisis.slice(0, -1).reverse().map(a => (
                <li key={a.id}><span>{fecha(a.creado_en)}</span><span>{a.decision}</span><span>{puntaje(a.doc_score)}</span><span className="tenue partible">{a.model_version}</span></li>
              ))}
            </ol>
          </>
        )}
        <Auditoria id={doc.id} />
      </details>
    </>
  )
}

function resumenPreproceso(p) {
  if (!p) return '—'
  const partes = []
  if (p.formato_original !== 'jpeg') partes.push(`${p.formato_original.toUpperCase()} convertido a JPEG ${p.calidad_jpeg}`)
  if (p.enderezado) partes.push('enderezado')
  if (p.reescalado) partes.push(`reducido ×${p.reescalado}`)
  return partes.length ? partes.join(', ') : 'ninguno: se analizó el archivo original'
}

function Reanalizar({ doc, onCambio }) {
  const [modo, setModo] = useState(doc.opciones?.modo_contexto || 'rescore')
  const [alpha, setAlpha] = useState(doc.opciones?.alpha ?? 0.5)
  const [estado, setEstado] = useState(null)
  const enviar = async () => {
    setEstado('enviando')
    try { await api.reanalizar(doc.id, { modo_contexto: modo, alpha }); setEstado(null); onCambio() }
    catch (e) { setEstado(e.message) }
  }
  return (
    <details className="bloque plegable">
      <summary>Volver a analizar</summary>
      <label className="campo">
        <span>Uso del contexto</span>
        <select value={modo} onChange={e => setModo(e.target.value)}>
          {Object.entries(MODO_CONTEXTO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      {modo === 'rescore' && (
        <label className="campo">
          <span>Peso del contexto al ordenar: {alpha.toFixed(2).replace('.', ',')}</span>
          <input type="range" min="0.3" max="0.7" step="0.05" value={alpha} onChange={e => setAlpha(Number(e.target.value))} />
        </label>
      )}
      <button className="boton" onClick={enviar} disabled={estado === 'enviando'}>Volver a analizar</button>
      {estado && estado !== 'enviando' && <p className="error-linea">{estado}</p>}
      <p className="nota">El nuevo análisis se guarda junto al anterior; ninguno se borra.</p>
    </details>
  )
}

function Auditoria({ id }) {
  const [eventos, setEventos] = useState(null)
  return (
    <>
      <h4>Registro de eventos</h4>
      {eventos === null
        ? <button className="boton fantasma" onClick={() => api.auditoria(id).then(setEventos)}>Mostrar registro</button>
        : <ol className="historial">
            {eventos.map(e => (
              <li key={e.id}><span>{fecha(e.creado_en)}</span><span>{EVENTO[e.evento] || e.evento}</span>
                <span className="tenue">{e.detalle?.decision || e.detalle?.dictamen || e.detalle?.codigo || ''}</span></li>
            ))}
          </ol>}
    </>
  )
}

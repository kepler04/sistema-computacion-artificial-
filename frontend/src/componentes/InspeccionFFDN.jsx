import { useEffect, useState } from 'react'
import { api } from '../api.js'

// Procesamiento interno de la red FFDN, nivel por nivel: lo que entra a la red (RGB normalizado, coeficientes DCT,
// tabla de cuantización), cómo recorre la imagen (mosaicos), lo que sale (mapa de probabilidad por píxel), la máscara,
// las regiones y el módulo de contexto, con tiempos y memoria. Sirve para auditar y explicar: NO cambia el veredicto.
export default function InspeccionFFDN({ doc }) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState(null)
  const [cargando, setCargando] = useState(true)
  const [subiendo, setSubiendo] = useState(false)

  useEffect(() => {
    let vivo = true
    setCargando(true); setError(null)
    api.inspeccion(doc.id)
      .then(d => { if (vivo) setDatos(d) })
      .catch(e => { if (vivo) setError(e.message) })
      .finally(() => { if (vivo) setCargando(false) })
    return () => { vivo = false }
  }, [doc.id, doc.sha256_jpeg])

  const conReferencia = async (archivo) => {
    if (!archivo) return
    setSubiendo(true); setError(null)
    try { setDatos(await api.inspeccionConReferencia(doc.id, archivo)) } catch (e) { setError(e.message) } finally { setSubiendo(false) }
  }

  if (cargando) return <p className="tenue"><span className="girando" aria-hidden="true" /> Pidiendo a la Capa 4 sus niveles internos (repite el paso por la red)…</p>
  if (error && !datos) return <p className="tenue">No disponible: {error}</p>

  const r = datos.resumen, c = datos.captura, f = datos.figuras
  const mosaico = r.mosaicos > 1 ? `mosaico 1 de ${r.mosaicos} (${r.lado_mosaico}×${r.lado_mosaico} px)` : `imagen completa (${r.ancho_con_relleno}×${r.alto_con_relleno} px)`

  return (
    <div className="ffdn">
      <p className="nota">
        Se repite el análisis con las mismas funciones, pesos y umbrales de la Capa 4 y se muestra cada nivel intermedio. FFDN recibe tres cosas:
        la imagen RGB normalizada, los coeficientes DCT del JPEG y su tabla de cuantización (QT). Los bordes y el residuo son inspecciones que
        <strong> no</strong> entran a la red. Las puntuaciones por píxel no son la probabilidad de que el documento sea un fraude.
        {r.dct_aproximada && <strong> Atención: los coeficientes DCT de esta ejecución son aproximados.</strong>}
      </p>

      <h4>4.1 · Documento y condiciones de captura</h4>
      <div className="informe-figuras tres">
        <Fig src={f.captura_rgb} pie="Imagen analizada (RGB)" />
        <Fig src={f.captura_bordes} pie="Bordes (Canny): inspección, no entra a la red" />
        <Fig src={f.captura_residuo95} pie="Residuo al recomprimir a JPEG 95, ×15: inspección" />
      </div>
      <Valores filas={[
        ['Tamaño', `${c.ancho}×${c.alto} px · ${n(c.megapixeles, 2)} MP · ${(c.bytes / 1024).toFixed(0)} KB`],
        ['SHA-256 de lo analizado', <span className="mono partible">{c.sha256_analizado}</span>],
        ['Tabla de cuantización', `${c.qt_procedencia} · mínimo ${c.qt_min}, máximo ${c.qt_max} · calidad JPEG estimada ${c.calidad_jpeg_estimada ?? '—'}`],
        ['Luminancia media · contraste', `${n(c.luminancia_media, 1)} · desviación ${n(c.contraste_desviacion, 1)}`],
        ['Nitidez (varianza del laplaciano)', n(c.nitidez_varianza_laplaciano, 1)],
        ['Ruido (desviación del residuo)', n(c.ruido_desviacion, 2)],
        ['Residuo de rejilla 8×8', n(c.residuo_rejilla_8x8, 3)],
        ['Residuo mediana absoluto', n(c.residuo_mediana_absoluto, 2)],
        ['Residuo JPEG 95 medio', n(c.residuo_JPEG95_medio, 4)],
        ['Fracción de bordes', `${n(100 * c.fraccion_bordes, 2)} %`],
        ['Iluminación media · rango', `${n(c.iluminacion_media, 1)} · ${n(c.iluminacion_rango, 1)}`],
        ['Captura degradada', c.captura_degradada ? 'sí (se aplica el umbral para capturas degradadas)' : 'no'],
      ]} />

      <h4>4.2 · Entradas que SÍ recibe FFDN</h4>
      <p className="nota">Se muestran sobre el {mosaico}. La tabla QT entra a la red por un embedding de 64 valores (recortada a 0–63); los coeficientes DCT se toman en valor absoluto y se limitan a 0–20.</p>
      <div className="informe-figuras tres">
        <Fig src={f.entrada_mosaico} pie={`Entrada RGB: ${mosaico}`} />
        <Fig src={f.entrada_luminancia} pie="Luminancia (Y), el canal del que salen los coeficientes DCT" />
        <Fig src={f.entrada_dct_log} pie="Magnitud DCT por bloque 8×8: log(1 + |coef × QT|)" escala="magma" />
        <Fig src={f.entrada_dct_cuantizada} pie="Entrada DCT: |coeficiente cuantizado| limitado a 0–20" escala="viridis" min="0" max="20" />
        <Fig src={f.entrada_qt} pie="Tabla de cuantización que usa la red (8×8)" />
        <Fig src={f.entrada_histograma} pie="Entrada RGB normalizada: (RGB/255 − media) / desvío, por canal" />
      </div>

      <h4>4.3 · Recorrido en mosaicos e inspección contextual</h4>
      <div className="informe-figuras">
        <Fig src={f.mosaicos} pie={r.mosaicos > 1 ? `${r.mosaicos} mosaicos de ${r.lado_mosaico} px, solape ${r.solape} px: ${r.union}` : r.union} />
        <Fig src={f.contexto_z} pie={`Contexto: anomalía z robusta de ${r.regiones_texto} zonas de texto frente a texto comparable del mismo documento. Gris = sin texto. No modifica el mapa de FFDN.`} escala="magma" min="0" max="6" />
      </div>

      <h4>4.4 · Salida: mapa, máscara y regiones</h4>
      <div className="informe-figuras">
        <Fig src={f.mapa_probabilidad} pie={`Mapa FFDN: probabilidad por píxel (softmax con temperatura ${n(r.temperatura, 2)})`} escala="magma" min="0" max="1" />
        <Fig src={f.mascara_cruda} pie={`Máscara cruda: píxeles con probabilidad > ${n(r.umbral_pixel, 2)} (umbral de píxel)`} />
        <Fig src={f.mascara_final} pie={`Máscara final: regiones de al menos ${r.area_minima} px${r.contexto_modifica_mascara ? ', tras el contexto' : ' (el contexto no la cambia)'}`} />
        <Fig src={f.regiones} pie="Regiones para revisión visual" />
      </div>
      {datos.regiones.length > 0 ? (
        <table className="tabla-informe tabla-ancha">
          <thead><tr><th>Región</th><th>x, y, ancho, alto</th><th>Área</th><th>% página</th><th>p media</th><th>p máx.</th><th>Contexto</th><th>z mediana</th><th>Píxeles con contexto</th><th>Puntuación final</th></tr></thead>
          <tbody>{datos.regiones.map(g => (
            <tr key={g.region} className={g.detector >= r.umbral_documento ? 'fila-sospechosa' : ''}>
              <td>{g.region}</td><td className="mono">{g.x}, {g.y}, {g.ancho}, {g.alto}</td><td>{g.area_pixeles.toLocaleString('es-ES')} px</td>
              <td>{n(g.area_pagina_pct, 3)}</td><td>{n(g.p_media, 3)}</td><td>{n(g.p_max, 3)}</td><td>{g.contexto == null ? '—' : n(g.contexto, 3)}</td>
              <td>{g.z_contextual_mediana == null ? '—' : n(g.z_contextual_mediana, 2)}</td><td>{g.pixeles_contexto_disponible.toLocaleString('es-ES')}</td><td>{n(g.puntuacion_final, 3)}</td>
            </tr>
          ))}</tbody>
        </table>
      ) : <p className="tenue">Ningún grupo de píxeles superó el umbral de píxel con el área mínima.</p>}

      <h4>4.5 · Resumen de la inferencia</h4>
      <Valores filas={[
        ['Modelo', <span className="mono partible">{r.modelo}</span>],
        ['Ejecución', `${r.dispositivo === 'cuda' ? 'GPU (CUDA)' : r.dispositivo}${r.pico_gpu_gib != null ? ` · pico de memoria ${n(r.pico_gpu_gib, 2)} GiB` : ''}`],
        ['Tamaño analizado', `${r.ancho}×${r.alto} px (con relleno a múltiplo de 32: ${r.ancho_con_relleno}×${r.alto_con_relleno})`],
        ['Mosaicos', r.mosaicos > 1 ? `${r.mosaicos} de ${r.lado_mosaico} px, solape ${r.solape} px (sin mosaicos hasta ${r.lado_max_sin_mosaicos} px)` : `una sola pasada (hasta ${r.lado_max_sin_mosaicos} px)`],
        ['Unión de mosaicos', r.union],
        ['Calibración', `temperatura ${n(r.temperatura, 2)} · umbral de píxel ${n(r.umbral_pixel, 2)} · umbral del documento ${n(r.umbral_documento, 3)} · área mínima ${r.area_minima} px`],
        ['Probabilidad por píxel', `máxima ${n(r.probabilidad_maxima_pixel, 4)} · media ${n(r.probabilidad_media_pixel, 4)}`],
        ['Máscara cruda', `${r.pixeles_marcados_crudos.toLocaleString('es-ES')} píxeles (${n(r.area_marcada_cruda_pct, 3)} % de la página) en ${r.componentes_crudos} ${r.componentes_crudos === 1 ? 'componente' : 'componentes'}`],
        ['Máscara final', `${r.pixeles_marcados_finales.toLocaleString('es-ES')} píxeles (${n(r.area_final_pct, 3)} %) en ${r.regiones_finales} ${r.regiones_finales === 1 ? 'región' : 'regiones'}`],
        ['Contexto', `modo ${r.modo_contexto}${r.alpha != null ? `, α = ${n(r.alpha, 2)}` : ''}${r.zcut != null ? `, corte z ${n(r.zcut, 2)}` : ''} · cubre el ${n(r.contexto_cobertura_pct, 1)} % de la página · ${r.contexto_modifica_mascara ? 'modifica' : 'no modifica'} la máscara`],
        ['Puntuación del documento', <><strong>{n(r.doc_score, 3)}</strong> frente al umbral {n(r.umbral_documento, 3)} → <strong className={r.decision === 'REVISAR' ? 'texto-rojo' : ''}>{r.decision === 'REVISAR' ? 'a revisión' : 'sin evidencia'}</strong></>],
      ]} />

      <h4>4.6 · Tiempos por etapa</h4>
      <table className="tabla-informe tabla-tiempos">
        <tbody>
          {datos.tiempos.map(t => <tr key={t.etapa}><td>{t.etapa}</td><td>{n(t.segundos, 3)} s</td></tr>)}
          <tr className="total"><td>Total de la inspección</td><td>{n(datos.tiempos.reduce((a, t) => a + t.segundos, 0), 3)} s</td></tr>
        </tbody>
      </table>

      <h4>4.7 · Comparación con la máscara de referencia</h4>
      {datos.metricas ? (
        <>
          <div className="informe-figuras tres">
            <Fig src={f.referencia} pie="Referencia (dónde se alteró de verdad)" />
            <Fig src={f.mascara_cruda} pie="Predicción cruda de FFDN" />
            <Fig src={f.comparacion} pie={<>Verde = acierto · <span className="texto-rojo">rojo = marca falsa</span> · azul = alteración omitida</>} />
          </div>
          <table className="tabla-informe tabla-ancha">
            <thead><tr><th>Máscara</th><th>F1</th><th>IoU</th><th>Precisión</th><th>Recobrado</th><th>VP</th><th>FP</th><th>FN</th><th>VN</th><th>Píxeles de referencia</th><th>Área falsa</th></tr></thead>
            <tbody>{datos.metricas.map(m => (
              <tr key={m.mascara}><td>{m.mascara}</td><td><strong>{n(m.F1, 3)}</strong></td><td><strong>{n(m.IoU, 3)}</strong></td><td>{n(m.precision, 3)}</td><td>{n(m.recall, 3)}</td>
                <td>{m.TP.toLocaleString('es-ES')}</td><td>{m.FP.toLocaleString('es-ES')}</td><td>{m.FN.toLocaleString('es-ES')}</td><td>{m.TN.toLocaleString('es-ES')}</td>
                <td>{m.GT_pixeles.toLocaleString('es-ES')}</td><td>{n(m.falsa_area_pct, 4)} %</td></tr>
            ))}</tbody>
          </table>
          <p className="nota">F1 e IoU de la clase «alterado» en esta sola imagen, con los umbrales ya fijados (no se eligieron mirando esta máscara). Una imagen ilustra el proceso; la precisión del modelo se mide en un conjunto de prueba.</p>
        </>
      ) : <p className="tenue">Si tienes la máscara real de este documento (PNG en blanco y negro, blanco = alterado), súbela para medir F1 e IoU.</p>}
      <label className="boton no-imprimir subir-referencia">
        {subiendo ? 'Comparando…' : datos.metricas ? 'Comparar con otra máscara' : 'Subir máscara de referencia'}
        <input type="file" accept="image/png,image/jpeg" hidden disabled={subiendo} onChange={e => { conReferencia(e.target.files[0]); e.target.value = '' }} />
      </label>
      {error && <p className="error-linea">{error}</p>}
    </div>
  )
}

const ESCALAS = {
  magma: 'linear-gradient(90deg, #000004, #3b0f70, #8c2981, #de4968, #fe9f6d, #fcfdbf)',
  viridis: 'linear-gradient(90deg, #440154, #3b528b, #21918c, #5ec962, #fde725)',
}

function Fig({ src, pie, escala, min, max }) {
  if (!src) return null
  return (
    <figure className="informe-figura">
      <img src={src} alt={typeof pie === 'string' ? pie : ''} loading="lazy" />
      {escala && (
        <div className="escala-color" aria-hidden="true">
          <span>{min ?? 'bajo'}</span><i style={{ background: ESCALAS[escala] }} /><span>{max ?? 'alto'}</span>
        </div>
      )}
      <figcaption>{pie}</figcaption>
    </figure>
  )
}

function Valores({ filas }) {
  return <dl className="datos informe-datos">{filas.map(([k, v]) => <Fila key={k} k={k} v={v} />)}</dl>
}
const Fila = ({ k, v }) => <><dt>{k}</dt><dd>{v}</dd></>

function n(v, d = 3) {
  if (v == null || Number.isNaN(v)) return '—'
  return Number(v).toLocaleString('es-ES', { minimumFractionDigits: d, maximumFractionDigits: d })
}

// Cliente de la API del sistema (backend FastAPI, capas 1-3 y 5).

async function pedir(ruta, opciones = {}) {
  const r = await fetch(`/api${ruta}`, opciones)
  let cuerpo = null
  try { cuerpo = await r.json() } catch { /* respuesta sin cuerpo JSON */ }
  if (!r.ok) {
    const d = cuerpo?.detail
    const mensaje = typeof d === 'string' ? d : d?.mensaje || (Array.isArray(d) ? d.map(e => e.msg).join('; ') : `Error HTTP ${r.status}`)
    const err = new Error(mensaje)
    err.codigo = d?.codigo
    throw err
  }
  return cuerpo
}

const json = (cuerpo) => ({ method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(cuerpo) })

export const api = {
  salud: () => pedir('/salud'),
  estadisticas: () => pedir('/estadisticas'),
  listar: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))
    return pedir(`/documentos?${q}`)
  },
  detalle: (id) => pedir(`/documentos/${id}`),
  auditoria: (id) => pedir(`/documentos/${id}/auditoria`),
  inspeccion: (id) => pedir(`/documentos/${id}/inspeccion`),
  inspeccionConReferencia: (id, mascara) => {
    const f = new FormData()
    f.append('mascara', mascara)
    return pedir(`/documentos/${id}/inspeccion`, { method: 'POST', body: f })
  },
  revisar: (id, cuerpo) => pedir(`/documentos/${id}/revision`, json(cuerpo)),
  reanalizar: (id, cuerpo) => pedir(`/documentos/${id}/reanalizar`, json(cuerpo)),
  subir: (archivo, campos) => {
    const f = new FormData()
    f.append('archivo', archivo)
    Object.entries(campos).forEach(([k, v]) => v !== undefined && v !== null && f.append(k, v))
    return pedir('/documentos', { method: 'POST', body: f })
  },
  // tickets de reclamo: llegan solos (canal del cliente); el revisor los lista, los abre y los responde
  tickets: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''))
    return pedir(`/tickets?${q}`)
  },
  ticket: (id) => pedir(`/tickets/${id}`),
  responder: (id, cuerpo) => pedir(`/tickets/${id}/responder`, json(cuerpo)),
  // El hash va en la URL: el navegador guarda estas imágenes en caché, y si la base se reinicia los números se repiten.
  urlImagen: (doc) => `/api/documentos/${doc.id}/imagen?v=${doc.sha256_jpeg}`,
  urlOriginal: (doc) => `/api/documentos/${doc.id}/original?v=${doc.sha256_original}`,
  calibracion: () => pedir('/calibracion'),
  urlCalibracionCsv: () => '/api/calibracion.csv',
  urlVista: (doc, tipo) => `/api/documentos/${doc.id}/vista/${tipo}?v=${doc.sha256_jpeg}`,
  urlMascara: (doc, analisisId) => `/api/documentos/${doc.id}/mascara?v=${doc.sha256_jpeg}${analisisId ? `&analisis_id=${analisisId}` : ''}`,
}

// Capa 1 · hash en la captura: se calcula en el navegador antes de enviar, y la ingesta lo verifica.
export async function sha256Archivo(archivo) {
  if (!globalThis.crypto?.subtle) return null   // fuera de un contexto seguro (http no local) no hay WebCrypto
  const buf = await archivo.arrayBuffer()
  const h = await crypto.subtle.digest('SHA-256', buf)
  return [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, '0')).join('')
}

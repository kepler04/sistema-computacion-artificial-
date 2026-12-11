import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { DECISION, DICTAMEN, ESTADO, fecha, puntaje } from '../textos.js'

const VISTAS = [
  { id: 'pendientes', texto: 'Por revisar', params: { decision: 'REVISAR', revisado: false } },
  { id: 'todos', texto: 'Todos', params: {} },
  { id: 'revisados', texto: 'Con dictamen', params: { revisado: true } },
  { id: 'error', texto: 'No analizables', params: { estado: 'ERROR' } },
]

export default function Bandeja({ seleccion, onElegir, version }) {
  const [vista, setVista] = useState('pendientes')
  const [busqueda, setBusqueda] = useState('')
  const [datos, setDatos] = useState(null)
  const [stats, setStats] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let vivo = true
    let temporizador
    const params = { ...VISTAS.find(v => v.id === vista).params, q: busqueda.trim() || undefined }
    const cargar = async () => {
      try {
        const [lista, e] = await Promise.all([api.listar(params), api.estadisticas()])
        if (!vivo) return
        setDatos(lista); setStats(e); setError(null)
        const enProceso = (e.por_estado?.EN_COLA || 0) + (e.por_estado?.ANALIZANDO || 0)
        temporizador = setTimeout(cargar, enProceso ? 2500 : 15000)
      } catch (err) {
        if (!vivo) return
        setError(err.message)
        temporizador = setTimeout(cargar, 5000)
      }
    }
    const retardo = setTimeout(cargar, busqueda ? 250 : 0)
    return () => { vivo = false; clearTimeout(retardo); clearTimeout(temporizador) }
  }, [vista, busqueda, version])

  const conteo = (id) => {
    if (!stats) return null
    if (id === 'pendientes') return stats.revisar_pendientes
    if (id === 'todos') return stats.total
    if (id === 'error') return stats.por_estado?.ERROR || 0
    return Object.values(stats.dictamenes || {}).reduce((a, b) => a + b, 0)
  }
  const enCola = stats ? (stats.por_estado?.EN_COLA || 0) + (stats.por_estado?.ANALIZANDO || 0) : 0

  return (
    <nav className="bandeja" aria-label="Bandeja de documentos">
      <div className="vistas" role="tablist">
        {VISTAS.map(v => (
          <button key={v.id} role="tab" aria-selected={vista === v.id} className={`vista ${vista === v.id ? 'activa' : ''}`}
                  onClick={() => setVista(v.id)}>
            {v.texto}<span className="conteo">{conteo(v.id) ?? ''}</span>
          </button>
        ))}
      </div>
      <input className="buscar" type="search" placeholder="Buscar por código, archivo o hash" value={busqueda}
             onChange={e => setBusqueda(e.target.value)} aria-label="Buscar documentos" />
      {enCola > 0 && <p className="cola-aviso"><span className="girando" aria-hidden="true" />{enCola} en análisis</p>}
      {error && <p className="error-linea">No se pudo cargar la bandeja: {error}</p>}

      <ol className="lista">
        {datos?.documentos.map(d => <Fila key={d.id} d={d} activa={d.id === seleccion} onElegir={onElegir} />)}
      </ol>
      {datos && datos.documentos.length === 0 && (
        <p className="lista-vacia">
          {vista === 'pendientes' ? 'No hay documentos esperando dictamen.' : 'Ningún documento coincide.'}
        </p>
      )}
    </nav>
  )
}

function Fila({ d, activa, onElegir }) {
  const a = d.ultimo_analisis
  const procesando = d.estado === 'EN_COLA' || d.estado === 'ANALIZANDO'
  const dec = a && !procesando ? DECISION[a.decision] : null
  const dic = d.ultima_revision ? DICTAMEN[d.ultima_revision.dictamen] : null
  return (
    <li>
      <button className={`fila ${activa ? 'activa' : ''} ${dec ? `tono-${dec.tono}` : ''}`} onClick={() => onElegir(d.id)}
              aria-current={activa ? 'true' : undefined}>
        <span className="fila-id">{d.doc_id}</span>
        <span className="fila-puntaje">{procesando ? '' : a?.decision === 'ERROR' ? '' : puntaje(a?.doc_score)}</span>
        <span className="fila-archivo">{d.nombre_archivo}</span>
        <span className="fila-estado">
          {procesando ? <><span className="girando" aria-hidden="true" />{ESTADO[d.estado]}</> : dec?.texto || ESTADO[d.estado]}
          {a?.captura_degradada && !procesando && <span className="marca-degradada" title="Captura degradada: el veredicto es menos fiable">captura degradada</span>}
        </span>
        <span className="fila-pie">
          {dic ? <span className={`dictamen tono-${dic.tono}`}>{dic.texto}</span> : <span className="tenue">{fecha(d.creado_en)}</span>}
        </span>
      </button>
    </li>
  )
}

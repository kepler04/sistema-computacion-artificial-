import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { CANAL, DECISION, ESTADO, RESOLUCION, fecha, puntaje } from '../textos.js'

// Bandeja de reclamos. Pendientes en orden de llegada (el más antiguo primero); Atendidos es el historial.
const VISTAS = [
  { id: 'ABIERTO', texto: 'Pendientes' },
  { id: 'RESPONDIDO', texto: 'Atendidos' },
]

export default function BandejaTickets({ seleccion, onElegir, version }) {
  const [vista, setVista] = useState('ABIERTO')
  const [busqueda, setBusqueda] = useState('')
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let vivo = true
    let temporizador
    const cargar = async () => {
      try {
        const lista = await api.tickets({ estado: vista, q: busqueda.trim() || undefined })
        if (!vivo) return
        setDatos(lista); setError(null)
        const enProceso = lista.tickets.some(t => ['EN_COLA', 'ANALIZANDO'].includes(t.documento.estado))
        temporizador = setTimeout(cargar, enProceso ? 2500 : 10000)   // también para ver llegar tickets nuevos
      } catch (err) {
        if (!vivo) return
        setError(err.message)
        temporizador = setTimeout(cargar, 5000)
      }
    }
    const retardo = setTimeout(cargar, busqueda ? 250 : 0)
    return () => { vivo = false; clearTimeout(retardo); clearTimeout(temporizador) }
  }, [vista, busqueda, version])

  return (
    <nav className="bandeja" aria-label="Bandeja de tickets">
      <div className="vistas" role="tablist">
        {VISTAS.map(v => (
          <button key={v.id} role="tab" aria-selected={vista === v.id} className={`vista ${vista === v.id ? 'activa' : ''}`}
                  onClick={() => setVista(v.id)}>
            {v.texto}<span className="conteo">{datos?.conteos?.[v.id] ?? (datos ? 0 : '')}</span>
          </button>
        ))}
      </div>
      <input className="buscar" type="search" placeholder="Buscar por ticket, cliente, correo o motivo" value={busqueda}
             onChange={e => setBusqueda(e.target.value)} aria-label="Buscar tickets" />
      {error && <p className="error-linea">No se pudo cargar la bandeja: {error}</p>}

      <ol className="lista">
        {datos?.tickets.map(t => <FilaTicket key={t.id} t={t} activa={t.id === seleccion} onElegir={onElegir} />)}
      </ol>
      {datos && datos.tickets.length === 0 && (
        <p className="lista-vacia">
          {busqueda ? 'Ningún ticket coincide.' : vista === 'ABIERTO' ? 'No hay reclamos pendientes. Los nuevos aparecen aquí solos.' : 'Todavía no se ha atendido ningún ticket.'}
        </p>
      )}
    </nav>
  )
}

function FilaTicket({ t, activa, onElegir }) {
  const d = t.documento
  const a = d.ultimo_analisis
  const procesando = d.estado === 'EN_COLA' || d.estado === 'ANALIZANDO'
  const dec = a && !procesando ? DECISION[a.decision] : null
  const res = t.resolucion ? RESOLUCION[t.resolucion] : null
  return (
    <li>
      <button className={`fila ${activa ? 'activa' : ''} ${!res && dec ? `tono-${dec.tono}` : ''}`} onClick={() => onElegir(t.id)}
              aria-current={activa ? 'true' : undefined}>
        <span className="fila-id">{t.codigo}</span>
        <span className="fila-puntaje">{res || procesando || a?.decision === 'ERROR' ? '' : puntaje(a?.doc_score)}</span>
        <span className="fila-archivo">{t.cliente_nombre} · {CANAL[t.canal] || t.canal}</span>
        <span className="fila-motivo">{t.motivo}</span>
        <span className="fila-estado">
          {res
            ? <span className={`dictamen tono-${res.tono}`}>{res.texto}</span>
            : procesando ? <><span className="girando" aria-hidden="true" />Boleta: {ESTADO[d.estado].toLowerCase()}</>
              : <>Boleta: {(dec?.texto || ESTADO[d.estado]).toLowerCase()}</>}
          {a?.captura_degradada && !procesando && !res && <span className="marca-degradada">captura degradada</span>}
        </span>
        <span className="fila-pie tenue">
          {res ? `respondido por ${t.revisor}, ${fecha(t.respondido_en)}` : `llegó ${fecha(t.creado_en)}`}
        </span>
      </button>
    </li>
  )
}

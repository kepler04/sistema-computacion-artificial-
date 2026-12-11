import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import Bandeja from './componentes/Bandeja.jsx'
import BandejaTickets from './componentes/BandejaTickets.jsx'
import Detalle from './componentes/Detalle.jsx'
import DetalleTicket from './componentes/DetalleTicket.jsx'
import Subir from './componentes/Subir.jsx'
import EstadoServicio from './componentes/EstadoServicio.jsx'
import Calibracion from './componentes/Calibracion.jsx'
import InformeAuditoria from './componentes/InformeAuditoria.jsx'

// Navegación por hash, para poder compartir el enlace:
//   #/tickets  #/ticket/5      reclamos de clientes (la entrada principal)
//   #/documentos  #/doc/17     todos los documentos, también los que sube el revisor
//   #/calibracion              el umbral de la Capa 4 frente a los dictámenes
//   #/auditoria/17             informe de auditoría técnica de un documento (se abre al subir uno)
function rutaDesdeHash() {
  const h = window.location.hash
  let m
  if ((m = h.match(/^#\/ticket\/(\d+)/))) return { seccion: 'tickets', id: Number(m[1]) }
  if ((m = h.match(/^#\/doc\/(\d+)/))) return { seccion: 'documentos', id: Number(m[1]) }
  if ((m = h.match(/^#\/auditoria\/(\d+)/))) return { seccion: 'auditoria', id: Number(m[1]) }
  if (h.startsWith('#/documentos')) return { seccion: 'documentos', id: null }
  if (h.startsWith('#/calibracion')) return { seccion: 'calibracion', id: null }
  return { seccion: 'tickets', id: null }
}

export default function App() {
  const [ruta, setRuta] = useState(rutaDesdeHash)
  const [subiendo, setSubiendo] = useState(false)
  const [salud, setSalud] = useState(null)
  const [version, setVersion] = useState(0)   // fuerza recargar bandeja y detalle tras una acción

  useEffect(() => {
    const alCambiar = () => setRuta(rutaDesdeHash())
    window.addEventListener('hashchange', alCambiar)
    return () => window.removeEventListener('hashchange', alCambiar)
  }, [])

  useEffect(() => {
    let vivo = true
    const consultar = () => api.salud().then(s => vivo && setSalud(s)).catch(() => vivo && setSalud({ caido: true }))
    consultar()
    const t = setInterval(consultar, 15000)
    return () => { vivo = false; clearInterval(t) }
  }, [])

  const elegirDoc = useCallback((id) => { window.location.hash = id ? `#/doc/${id}` : '#/documentos' }, [])
  const elegirTicket = useCallback((id) => { window.location.hash = id ? `#/ticket/${id}` : '#/tickets' }, [])
  const refrescar = useCallback(() => setVersion(v => v + 1), [])
  const { seccion, id } = ruta

  return (
    <div className="app">
      <header className="barra">
        <h1 className="marca">
          <svg viewBox="0 0 32 32" aria-hidden="true"><rect x="7" y="3" width="18" height="26" rx="1.5" fill="#FBFCFB" stroke="currentColor" strokeWidth="2" /><path d="M11 10h10M11 15h10M11 20h6" stroke="currentColor" strokeWidth="2" /><rect x="15" y="17" width="9" height="6" fill="none" stroke="#E2525A" strokeWidth="2.4" /></svg>
          Revisión de comprobantes
        </h1>
        <nav className="secciones" aria-label="Secciones">
          <a href="#/tickets" aria-current={seccion === 'tickets' ? 'page' : undefined}>Tickets de reclamo</a>
          <a href="#/documentos" aria-current={seccion === 'documentos' || seccion === 'auditoria' ? 'page' : undefined}>Documentos</a>
          <a href="#/calibracion" aria-current={seccion === 'calibracion' ? 'page' : undefined}>Calibración</a>
        </nav>
        <EstadoServicio salud={salud} />
        <button className="boton primario" onClick={() => setSubiendo(true)}>Subir comprobante</button>
      </header>

      <main className={`cuerpo ${seccion === 'auditoria' ? 'informe-solo' : id ? 'con-detalle' : ''}`}>
        {seccion === 'auditoria'
          ? <InformeAuditoria key={id} id={id} salud={salud} onCambio={refrescar}
                              onAbrirMesa={() => elegirDoc(id)} onCerrar={() => elegirDoc(null)} />
          : seccion === 'calibracion' ? <Calibracion version={version} /> : seccion === 'tickets'
          ? <>
              <BandejaTickets seleccion={id} onElegir={elegirTicket} version={version} />
              {id
                ? <DetalleTicket key={id} id={id} onCambio={refrescar} onCerrar={() => elegirTicket(null)} onElegir={elegirTicket} version={version} />
                : <section className="vacio-detalle">
                    <p>Elija un reclamo de la bandeja: verá lo que dice el cliente, su boleta con las zonas sospechosas y podrá responderle.</p>
                    <p className="tenue">Los tickets llegan solos y se atienden por orden de llegada. La boleta se analiza apenas entra.</p>
                  </section>}
            </>
          : <>
              <Bandeja seleccion={id} onElegir={elegirDoc} version={version} />
              {id
                ? <Detalle key={id} id={id} onCambio={refrescar} onCerrar={() => elegirDoc(null)} version={version} />
                : <section className="vacio-detalle">
                    <p>Elija un documento de la bandeja para ver dónde sospecha el sistema que fue alterado.</p>
                    <p className="tenue">Los que van a revisión aparecen primero, ordenados por puntuación.</p>
                  </section>}
            </>}
      </main>

      {subiendo && <Subir onCerrar={() => setSubiendo(false)} onSubido={(doc) => { setSubiendo(false); refrescar(); window.location.hash = `#/auditoria/${doc.id}` }} />}
    </div>
  )
}

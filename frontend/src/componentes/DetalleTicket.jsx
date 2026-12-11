import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import Detalle from './Detalle.jsx'

// Un reclamo: lo que dice el cliente, su boleta en la mesa de luz y la respuesta. Al responder, ofrece el siguiente.
export default function DetalleTicket({ id, onCambio, onCerrar, onElegir, version }) {
  const [ticket, setTicket] = useState(null)
  const [error, setError] = useState(null)
  const [siguiente, setSiguiente] = useState(undefined)   // undefined: aún no se buscó; null: no quedan

  const cargar = useCallback(async () => {
    try {
      const t = await api.ticket(id)
      setTicket(t); setError(null)
      if (t.estado !== 'ABIERTO') {
        const pendientes = await api.tickets({ estado: 'ABIERTO' })
        setSiguiente(pendientes.tickets.find(x => x.id !== id)?.id ?? null)
      }
    } catch (e) { setError(e.message) }
  }, [id])

  useEffect(() => { cargar() }, [cargar, version])

  const respondido = useCallback(() => { cargar(); onCambio() }, [cargar, onCambio])

  if (error) return <section className="detalle"><p className="error-linea">No se pudo abrir el ticket: {error}</p></section>
  if (!ticket) return <section className="detalle"><p className="tenue">Cargando…</p></section>

  const pie = ticket.estado !== 'ABIERTO' && siguiente !== undefined && (
    <p className="franja info siguiente">
      {siguiente
        ? <>Reclamo atendido. <button className="boton primario" onClick={() => onElegir(siguiente)}>Siguiente ticket pendiente →</button></>
        : 'Reclamo atendido. No quedan tickets pendientes.'}
    </p>
  )
  return <Detalle id={ticket.documento_id} ticket={ticket} onTicketCambio={respondido} pieTicket={pie}
                  onCambio={onCambio} onCerrar={onCerrar} version={version} />
}

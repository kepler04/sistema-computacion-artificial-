import { CANAL, fecha } from '../textos.js'

// Lo que escribió el cliente al reclamar.
export default function TarjetaTicket({ ticket }) {
  return (
    <section className="tarjeta-ticket" aria-label={`Reclamo ${ticket.codigo}`}>
      <header>
        <strong>{ticket.codigo}</strong>
        <span>{ticket.cliente_nombre}</span>
        <span className="tenue partible">{ticket.cliente_email}</span>
        <span className="tenue">por {CANAL[ticket.canal] || ticket.canal}, {fecha(ticket.creado_en)}</span>
      </header>
      <blockquote>{ticket.motivo}</blockquote>
    </section>
  )
}

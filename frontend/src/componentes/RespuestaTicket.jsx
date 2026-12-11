import { useState } from 'react'
import { api } from '../api.js'
import { DICTAMEN, RESOLUCION, RESOLUCION_SUGERIDA, fecha, plantillaRespuesta } from '../textos.js'

// Atender un reclamo: el revisor dictamina sobre la boleta, decide si el reclamo procede y responde al cliente.
// La decisión es siempre humana; la Capa 4 solo señala dónde mirar.
export default function RespuestaTicket({ ticket, doc, regiones, onRespondido }) {
  if (ticket.estado !== 'ABIERTO') return <Respondido ticket={ticket} />
  return <Formulario ticket={ticket} doc={doc} regiones={regiones} onRespondido={onRespondido} />
}

function Formulario({ ticket, doc, regiones, onRespondido }) {
  const [revisor, setRevisor] = useState(() => localStorage.getItem('revisor') || '')
  const [dictamen, setDictamen] = useState('')
  const [region, setRegion] = useState('')
  const [resolucion, setResolucion] = useState('')
  const [texto, setTexto] = useState('')
  const [editado, setEditado] = useState(false)   // si el revisor tocó el texto, ya no se regenera la plantilla
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState(null)

  const rehacer = (res, rev) => { if (!editado) setTexto(plantillaRespuesta(res, ticket, rev.trim())) }
  const elegirDictamen = (k) => {
    setDictamen(k)
    if (!resolucion || resolucion === RESOLUCION_SUGERIDA[dictamen]) {   // solo si no la eligió a mano
      setResolucion(RESOLUCION_SUGERIDA[k]); rehacer(RESOLUCION_SUGERIDA[k], revisor)
    }
  }
  const elegirResolucion = (k) => { setResolucion(k); rehacer(k, revisor) }

  const enviar = async (e) => {
    e.preventDefault()
    if (!resolucion) { setError('Elija si el reclamo procede.'); return }
    setEnviando(true); setError(null)
    try {
      localStorage.setItem('revisor', revisor.trim())
      await api.responder(ticket.id, {
        revisor: revisor.trim(), resolucion, respuesta: texto, dictamen: dictamen || null,
        region_confirmada: dictamen === 'ALTERADO' && region !== '' ? Number(region) : null,
      })
      onRespondido()
    } catch (err) {
      setError(err.message)
    } finally { setEnviando(false) }
  }

  return (
    <section className="bloque dictamen-bloque">
      <h3>Atender el reclamo</h3>
      <form onSubmit={enviar} className="formulario">
        <fieldset className="opciones-dictamen">
          <legend>1. ¿Qué concluye de la boleta?</legend>
          {Object.entries(DICTAMEN).map(([k, v]) => (
            <label key={k} className={`opcion tono-${v.tono} ${dictamen === k ? 'elegida' : ''}`}>
              <input type="radio" name="dictamen" value={k} checked={dictamen === k} onChange={() => elegirDictamen(k)} />
              {v.texto}
            </label>
          ))}
        </fieldset>

        {dictamen === 'ALTERADO' && regiones.length > 0 && (
          <label className="campo">
            <span>¿Qué región marca la alteración?</span>
            <select value={region} onChange={e => setRegion(e.target.value)}>
              <option value="">Ninguna de las marcadas</option>
              {regiones.map((r, i) => <option key={i} value={i}>Región {i + 1}</option>)}
            </select>
          </label>
        )}

        <fieldset className="opciones-dictamen">
          <legend>2. ¿El reclamo procede?</legend>
          {Object.entries(RESOLUCION).map(([k, v]) => (
            <label key={k} className={`opcion tono-${v.tono} ${resolucion === k ? 'elegida' : ''}`} title={v.ayuda}>
              <input type="radio" name="resolucion" value={k} checked={resolucion === k} onChange={() => elegirResolucion(k)} />
              {v.texto}
            </label>
          ))}
          {dictamen === 'ALTERADO' && resolucion === 'PROCEDE' && (
            <p className="nota">Procede aunque la boleta esté alterada: indique en el mensaje o en su criterio que la alteración no cambia el contenido (monto, fecha, productos).</p>
          )}
        </fieldset>

        <label className="campo">
          <span>Revisor</span>
          <input required value={revisor} autoComplete="name"
                 onChange={e => { setRevisor(e.target.value); if (resolucion) rehacer(resolucion, e.target.value) }} />
        </label>
        <label className="campo">
          <span>3. Respuesta para {ticket.cliente_email}</span>
          <textarea rows={9} required value={texto} placeholder="Elija una resolución para cargar la plantilla"
                    onChange={e => { setTexto(e.target.value); setEditado(true) }} />
        </label>
        {editado && resolucion && (
          <button type="button" className="boton fantasma restablecer"
                  onClick={() => { setEditado(false); setTexto(plantillaRespuesta(resolucion, ticket, revisor.trim())) }}>
            Volver a la plantilla
          </button>
        )}
        <button className="boton primario" disabled={enviando || doc.estado === 'EN_COLA' || doc.estado === 'ANALIZANDO'}>
          {enviando ? 'Enviando…' : 'Responder y enviar correo'}
        </button>
        {error && <p className="error-linea" role="alert">{error}</p>}
      </form>
    </section>
  )
}

function Respondido({ ticket }) {
  const res = RESOLUCION[ticket.resolucion]
  return (
    <section className="bloque">
      <h3>Reclamo atendido <span className={`dictamen tono-${res?.tono}`}>{res?.texto}</span></h3>
      <p className="tenue">{ticket.revisor}, {fecha(ticket.respondido_en)}</p>
      {ticket.correos?.map(c => (
        <article key={c.id} className="correo">
          <p className="correo-aviso">{c.modo === 'SIMULADO' ? 'Correo simulado: en la demo se registra pero no se envía.' : 'Correo enviado.'}</p>
          <dl className="datos">
            <dt>Para</dt><dd className="partible">{c.para}</dd>
            <dt>Asunto</dt><dd>{c.asunto}</dd>
            <dt>Fecha</dt><dd>{fecha(c.enviado_en)}</dd>
          </dl>
          <pre className="correo-cuerpo">{c.cuerpo}</pre>
        </article>
      ))}
    </section>
  )
}

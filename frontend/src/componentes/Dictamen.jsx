import { useState } from 'react'
import { api } from '../api.js'
import { DICTAMEN, fecha } from '../textos.js'

// La decisión final es siempre humana: este formulario es donde se toma.
export default function Dictamen({ doc, regiones, onRegistrado }) {
  const [revisor, setRevisor] = useState(() => localStorage.getItem('revisor') || '')
  const [dictamen, setDictamen] = useState('')
  const [region, setRegion] = useState('')
  const [comentario, setComentario] = useState('')
  const [enviando, setEnviando] = useState(false)
  const [mensaje, setMensaje] = useState(null)

  const enviar = async (e) => {
    e.preventDefault()
    if (!dictamen) { setMensaje({ tipo: 'error', texto: 'Elija un dictamen.' }); return }
    setEnviando(true); setMensaje(null)
    try {
      localStorage.setItem('revisor', revisor.trim())
      await api.revisar(doc.id, {
        revisor: revisor.trim(), dictamen, comentario: comentario || null,
        region_confirmada: dictamen === 'ALTERADO' && region !== '' ? Number(region) : null,
      })
      setDictamen(''); setRegion(''); setComentario('')
      setMensaje({ tipo: 'ok', texto: 'Dictamen registrado.' })
      onRegistrado()
    } catch (err) {
      setMensaje({ tipo: 'error', texto: err.message })
    } finally { setEnviando(false) }
  }

  return (
    <section className="bloque dictamen-bloque">
      <h3>Dictamen</h3>
      {doc.revisiones.length > 0 && (
        <ol className="revisiones">
          {doc.revisiones.map(r => (
            <li key={r.id}>
              <span className={`dictamen tono-${DICTAMEN[r.dictamen].tono}`}>{DICTAMEN[r.dictamen].texto}</span>
              <span className="tenue">{r.revisor}, {fecha(r.creado_en)}</span>
              {r.region_confirmada != null && <span className="tenue">confirma la región {r.region_confirmada + 1}</span>}
              {r.comentario && <p>{r.comentario}</p>}
            </li>
          ))}
        </ol>
      )}

      <form onSubmit={enviar} className="formulario">
        <fieldset className="opciones-dictamen">
          <legend>{doc.revisiones.length ? 'Registrar otro dictamen' : '¿Qué concluye tras revisarlo?'}</legend>
          {Object.entries(DICTAMEN).map(([k, v]) => (
            <label key={k} className={`opcion tono-${v.tono} ${dictamen === k ? 'elegida' : ''}`}>
              <input type="radio" name="dictamen" value={k} checked={dictamen === k} onChange={() => setDictamen(k)} />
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

        <label className="campo">
          <span>Comentario</span>
          <textarea rows={3} value={comentario} onChange={e => setComentario(e.target.value)}
                    placeholder="Qué vio y por qué decide así" />
        </label>
        <label className="campo">
          <span>Revisor</span>
          <input required value={revisor} onChange={e => setRevisor(e.target.value)} autoComplete="name" />
        </label>
        <button className="boton primario" disabled={enviando}>{enviando ? 'Registrando…' : 'Registrar dictamen'}</button>
        {mensaje && <p className={mensaje.tipo === 'ok' ? 'ok-linea' : 'error-linea'} role="status">{mensaje.texto}</p>}
      </form>
    </section>
  )
}

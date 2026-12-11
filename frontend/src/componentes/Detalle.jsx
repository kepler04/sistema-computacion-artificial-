import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { DECISION, ESTADO, VISTAS, bytes, fecha, puntaje, resumenParaRevisor } from '../textos.js'
import Visor from './Visor.jsx'
import Dictamen from './Dictamen.jsx'
import Tecnico from './Tecnico.jsx'
import RespuestaTicket from './RespuestaTicket.jsx'
import TarjetaTicket from './TarjetaTicket.jsx'

// ticket: si el documento es la boleta de un reclamo, se muestra el reclamo y se responde al cliente desde aquí.
export default function Detalle({ id, onCambio, onCerrar, version, ticket = null, onTicketCambio, pieTicket = null }) {
  const [doc, setDoc] = useState(null)
  const [error, setError] = useState(null)
  const [regionActiva, setRegionActiva] = useState(0)
  const [vista, setVista] = useState('foto')

  useEffect(() => {
    let vivo = true
    let t
    const cargar = async () => {
      try {
        const d = await api.detalle(id)
        if (!vivo) return
        setDoc(prev => {
          // al terminar el análisis, avisar a la bandeja
          if (prev && ['EN_COLA', 'ANALIZANDO'].includes(prev.estado) && !['EN_COLA', 'ANALIZANDO'].includes(d.estado)) onCambio()
          return d
        })
        setError(null)
        if (['EN_COLA', 'ANALIZANDO'].includes(d.estado)) t = setTimeout(cargar, 2000)
        else if (['PENDIENTE', 'LEYENDO'].includes(d.texto?.estado)) t = setTimeout(cargar, 3000)   // el lector de texto va aparte
      } catch (e) { if (vivo) setError(e.message) }
    }
    cargar()
    return () => { vivo = false; clearTimeout(t) }
  }, [id, version, onCambio])

  if (error) return <section className="detalle"><p className="error-linea">No se pudo abrir el documento: {error}</p></section>
  if (!doc) return <section className="detalle"><p className="tenue">Cargando…</p></section>

  const an = doc.analisis.at(-1)
  const inf = an?.informe
  const procesando = doc.estado === 'EN_COLA' || doc.estado === 'ANALIZANDO'
  const regiones = (!procesando && inf?.regions) || []
  const dec = an && !procesando ? DECISION[an.decision] : null

  return (
    <section className="detalle" aria-labelledby="titulo-doc">
      <header className="detalle-cabecera">
        <button className="boton fantasma volver" onClick={onCerrar} aria-label="Volver a la bandeja">← Bandeja</button>
        <div className="identidad">
          <h2 id="titulo-doc">{doc.doc_id}</h2>
          <p className="meta"><span>{doc.nombre_archivo}</span><span>{doc.ancho}×{doc.alto} px</span><span>{bytes(doc.tamano_original)}</span><span>subido {fecha(doc.creado_en)}</span>
            <a className="enlace-informe" href={`#/auditoria/${doc.id}`}>Informe de auditoría técnica</a></p>
        </div>
        <Veredicto doc={doc} an={an} dec={dec} procesando={procesando} />
      </header>
      {ticket && <TarjetaTicket ticket={ticket} />}
      {pieTicket}

      {procesando && (
        <p className="franja info"><span className="girando" aria-hidden="true" />
          {doc.estado === 'EN_COLA' ? 'Esperando turno en la Capa 4.' : 'La Capa 4 está analizando la imagen.'}
          {doc.intentos > 1 && ` Intento ${doc.intentos}.`}
          {doc.ultimo_error && ` Último problema: ${doc.ultimo_error.mensaje}`}
        </p>
      )}
      {doc.estado === 'ERROR' && (
        <p className="franja ambar">
          No se pudo analizar: {(inf?.error || doc.ultimo_error)?.mensaje || 'error desconocido'}.
          {(inf?.error || doc.ultimo_error)?.codigo === 'ERROR_SERVICIO' && ' La Capa 4 no respondió; puede volver a encolarlo cuando esté disponible.'}
        </p>
      )}
      {an?.captura_degradada && !procesando && (
        <p className="franja ambar">La imagen llegó desenfocada (nitidez {inf.capture.sharpness_lapvar?.toFixed(0)} &lt; 150). El veredicto es menos fiable: revíselo con más cuidado.</p>
      )}
      {doc.preproceso?.avisos?.length > 0 && (
        <ul className="franja tenue-fondo">{doc.preproceso.avisos.map(a => <li key={a}>{a}</li>)}</ul>
      )}

      <div className="mesa">
        <Visor doc={doc} analisis={procesando ? null : an} regiones={regiones} activa={regionActiva} onActiva={setRegionActiva}
               vista={vista} onVista={setVista} />

        <aside className="panel">
          {!procesando && an && an.decision !== 'ERROR' && (
            <Regiones regiones={regiones} activa={regionActiva} onActiva={setRegionActiva} modo={inf?.context_module?.mode}
                      lectura={doc.lectura} doc={doc} vista={vista} />
          )}
          {!procesando && <ResumenRevisor resumen={resumenParaRevisor({ doc, an, regiones, lectura: doc.lectura, ticket })} />}
          <LecturaBoleta texto={doc.texto} />
          {ticket
            ? <RespuestaTicket ticket={ticket} doc={doc} regiones={regiones} onRespondido={onTicketCambio} />
            : !procesando && an && <Dictamen doc={doc} regiones={regiones} onRegistrado={onCambio} />}
          <Tecnico doc={doc} onCambio={onCambio} />
        </aside>
      </div>
    </section>
  )
}

function Veredicto({ doc, an, dec, procesando }) {
  if (procesando) return <div className="veredicto"><span className="sello neutro">{ESTADO[doc.estado]}</span></div>
  if (!dec) return null
  const umbral = an.umbral_aplicado
  return (
    <div className={`veredicto tono-${dec.tono}`} title={dec.ayuda}>
      <span className={`sello ${dec.tono}`}>{dec.texto}</span>
      {an.decision !== 'ERROR' && (
        <span className="cifra">
          <strong>{puntaje(an.doc_score)}</strong>
          {umbral != null && <small>umbral {puntaje(umbral)}</small>}
        </span>
      )}
    </div>
  )
}

function Regiones({ regiones, activa, onActiva, modo, lectura, doc, vista }) {
  if (!regiones.length) {
    return (
      <section className="bloque">
        <h3>Regiones sospechosas</h3>
        <p className="tenue">El detector no marcó ninguna región.</p>
      </section>
    )
  }
  return (
    <section className="bloque">
      <h3>Regiones sospechosas <span className="tenue">{regiones.length}</span></h3>
      <ol className="regiones">
        {regiones.map((r, i) => (
          <li key={i}>
            <button className={`region ${i === activa ? 'activa' : ''}`} onClick={() => onActiva(i)}
                    aria-pressed={i === activa}>
              <span className="region-n">{i + 1}</span>
              <span className="region-barra" style={{ '--v': r.score }} aria-hidden="true" />
              <span className="region-score">{puntaje(r.score)}</span>
              <span className="region-detalle">
                {r.ffdn != null ? <><span>detector {puntaje(r.ffdn)}</span><span>contexto {puntaje(r.ctx)}</span></> : <span>solo detector</span>}
                <span>{r.area.toLocaleString('es-PE')} px</span>
                {lectura?.[i] && <span className="region-lectura">{lectura[i].sobre_texto ? 'sobre texto' : 'papel en blanco'} · {lectura[i].zona}</span>}
              </span>
            </button>
          </li>
        ))}
      </ol>
      {regiones[activa] && <Lupa doc={doc} region={regiones[activa]} n={activa + 1} vista={vista} />}
      {modo === 'rescore' && (
        <p className="nota">El orden mezcla detector y contexto por partes iguales. La decisión del documento usa solo la puntuación del detector.</p>
      )}
    </section>
  )
}

// Lo que encontró el sistema, dicho en palabras para el revisor. No decide: indica qué mirar.
function ResumenRevisor({ resumen }) {
  if (!resumen) return null
  return (
    <section className={`bloque resumen tono-${resumen.tono}`} aria-label="Resumen para el revisor">
      <h3>Resumen para el revisor</h3>
      <p>{resumen.texto}</p>
      {resumen.puntos.length > 0 && <ul>{resumen.puntos.map(p => <li key={p}>{p}</li>)}</ul>}
      {resumen.pruebas.length > 0 && (
        <ul className="pruebas">
          {resumen.pruebas.map(p => (
            <li key={p.texto} className={p.ok ? 'cuadra' : 'no-cuadra'}>
              <span className="marca-prueba" aria-label={p.ok ? 'cuadra' : 'no cuadra'}>{p.ok ? '✓' : '✗'}</span>{p.texto}
            </li>
          ))}
        </ul>
      )}
      {resumen.avisos.map(a => <p key={a} className="nota aviso-resumen">{a}</p>)}
    </section>
  )
}

// La zona elegida, de cerca y en la vista actual (foto, nivel de error o ruido), con algo de margen alrededor.
function Lupa({ doc, region, n, vista }) {
  if (!doc?.ancho || !doc?.alto) return null
  const [x, y, w, h] = region.bbox
  const m = Math.max(12, Math.round(Math.max(w, h) * 0.25))
  const ancho = 300, altoMax = 170
  const z = Math.min(ancho / (w + 2 * m), altoMax / (h + 2 * m), 8)
  const url = vista === 'foto' ? api.urlImagen(doc) : api.urlVista(doc, vista)
  return (
    <figure className="lupa">
      <div className="lupa-marco" style={{
        width: Math.round((w + 2 * m) * z), height: Math.round((h + 2 * m) * z),
        backgroundImage: `url("${url}")`,
        backgroundSize: `${doc.ancho * z}px ${doc.alto * z}px`,
        backgroundPosition: `${-(x - m) * z}px ${-(y - m) * z}px`,
        imageRendering: vista === 'foto' ? 'auto' : 'pixelated',
      }}>
        <span className="lupa-caja" style={{ left: m * z, top: m * z, width: w * z, height: h * z }} />
      </div>
      <figcaption className="nota">Zona {n} de cerca{vista !== 'foto' ? ` · ${VISTAS[vista].texto.toLowerCase()}` : ''}</figcaption>
    </figure>
  )
}

// Lo que leyó el OCR de la boleta: datos, cuentas y consulta al emisor. Para comprobar a mano, no para decidir solo con esto.
function LecturaBoleta({ texto }) {
  if (!texto || texto.estado === 'NO_DISPONIBLE') return null
  if (texto.estado === 'PENDIENTE' || texto.estado === 'LEYENDO') {
    return <section className="bloque"><h3>Lectura de la boleta</h3><p className="tenue"><span className="girando" aria-hidden="true" /> Leyendo el texto…</p></section>
  }
  if (texto.estado === 'ERROR') {
    return <section className="bloque"><h3>Lectura de la boleta</h3><p className="tenue">No se pudo leer el texto: {texto.error}</p></section>
  }
  const c = texto.campos || {}
  const v = (k, pre = '') => (c[k] ? `${pre}${typeof c[k].valor === 'number' ? c[k].valor.toFixed(2) : c[k].valor}` : '—')
  const em = texto.emisor
  return (
    <details className="bloque plegable lectura-boleta">
      <summary><h3>Lectura de la boleta</h3><span className="tenue">{(texto.cuentas || []).every(x => x.ok) ? 'cuentas cuadran' : 'cuentas no cuadran'}</span></summary>
      <dl className="campos-boleta">
        <dt>RUC</dt><dd>{v('ruc')}</dd>
        <dt>Serie y número</dt><dd>{v('serie')}</dd>
        <dt>Fecha</dt><dd>{v('fecha')}</dd>
        <dt>Productos</dt><dd>{c.items ? c.items.length : '—'}</dd>
        <dt>Op. gravada</dt><dd>{v('gravada', 'S/ ')}</dd>
        <dt>IGV</dt><dd>{v('igv', 'S/ ')}</dd>
        <dt>Total</dt><dd><strong>{v('total', 'S/ ')}</strong></dd>
      </dl>
      {c.items && (
        <table className="items-boleta">
          <thead><tr><th>Cant.</th><th>Descripción</th><th>Importe</th></tr></thead>
          <tbody>{c.items.map((it, i) => <tr key={i}><td>{it.cantidad ?? '—'}</td><td>{it.descripcion}</td><td>{it.importe.toFixed(2)}</td></tr>)}</tbody>
        </table>
      )}
      {(texto.cuentas || []).length > 0 && (
        <ul className="pruebas">
          {texto.cuentas.map(x => <li key={x.regla} className={x.ok ? 'cuadra' : 'no-cuadra'}><span className="marca-prueba">{x.ok ? '✓' : '✗'}</span>{x.texto}</li>)}
        </ul>
      )}
      {em && <p className="nota"><strong>Emisor (consulta simulada):</strong> {em.texto}</p>}
      <p className="nota">Lectura automática ({texto.motor}, {texto.segundos?.toFixed(1).replace('.', ',')} s). El OCR también se equivoca: confirme los números en la imagen.</p>
    </details>
  )
}

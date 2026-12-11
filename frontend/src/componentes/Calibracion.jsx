import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { puntaje } from '../textos.js'

// Punto 6: ¿el umbral de la Capa 4 sirve para nuestras boletas? Se mide con los dictámenes de los revisores.
// Es una sugerencia para el equipo de la Capa 4: este sistema no cambia su umbral.
export default function Calibracion({ version }) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => { api.calibracion().then(setDatos).catch(e => setError(e.message)) }, [version])

  return (
    <section className="calibracion">
      <header>
        <h2>Calibración con los dictámenes</h2>
        <p className="tenue">
          El umbral de la Capa 4 se calibró con RTM. Aquí se compara con lo que decidieron los revisores sobre nuestras boletas:
          cuántas alteradas atrapa y cuántas sin alteración marca por error, con el umbral actual y con otros.
          Las puntuaciones solo se comparan dentro de un mismo modelo. Cuentan los dictámenes «Alterado» y «Sin alteración».
        </p>
        <a className="enlace" href={api.urlCalibracionCsv()} download>Descargar los datos (CSV) para el equipo de la Capa 4</a>
      </header>
      {error && <p className="error-linea">{error}</p>}
      {datos && !datos.modelos.length && <p className="tenue">Todavía no hay dictámenes. Se llenará a medida que los revisores atiendan tickets.</p>}
      {datos?.modelos.map(m => <Modelo key={m.model_version} m={m} />)}
    </section>
  )
}

function Modelo({ m }) {
  const pct = (a, b) => (b ? `${Math.round((100 * a) / b)} %` : '—')
  const fila = (c, etiqueta) => c && (
    <tr key={etiqueta + c.umbral}>
      <td>{etiqueta}</td><td>{puntaje(c.umbral)}</td>
      <td>{c.alteradas_detectadas}/{m.n_alteradas} <span className="tenue">({pct(c.alteradas_detectadas, m.n_alteradas)})</span></td>
      <td>{c.falsas_alarmas}/{m.n_sin_alteracion} <span className="tenue">({pct(c.falsas_alarmas, m.n_sin_alteracion)})</span></td>
    </tr>
  )
  const muestra = m.curva.filter(c => Math.round(c.umbral * 100) % 5 === 0)
  return (
    <article className="bloque">
      <h3>{m.model_version}</h3>
      <p>{m.n_alteradas} boletas dictaminadas alteradas y {m.n_sin_alteracion} sin alteración.</p>
      {m.avisos.map(a => <p key={a} className="nota aviso-resumen">{a}</p>)}
      <table className="tabla-calibracion">
        <thead><tr><th></th><th>Umbral</th><th>Alteradas detectadas</th><th>Falsas alarmas</th></tr></thead>
        <tbody>
          {fila(m.actual, 'Actual')}
          {m.sugerido ? fila(m.sugerido, `Sugerido (≤ ${Math.round(m.objetivo_fpr * 100)} % falsas alarmas)`)
            : <tr><td>Sugerido</td><td colSpan={3} className="tenue">Sin datos suficientes de boletas sin alteración.</td></tr>}
          {muestra.map(c => fila(c, ''))}
        </tbody>
      </table>
    </article>
  )
}

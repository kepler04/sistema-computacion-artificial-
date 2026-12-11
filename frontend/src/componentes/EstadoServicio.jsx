// Estado de la Capa 4 en la barra: el revisor debe saber qué modelo está decidiendo.
export default function EstadoServicio({ salud }) {
  if (!salud) return <div className="servicio"><span className="punto" />Comprobando servicios…</div>
  if (salud.caido) return <div className="servicio error"><span className="punto" />Sin conexión con el backend</div>
  const c4 = salud.capa4 || {}
  if (!c4.ok) {
    return (
      <div className="servicio error" title={c4.error}>
        <span className="punto" />Capa 4 sin respuesta: los documentos esperan en cola
      </div>
    )
  }
  const simulada = (c4.model_version || '').startsWith('SIMULADA')
  return (
    <div className={`servicio ${simulada ? 'aviso' : 'ok'}`} title={`${c4.url}\n${c4.model_version}`}>
      <span className="punto" />
      {simulada ? 'Capa 4 simulada: resultados inventados' : `Capa 4 en ${c4.device === 'cuda' ? 'GPU' : c4.device}`}
      <span className="version">{c4.model_version}</span>
    </div>
  )
}

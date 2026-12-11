import { useEffect, useRef, useState } from 'react'
import { api, sha256Archivo } from '../api.js'
import { bytes } from '../textos.js'

// Capa 1 · captura: archivo o cámara del teléfono. El hash se calcula aquí, antes de que el archivo salga del equipo.
export default function Subir({ onCerrar, onSubido }) {
  const dialogo = useRef(null)
  const [archivo, setArchivo] = useState(null)
  const [origen, setOrigen] = useState('web')
  const [arrastrando, setArrastrando] = useState(false)
  const [estado, setEstado] = useState(null)   // null | 'hash' | 'subiendo' | {error}

  useEffect(() => { dialogo.current?.showModal() }, [])

  const elegir = (f, o = 'web') => { if (f) { setArchivo(f); setOrigen(o); setEstado(null) } }

  const enviar = async (e) => {
    e.preventDefault()
    if (!archivo) return
    try {
      setEstado('hash')
      const sha = await sha256Archivo(archivo)
      setEstado('subiendo')
      const doc = await api.subir(archivo, { sha256_captura: sha, modo_contexto: 'rescore', origen })
      onSubido(doc)
    } catch (err) {
      setEstado({ error: err.message })
    }
  }

  const ocupado = estado === 'hash' || estado === 'subiendo'
  return (
    <dialog ref={dialogo} className="dialogo" onClose={onCerrar} aria-labelledby="titulo-subir">
      <form onSubmit={enviar}>
        <h2 id="titulo-subir">Subir comprobante</h2>
        <label
          className={`zona ${arrastrando ? 'encima' : ''} ${archivo ? 'con-archivo' : ''}`}
          onDragOver={e => { e.preventDefault(); setArrastrando(true) }}
          onDragLeave={() => setArrastrando(false)}
          onDrop={e => { e.preventDefault(); setArrastrando(false); elegir(e.dataTransfer.files[0]) }}
        >
          <input type="file" accept="image/jpeg,image/png,image/webp,image/tiff,image/bmp,application/pdf"
                 onChange={e => elegir(e.target.files[0])} />
          {archivo
            ? <><strong>{archivo.name}</strong><span className="tenue">{bytes(archivo.size)}. Pulse para cambiarlo.</span></>
            : <><strong>Arrastre la foto o el PDF aquí</strong><span className="tenue">o pulse para elegirlo. JPEG, PNG, PDF; hasta 50 MB.</span></>}
        </label>
        <label className="boton fantasma camara">
          <input type="file" accept="image/*" capture="environment" onChange={e => elegir(e.target.files[0], 'camara')} />
          Tomar foto con la cámara
        </label>
        <p className="nota">Para no perder evidencia, envíe la foto tal como salió de la cámara o del escáner: sin recortarla ni pasarla por WhatsApp.</p>

        {/* siempre la auditoría completa: el contexto reordena las zonas y no cambia el veredicto */}
        <p className="campo-fijo"><span>Uso del contexto</span><strong>Auditoría completa</strong></p>

        {estado?.error && <p className="error-linea" role="alert">{estado.error}</p>}
        <div className="acciones">
          <button type="button" className="boton fantasma" onClick={() => dialogo.current.close()}>Cancelar</button>
          <button className="boton primario" disabled={!archivo || ocupado}>
            {estado === 'hash' ? 'Calculando huella…' : estado === 'subiendo' ? 'Subiendo…' : 'Subir y analizar'}
          </button>
        </div>
      </form>
    </dialog>
  )
}

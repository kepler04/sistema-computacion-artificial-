import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { AVISO_VISTAS, VISTAS } from '../textos.js'

// La mesa de luz: el JPEG que analizó la Capa 4 con las regiones marcadas en lápiz rojo.
// Las cajas usan las coordenadas en píxeles de esa misma imagen (contrato), así que el SVG comparte su viewBox.
// vista: 'foto' o una de las ayudas de verificación (ela, ruido), calculadas sobre el mismo JPEG.
export default function Visor({ doc, analisis, regiones, activa, onActiva, vista = 'foto', onVista }) {
  const [ampliado, setAmpliado] = useState(false)
  const [verMascara, setVerMascara] = useState(false)
  const [verMarcas, setVerMarcas] = useState(true)
  const [tam, setTam] = useState(doc.ancho && doc.alto ? { w: doc.ancho, h: doc.alto } : null)
  const contenedor = useRef(null)
  const marcas = useRef([])

  // al elegir una región en la lista, llevarla a la vista
  useEffect(() => {
    const el = marcas.current[activa]
    if (el && ampliado) el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' })
  }, [activa, ampliado])

  const trazo = tam ? Math.max(2, Math.round(Math.max(tam.w, tam.h) / 400)) : 2

  return (
    <div className="visor">
      <div className="visor-controles" role="toolbar" aria-label="Controles de la imagen">
        <button className={`interruptor ${ampliado ? 'on' : ''}`} aria-pressed={ampliado} onClick={() => setAmpliado(a => !a)}>
          {ampliado ? 'Ajustar a la pantalla' : 'Tamaño real'}
        </button>
        {regiones.length > 0 && (
          <button className={`interruptor ${verMarcas ? 'on' : ''}`} aria-pressed={verMarcas} onClick={() => setVerMarcas(v => !v)}>
            Marcas
          </button>
        )}
        {analisis?.tiene_mascara && (
          <button className={`interruptor ${verMascara ? 'on' : ''}`} aria-pressed={verMascara} onClick={() => setVerMascara(v => !v)}>
            Píxeles marcados
          </button>
        )}
        <a className="enlace" href={api.urlOriginal(doc)} target="_blank" rel="noreferrer">Ver archivo original</a>
      </div>
      {onVista && (
        <div className="visor-vistas" role="group" aria-label="Otras maneras de verificar">
          <span className="tenue">Ver como</span>
          {Object.entries(VISTAS).map(([k, v]) => (
            <button key={k} className={`interruptor ${vista === k ? 'on' : ''}`} aria-pressed={vista === k} onClick={() => onVista(k)}>
              {v.texto}
            </button>
          ))}
        </div>
      )}
      {vista !== 'foto' && <p className="nota vista-ayuda">{VISTAS[vista].ayuda} {AVISO_VISTAS}</p>}

      <div ref={contenedor} className={`visor-lienzo ${ampliado ? 'ampliado' : ''}`}>
        {/* El papel mantiene siempre la proporción de la imagen (el CSS lo limita por ancho, nunca por alto):
            así la imagen lo llena entero y las cajas del SVG caen sobre los mismos píxeles. */}
        <div className="papel" style={tam ? { aspectRatio: `${tam.w} / ${tam.h}`, '--proporcion': tam.w / tam.h, width: ampliado ? tam.w : undefined } : undefined}>
          <img src={vista === 'foto' ? api.urlImagen(doc) : api.urlVista(doc, vista)}
               className={vista !== 'foto' ? 'vista-forense' : undefined}
               alt={vista === 'foto' ? `Imagen analizada de ${doc.doc_id}` : `${VISTAS[vista].texto} de ${doc.doc_id}`}
               onLoad={e => setTam({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
          {verMascara && analisis && <Mascara url={api.urlMascara(doc, analisis.id)} />}
          {tam && verMarcas && regiones.length > 0 && (
            <svg className="marcas" viewBox={`0 0 ${tam.w} ${tam.h}`} preserveAspectRatio="none" aria-hidden="true">
              {regiones.map((r, i) => {
                const [x, y, w, h] = r.bbox
                const pad = trazo * 2
                const etiqueta = Math.max(14, trazo * 9)
                return (
                  <g key={i} className={`marca ${i === activa ? 'activa' : ''}`} onClick={() => onActiva(i)}
                     ref={el => { marcas.current[i] = el }}>
                    <rect x={x - pad} y={y - pad} width={w + 2 * pad} height={h + 2 * pad} strokeWidth={i === activa ? trazo * 1.6 : trazo} />
                    <circle cx={x - pad} cy={y - pad} r={etiqueta * 0.75} />
                    <text x={x - pad} y={y - pad} fontSize={etiqueta} dominantBaseline="central" textAnchor="middle">{i + 1}</text>
                  </g>
                )
              })}
            </svg>
          )}
        </div>
      </div>
    </div>
  )
}

// La máscara de la Capa 4 es blanco (alterado) sobre negro: se recolorea en rojo translúcido.
function Mascara({ url }) {
  const lienzo = useRef(null)
  useEffect(() => {
    const img = new Image()
    img.onload = () => {
      const c = lienzo.current
      if (!c) return
      c.width = img.naturalWidth; c.height = img.naturalHeight
      const ctx = c.getContext('2d')
      ctx.drawImage(img, 0, 0)
      const datos = ctx.getImageData(0, 0, c.width, c.height)
      const p = datos.data
      for (let i = 0; i < p.length; i += 4) {
        const on = p[i] > 127
        p[i] = 194; p[i + 1] = 38; p[i + 2] = 46; p[i + 3] = on ? 150 : 0
      }
      ctx.putImageData(datos, 0, 0)
    }
    img.src = url
  }, [url])
  return <canvas ref={lienzo} className="mascara" aria-hidden="true" />
}

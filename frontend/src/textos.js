// Vocabulario único de la interfaz. Regla del contrato: SIN_EVIDENCIA nunca se presenta como «auténtico»,
// y ERROR se presenta como «no analizable», nunca como «sin evidencia».

export const DECISION = {
  REVISAR: { texto: 'Revisar', tono: 'rojo', ayuda: 'La puntuación del documento superó el umbral calibrado (5 % de falsas alarmas).' },
  SIN_EVIDENCIA: { texto: 'Sin evidencia de alteración', tono: 'neutro', ayuda: 'El detector no encontró nada sobre el umbral. No significa que el documento sea auténtico.' },
  ERROR: { texto: 'No analizable', tono: 'ambar', ayuda: 'La Capa 4 no pudo analizar la imagen.' },
}

export const ESTADO = {
  EN_COLA: 'En cola',
  ANALIZANDO: 'Analizando',
  ANALIZADO: 'Analizado',
  ERROR: 'No analizable',
}

export const DICTAMEN = {
  ALTERADO: { texto: 'Alterado', tono: 'rojo' },
  SIN_ALTERACION: { texto: 'Sin alteración', tono: 'verde' },
  NO_CONCLUYENTE: { texto: 'No concluyente', tono: 'neutro' },
}

export const MODO_CONTEXTO = {
  rescore: 'Reordenar regiones con el contexto',
  filter: 'Descartar regiones sin anomalía de contexto',
  none: 'Solo el detector, sin contexto',
}

export const EVENTO = {
  RECIBIDO: 'Recibido',
  PREPROCESADO: 'Preprocesado',
  ENVIADO_CAPA4: 'Enviado a la Capa 4',
  ANALIZADO: 'Analizado',
  ERROR_SERVICIO: 'Capa 4 no disponible',
  ERROR_CAPA4: 'Error de la Capa 4',
  ERROR_INTERNO: 'Error interno del sistema',
  REANALISIS_SOLICITADO: 'Reanálisis solicitado',
  REVISION: 'Dictamen registrado',
  TICKET_RECIBIDO: 'Llegó con un ticket de reclamo',
  TICKET_RESPONDIDO: 'Ticket respondido al cliente',
}

// Tickets de reclamo. La resolución es del revisor: una alteración mínima que no cambia el contenido (monto, fecha,
// productos) puede no quitarle la razón al cliente.
export const RESOLUCION = {
  PROCEDE: { texto: 'Procede', tono: 'verde', ayuda: 'La boleta sustenta el reclamo: no está alterada o la alteración no cambia su contenido.' },
  NO_PROCEDE: { texto: 'No procede', tono: 'rojo', ayuda: 'La boleta fue adulterada en lo que importa: el cliente no tiene derecho a reclamar con ella.' },
  FALTA_INFO: { texto: 'Falta información', tono: 'ambar', ayuda: 'No se puede verificar con esta imagen: se pide otra foto o el comprobante original.' },
}

// resolución que se sugiere según el dictamen sobre la boleta (el revisor puede cambiarla)
export const RESOLUCION_SUGERIDA = { ALTERADO: 'NO_PROCEDE', SIN_ALTERACION: 'PROCEDE', NO_CONCLUYENTE: 'FALTA_INFO' }

export const CANAL = { web: 'formulario web', correo: 'correo', whatsapp: 'WhatsApp', ticket: 'ticket' }

// Texto del correo al cliente. Nunca afirma que la boleta sea «auténtica»: solo si el reclamo procede o no.
export function plantillaRespuesta(resolucion, ticket, revisor) {
  const saludo = `Estimado(a) ${ticket.cliente_nombre}:\n\n`
  const firma = `\n\nAtentamente,\n${revisor || '[su nombre]'}\nÁrea de atención al cliente`
  const cuerpo = {
    PROCEDE: `Revisamos la boleta que adjuntó a su reclamo ${ticket.codigo}. Su reclamo procede y lo atenderemos en un plazo máximo de 5 días hábiles. Nos pondremos en contacto con usted para concretar la solución.`,
    NO_PROCEDE: `Revisamos la boleta que adjuntó a su reclamo ${ticket.codigo}. La verificación encontró que el comprobante presenta alteraciones en su contenido, por lo que su reclamo no procede.\n\nSi considera que se trata de un error, puede acercarse a cualquiera de nuestras tiendas con el comprobante original impreso.`,
    FALTA_INFO: `No pudimos verificar la boleta que adjuntó a su reclamo ${ticket.codigo}. Para continuar, envíenos el archivo original: el PDF o XML de la boleta electrónica que le llegó del emisor o, si no lo tiene, la foto tal como la tomó su teléfono (adjunta por correo o por el formulario web, no reenviada por WhatsApp, que la recomprime). La foto debe mostrar el comprobante completo, de frente y sin recortes ni filtros.`,
  }[resolucion]
  return cuerpo ? saludo + cuerpo + firma : ''
}

export const puntaje = (x) => (x === null || x === undefined ? '—' : x.toFixed(2).replace('.', ','))

export function fecha(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('es-PE', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
}

export function bytes(n) {
  if (!n && n !== 0) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 ** 2).toFixed(1).replace('.', ',')} MB`
}

// Vistas de la mesa de luz. Las dos últimas son ayudas para verificar a ojo: no cambian el veredicto.
export const VISTAS = {
  foto: { texto: 'Foto', ayuda: null },
  ela: {
    texto: 'Nivel de error',
    ayuda: 'Nivel de error JPEG (ELA): se vuelve a comprimir la imagen y se ve cuánto cambia cada zona. Lo que se pegó o se escribió después de la foto suele verse más claro o más oscuro que lo parecido a su alrededor: compare texto con texto y papel con papel.',
  },
  ruido: {
    texto: 'Ruido local',
    ayuda: 'Ruido local: una foto tiene grano parejo (gris medio). Un parche tapado o pintado con un editor queda más liso y se ve como un bloque oscuro.',
  },
}
export const AVISO_VISTAS = 'Son ayudas para verificar a ojo y no cambian el veredicto. No lo revelan todo: un dígito copiado de la misma boleta, por ejemplo, puede no notarse.'

const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`

// Resumen en palabras de lo que encontró el sistema, para el revisor (no para el cliente). No decide: dice qué mirar.
// Junta las cuatro fuentes: la Capa 4 (zonas), la lectura del texto (qué dato hay debajo), las cuentas de la boleta y
// la consulta al emisor; más los avisos sobre la foto (compresión, nitidez).
export function resumenParaRevisor({ doc, an, regiones, lectura, ticket }) {
  if (!an) return null
  const boleta = ticket ? `La boleta del ticket ${ticket.codigo} de ${ticket.cliente_nombre}` : `El comprobante ${doc.doc_id}`
  const cifra = `${puntaje(an.doc_score)}${an.umbral_aplicado != null ? ` frente a un umbral de ${puntaje(an.umbral_aplicado)}` : ''}`
  const texto = doc.texto || {}
  const pruebas = []      // lo que se comprobó por otras vías: [{ok, texto}]
  const avisos = []

  // cuentas y emisor (si ya se leyó el texto)
  const cuentas = texto.estado === 'LISTA' ? (texto.cuentas || []) : []
  const fallan = cuentas.filter(c => !c.ok)
  if (fallan.length) pruebas.push({ ok: false, texto: `Las cuentas no cuadran: ${fallan.map(c => c.texto).join(' ')}` })
  else if (cuentas.length) pruebas.push({ ok: true, texto: 'Las cuentas cuadran: los productos suman el total y el IGV es el 18 %. Ojo: cambiar la fecha o una cantidad no altera las sumas.' })
  const em = texto.estado === 'LISTA' ? texto.emisor : null
  if (em?.consultado) pruebas.push({ ok: em.encontrado && em.coincide, texto: `Consulta al emisor (simulada): ${em.texto}` })
  else if (em) avisos.push(`Consulta al emisor (simulada): ${em.texto}`)
  if (texto.estado === 'PENDIENTE' || texto.estado === 'LEYENDO') avisos.push('Leyendo el texto de la boleta para comprobar sus cuentas…')
  if (texto.estado === 'LISTA' || texto.estado === 'ERROR') {
    if (texto.estado === 'ERROR' || !cuentas.length) avisos.push('No se pudieron leer los montos de la boleta: compruebe las cuentas a mano.')
  }

  // la foto
  if (doc.calidad_jpeg != null && doc.calidad_jpeg < 80) {
    avisos.push(`La imagen está muy comprimida (calidad JPEG ≈ ${doc.calidad_jpeg})${ticket?.canal === 'whatsapp' ? ', como hace WhatsApp al reenviarla' : ''}: parte de la evidencia de compresión se pierde y el detector puede fallar. Si hay dudas, pida el archivo original.`)
  } else if (ticket?.canal === 'whatsapp') {
    avisos.push('Llegó por WhatsApp, que suele recomprimir las fotos. Si hay dudas, pida el archivo original.')
  }
  if (an.captura_degradada) avisos.push('La foto llegó desenfocada: el resultado del detector es menos fiable.')

  if (an.decision === 'ERROR') {
    return { tono: 'ambar', texto: `${boleta} no se pudo analizar. Pida al cliente el archivo original o una foto nueva, nítida y completa, antes de decidir.`, puntos: [], pruebas, avisos }
  }
  if (an.decision === 'SIN_EVIDENCIA') {
    const contra = pruebas.filter(p => !p.ok)
    return {
      tono: contra.length ? 'rojo' : 'neutro',
      texto: contra.length
        ? `${boleta} no supera el umbral del detector (${cifra}), pero otras comprobaciones no cuadran (abajo). El detector puede no ver una alteración bien hecha: revise los datos señalados antes de decidir.`
        : `${boleta} no supera el umbral (${cifra}): el sistema no encontró evidencia de alteración. Eso no prueba que sea auténtica; si el reclamo depende de un dato concreto, compruébelo en la imagen.`,
      puntos: [], pruebas, avisos,
    }
  }

  const n = regiones.length
  const lec = lectura || []
  const debil = (r) => r.ffdn != null && an.umbral_aplicado != null && r.ffdn < an.umbral_aplicado
  const fuertes = regiones.map((r, i) => ({ r, i, l: lec[i] })).filter(z => !debil(z.r))
  const datosFuertes = fuertes.flatMap(z => z.l?.datos || [])
  let frase = `${boleta} tiene una puntuación alta (${cifra}) y ${plural(n, 'zona posiblemente alterada', 'zonas posiblemente alteradas')}`
  if (datosFuertes.length) {
    const unicos = [...new Set(datosFuertes)]
    frase += ` que caen sobre ${unicos.join(', ')}. Compruebe ${unicos.length === 1 ? 'ese dato' : 'esos datos'} en la imagen antes de decidir.`
    if (n === 1) frase = frase.replace('que caen sobre', 'que cae sobre')
  } else if (lec.length) {
    const sobreTexto = fuertes.filter(z => z.l?.sobre_texto).length
    if (fuertes.length && !sobreTexto) frase += `${n === 1 ? ' que cae' : `; ${fuertes.length === 1 ? 'la principal cae' : 'las principales caen'}`} sobre papel en blanco, sin texto. Puede ser un retoque que no cambia el contenido (por ejemplo, borrar una mancha); confírmelo en la imagen antes de decidir.`
    else frase += `, sobre texto impreso. Verifique si ese texto es un dato importante (monto, fecha, cantidad o producto) antes de decidir.`
  } else {
    frase += '. Verifique en la imagen si afectan a un dato importante (monto, fecha, cantidad o producto) antes de decidir.'
  }
  const debiles = regiones.map((r, i) => (debil(r) ? i + 1 : null)).filter(Boolean)
  if (debiles.length && debiles.length < n) {
    frase += ` ${debiles.length === 1 ? `La zona ${debiles[0]} es débil` : `Las zonas ${debiles.join(' y ')} son débiles`} (detector bajo el umbral): puede${debiles.length === 1 ? '' : 'n'} ser falsa${debiles.length === 1 ? '' : 's'} alarma${debiles.length === 1 ? '' : 's'}.`
  }
  const puntos = regiones.map((r, i) => {
    const l = lec[i]
    const donde = !l ? 'sin lectura'
      : l.datos?.length ? `sobre ${l.datos.join(', ')}`
      : `${l.sobre_texto ? 'sobre texto impreso' : 'papel en blanco'}, ${l.zona}`
    return `Zona ${i + 1} (${puntaje(r.score)}${debil(r) ? ', débil' : ''}): ${donde}.`
  })
  return { tono: 'rojo', texto: frase, puntos, pruebas, avisos }
}

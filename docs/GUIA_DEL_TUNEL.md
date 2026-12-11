# Guía del túnel: compartir el sistema con un link

Con esta guía, otras personas pueden usar el sistema desde su casa o desde el celular **sin instalar nada**. La PC que tiene el sistema instalado, y la IA corriendo en su GPU, lo sirve por un **túnel rápido de Cloudflare**:
- es gratis;
- no necesita cuenta;
- no hay que abrir puertos en el router.

```
 navegador del compañero ──https──► Cloudflare ──túnel──► tu PC: web (4173) → backend (8080) → Capa 4 / IA (8000)
```

Desde internet solo se llega a la web. El backend y la IA solo escuchan en `127.0.0.1`, es decir, en esa misma PC.

## 1. Requisitos

- El sistema ya instalado en esa PC, siguiendo [GUIA_DE_INSTALACION.md](GUIA_DE_INSTALACION.md).
- `cloudflared`, que se instala una sola vez:
  ```powershell
  winget install --id Cloudflare.cloudflared
  ```
  Al terminar, **cierra y vuelve a abrir PowerShell** para que lo encuentre.

## 2. Sacar el link

En la carpeta del sistema:
```powershell
powershell -ExecutionPolicy Bypass -File .\iniciar.ps1
```
El script:
1. Levanta lo que no esté corriendo, cada parte en su propia ventana: la **Capa 4 REAL** (8000), que precalienta antes de seguir; el **Backend** (8080) y la **Web compilada** (4173).
2. Abre el túnel y muestra en verde:
   ```
   LINK PARA TU EQUIPO:  https://palabras-al-azar.trycloudflare.com
   ```
3. Copia el link al portapapeles y también lo guarda en `%TEMP%\sistema-tunel-link.txt`.

Pégalo en WhatsApp o en un correo, y se abre en cualquier navegador.

Si al arrancar aparece en rojo **«Capa 4 SIMULADA»**, la IA real no se cargó: falta torch o los pesos. **No compartas el link así**, porque los resultados serían inventados.

## 3. Mientras está compartido

- **Deja abiertas todas las ventanas**: la del túnel y las de Capa 4, Backend y Web.
- Mientras la ventana del túnel esté abierta, la PC **no se suspende**, pero no la apagues ni cierres la tapa de la laptop.
- La IA atiende **un documento a la vez**. Si varios suben a la vez, los demás esperan en cola, unos segundos cada uno.
- **No hay contraseña**: cualquiera con el link puede ver los documentos y responder tickets. Pásalo solo a tu equipo y al profesor.

## 4. Cerrar

En la ventana del túnel presiona **Ctrl+C**: el link deja de existir. Después cierra las ventanas Capa 4, Backend y Web.

**Cada vez que lo abres, el link es otro.** Si lo cierras y lo vuelves a abrir, manda el nuevo.

## 5. Problemas comunes

| Síntoma | Solución |
|---|---|
| El link muestra «Tunnel not found» o el error 1033 | El túnel se cerró: la ventana se cerró, se cortó internet o la PC se suspendió. Vuelve a ejecutar el script del paso 2 y pasa el link nuevo. |
| `cloudflared` no se reconoce | Cierra y vuelve a abrir PowerShell después del `winget`. Si sigue igual, el script lo busca también en `C:\Program Files\cloudflared\`. |
| «No apareció el link» | La PC no tiene internet, o un firewall o antivirus bloquea a `cloudflared`. |
| Abre la página, pero dice «sin conexión al backend» | La ventana **Backend** se cerró o tiene un error. Vuelve a ejecutar el script: solo levanta lo que falta y saca otro link. |
| La página carga muy lenta | Es la conexión de subida de la PC que sirve. El primer análisis tarda más porque el modelo se está cargando. |
| «Blocked request. This host is not allowed» | La web se sirvió con `npm run dev` en lugar de `vite preview`. Usa el script, que sirve la web compilada en el puerto 4173. |

## 6. Hacerlo a mano (sin el script)

Con la Capa 4, el backend y la web ya corriendo (ver [DESARROLLO.md](DESARROLLO.md)):
```powershell
cd frontend; npm run build; npx vite preview          # web compilada en http://127.0.0.1:4173
cloudflared tunnel --url http://127.0.0.1:4173        # en otra ventana; el link aparece en sus mensajes
```
`frontend/vite.config.js` ya permite los nombres `*.trycloudflare.com` (`allowedHosts`).

## 7. Un link fijo (opcional)

El túnel rápido sirve para demos y pruebas. Si se quiere un link que no cambie, hay que crear un **túnel con nombre** desde una cuenta gratuita de Cloudflare con un dominio propio (`cloudflared tunnel login`, `cloudflared tunnel create …`). Antes de abrirlo a más gente, conviene añadir inicio de sesión para los revisores: hoy no lo tiene.

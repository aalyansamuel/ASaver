# ASaver para iPhone

Web personal para descargar vídeo y audio **en el propio iPhone**, sin ordenador.

- La web (esta carpeta, publicada con GitHub Pages) solo es la interfaz: no ejecuta nada en los servidores de GitHub.
- La descarga la hace el iPhone con [a-Shell mini](https://apps.apple.com/app/id1543537943) y [yt-dlp](https://github.com/yt-dlp/yt-dlp), mediante atajos de la app Atajos: «ASaver», «ASaver Guardar» y, si se quiere, «ASaver Lark», «ASaver Onda» o uno por cada app que se añada.
- Onda es otra web y en el iPhone no puede recibir archivos: ASaver deja la canción en la carpeta de Dropbox que Onda revisa al abrirse. El permiso es solo de escritura y se guarda en el iPhone.
- Los pasos de configuración están en la propia web.

| Archivo | Qué es |
|---|---|
| `index.html` | La web (interfaz, ayuda y guía de configuración) |
| `sw.js` | Abre la web al instante y sin conexión, y la renueva por detrás |
| `ios/instalar.py` | Instalador y actualizador: se pega en a-Shell mini |
| `ios/asaver_ios.py` | Motor de descarga que se ejecuta en a-Shell mini |

El motor se actualiza solo: una vez al día y, además, en cuanto la web publicada pide una versión más nueva
(`VERSION` en `asaver_ios.py` y `MOTOR` en `index.html` deben coincidir al publicar).

Úsalo solo con contenido propio o que tengas derecho a descargar. No funciona con contenido protegido con DRM.

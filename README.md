# Lanzador

Flujos de GitHub Actions que producen y publican un canal de YouTube, con sus Shorts también en Instagram y TikTok: narran, renderizan, mandan cada video a aprobar
por Telegram y publican lo aprobado. Repositorio público solo para los flujos: el contenido vive en repositorios
privados que se leen en tiempo de ejecución con llaves guardadas como secretos. Este repositorio no contiene contenido,
prompts, audios ni resultados.

La mayoría se dispara al subir un pedido en `pedidos/<nombre>.json`; el formato está al principio de cada flujo.

## Flujos en uso

| Flujo | Qué hace | Cuándo corre |
| --- | --- | --- |
| `vigia.yml` | Avisa por Telegram cada falla de cualquier flujo, reintenta con un límite y mantiene encendida la escucha (`vigia.py`) | Al terminar cada flujo, cuando la escucha ve una falla, y cada 15 minutos |
| `producir-trivia.yml` | Narra en paralelo y renderiza un episodio; lo deja listo para aprobar | `pedidos/trivia.json` |
| `aprobacion.yml` | Escucha de Telegram: botones, correcciones y canciones | Siempre encendida (se relanza sola) |
| `publicar.yml` | Publica en YouTube lo aprobado y deja los Shorts en Instagram y TikTok, por Buffer | Al aprobar, y cada hora como respaldo |
| `canciones.yml` | Arma un episodio de canciones con lo pedido por Telegram y lanza la producción | Lo lanza la escucha |
| `comentarios.yml` | Lee comentarios y publica las respuestas ya escritas | Varias veces por día, o `pedidos/comentarios.json` |
| `estadisticas.yml` | Guarda las estadísticas del canal, de Instagram y de TikTok | Todos los días, 23:41 UTC |
| `traer-imagenes.yml` | Baja fotos libres de Wikimedia Commons | `pedidos/imagenes.json` |
| `traer-sonidos.yml` | Baja grabaciones libres de Wikimedia Commons | `pedidos/sonidos.json` |
| `diseno-cpu.yml` | Genera ilustraciones en CPU | `pedidos/diseno.json` |
| `redes.yml` | Comprueba la clave de Buffer, qué redes están conectadas y la lectura de métricas; no publica | A mano |
| `verificar-secretos.yml` | Dice qué secretos faltan y si YouTube acepta el suyo, sin mostrar valores | A mano |

Los demás (`voz-*`, `narrar-episodio`, `render-episodio`, `video-cpu`, `profundidad`, `transcribir`, `kaggle`, `modal`, `estado`,
`probar-subida`) son pruebas o de canales pausados.

## Fallas

`vigia.py` mira todas las corridas. Los flujos en uso se reintentan solos hasta dos veces (a los 2 y a los 15 minutos), siempre con aviso; los
de prueba y los episodios de canciones solo se avisan, con el link para relanzarlos. Si se agotó la cuota diaria de la voz no es una falla: avisa una vez que queda en pausa y sigue solo apenas haya, a más tardar después de las 5:00 (Argentina). Un aviso que Telegram no acepta queda en cola, abre
un issue acá y sale apenas el bot vuelve. El estado vive en la rama `vigia-estado`. Pruebas: `python3 -m unittest test_vigia`.

## Secretos

`PRIVADO_TOKEN` (repo privado del contenido), `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`; `YT_CLIENT_ID`, `YT_CLIENT_SECRET` y
`YT_REFRESH_TOKEN_ES` (YouTube); `BUFFER_API_KEY` (Instagram y TikTok; vence el 29/12/2027), y `CANCIONES_TOKEN` (solo el repo privado de canciones; la escucha avisa por Telegram 15 días
antes de que venza). `KAGGLE_API_TOKEN`, `MODAL_TOKEN_ID` y `MODAL_TOKEN_SECRET` son de canales pausados.

Cómo se respalda y se recupera todo: `docs/RESPALDO.md` del repositorio privado.

# Lanzador

Flujos de GitHub Actions que producen y publican un canal de YouTube: narran, renderizan, mandan cada video a aprobar
por Telegram y publican lo aprobado. Repositorio público solo para los flujos: el contenido vive en repositorios
privados que se leen en tiempo de ejecución con llaves guardadas como secretos. Este repositorio no contiene contenido,
prompts, audios ni resultados.

## Flujos principales

```
.github/workflows/producir-trivia.yml   narra en paralelo y renderiza un episodio; lo deja listo para aprobar
.github/workflows/aprobacion.yml        escucha de Telegram (botones, correcciones y canciones), siempre encendida
.github/workflows/publicar.yml          publica en YouTube lo aprobado
.github/workflows/canciones.yml         arma un episodio de canciones con lo pedido por Telegram y lanza la producción
```

## Secretos

`PRIVADO_TOKEN` (repo privado del contenido), `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`, los de YouTube y
`CANCIONES_TOKEN` (solo el repo privado de canciones; la escucha avisa por Telegram 15 días antes de que venza).

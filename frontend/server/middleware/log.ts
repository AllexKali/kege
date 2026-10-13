// Структурные (JSON) логи фронтенд-сервера (Nitro) для Grafana/Loki.
//
// Nitro в проде пишет в stdout, Grafana Alloy читает stdout контейнеров и
// вытаскивает из JSON поле `level` (см. monitoring/alloy/config.alloy).
// Здесь каждый HTTP-запрос превращается в одну JSON-строку, а уровень зависит
// от кода ответа: 5xx → error, 4xx → warn, иначе info.
//
// Статику (/_nuxt/, картинки, шрифты) не логируем, чтобы не забивать Loki.

const ASSET_RE = /\.(?:js|mjs|css|map|png|jpe?g|gif|svg|ico|webp|avif|woff2?|ttf|eot)$/i

export default defineEventHandler((event) => {
  const { req, res } = event.node

  let pathname = req.url ?? '/'
  const queryStart = pathname.indexOf('?')
  if (queryStart !== -1) pathname = pathname.slice(0, queryStart)

  if (
    pathname.startsWith('/_nuxt/')
    || pathname.startsWith('/_ipx/')
    || ASSET_RE.test(pathname)
  ) {
    return
  }

  const start = Date.now()

  res.on('finish', () => {
    const status = res.statusCode
    const level = status >= 500 ? 'error' : status >= 400 ? 'warn' : 'info'

    console.log(JSON.stringify({
      ts: new Date().toISOString(),
      level,
      service: 'frontend',
      msg: 'http_request',
      method: req.method,
      path: pathname,
      status,
      duration_ms: Date.now() - start
    }))
  })
})

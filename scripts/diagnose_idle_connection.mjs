#!/usr/bin/env node
/**
 * Проверка, переживает ли одно TCP-соединение с сайтом простой.
 *
 * Сценарий: открыть соединение, выполнить запрос, подождать N секунд,
 * выполнить второй запрос в том же соединении. Если второй запрос падает
 * с ECONNRESET/ERR_HTTP2_* — значит, соединение убил не сервер приложения,
 * а что-то на пути (NAT, firewall, proxy, антивирус, Wi-Fi/проводной шлюз).
 *
 * Запуск (нужен Node.js, он уже есть для фронтенда):
 *   node scripts/diagnose_idle_connection.mjs
 *   node scripts/diagnose_idle_connection.mjs --idle 330 --protocol h2
 *   node scripts/diagnose_idle_connection.mjs --protocol h1 --url https://platformtutor.ru
 *   node scripts/diagnose_idle_connection.mjs --idle 330 --heartbeat 60
 *
 * Полезно запустить на проблемном ПК (провод) и на Wi-Fi/телефоне:
 * разница в результате сразу показывает, где именно рвётся соединение.
 * Сравнение запусков с --heartbeat и без него показывает, лечит ли проблему
 * периодический запрос с клиента (то есть виноват NAT/firewall/proxy).
 */
import http2 from 'node:http2'
import https from 'node:https'
import net from 'node:net'
import tls from 'node:tls'

function arg(name, fallback) {
  const index = process.argv.indexOf(`--${name}`)
  if (index === -1 || index + 1 >= process.argv.length) return fallback
  return process.argv[index + 1]
}

const url = new URL(arg('url', 'https://platformtutor.ru/'))
const idleSeconds = Number(arg('idle', '330'))
const heartbeatSeconds = Number(arg('heartbeat', '0'))
const protocol = arg('protocol', 'h2').toLowerCase()
const timeoutMs = Number(arg('timeout', '20000'))
const requestPath = arg('path', '/nginx-health')
const proxyUrl = arg('proxy', '')

function stamp() {
  return new Date().toISOString()
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

function withTimeout(promise, ms, label) {
  let timer
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${label}: таймаут ${ms} мс`)), ms)
  })
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer))
}

/**
 * Ждёт idleSeconds. Если задан --heartbeat N, каждые N секунд шлёт запрос
 * в то же соединение — так проверяется гипотеза «клиентский heartbeat
 * не даёт NAT/firewall забыть mapping».
 */
async function waitIdle(request, label) {
  if (!Number.isFinite(heartbeatSeconds) || heartbeatSeconds <= 0) {
    console.log(`[${stamp()}] ждём ${idleSeconds} с без трафика...`)
    await sleep(idleSeconds * 1000)
    return
  }

  let elapsed = 0
  while (elapsed + heartbeatSeconds < idleSeconds) {
    await sleep(heartbeatSeconds * 1000)
    elapsed += heartbeatSeconds
    const result = await withTimeout(request(), timeoutMs, `${label} heartbeat`)
    const status = result && typeof result === 'object' ? result.status : result
    console.log(`[${stamp()}] heartbeat через ${elapsed} с: HTTP ${status}`)
  }
  const remaining = idleSeconds - elapsed
  if (remaining > 0) {
    console.log(`[${stamp()}] ждём ещё ${remaining} с без трафика...`)
    await sleep(remaining * 1000)
  }
}

async function checkHttp2() {
  const session = http2.connect(url.origin, { rejectUnauthorized: false })
  let sessionError = null
  session.on('error', (error) => { sessionError = error })
  session.on('close', () => {
    if (!sessionError) sessionError = new Error('HTTP/2-сессия закрыта')
  })

  const socketInfo = () => {
    const socket = session.socket
    return socket
      ? `${socket.remoteAddress}:${socket.remotePort} -> ${socket.localAddress}:${socket.localPort}`
      : 'нет сокета'
  }

  const request = () => new Promise((resolve, reject) => {
    if (sessionError) {
      reject(sessionError)
      return
    }
    const stream = session.request({
      ':method': 'GET',
      ':path': requestPath,
      'user-agent': 'kege-idle-check/1.0'
    })
    let status = null
    stream.on('response', (headers) => { status = headers[':status'] })
    stream.on('data', () => {})
    stream.on('end', () => resolve(status))
    stream.on('error', reject)
    stream.end()
  })

  console.log(`[${stamp()}] HTTP/2 ${url.origin}${requestPath}`)
  const first = await withTimeout(request(), timeoutMs, 'первый запрос')
  console.log(`[${stamp()}] первый запрос: HTTP ${first}, сокет ${socketInfo()}`)
  await waitIdle(request, 'HTTP/2')
  console.log(`[${stamp()}] сокет после простоя: ${socketInfo()}`)
  const second = await withTimeout(request(), timeoutMs, 'второй запрос')
  console.log(`[${stamp()}] второй запрос: HTTP ${second}`)
  console.log('ИТОГ: HTTP/2-соединение пережило простой')
  session.close()
}

async function checkHttp1() {
  const agent = new https.Agent({
    keepAlive: true,
    maxSockets: 1,
    rejectUnauthorized: false
  })

  const request = () => new Promise((resolve, reject) => {
    const req = https.request(url, {
      agent,
      method: 'GET',
      path: requestPath,
      headers: {
        'Connection': 'keep-alive',
        'User-Agent': 'kege-idle-check/1.0'
      }
    }, (res) => {
      const socket = res.socket
      const socketInfo = socket
        ? `${socket.remoteAddress}:${socket.remotePort} -> ${socket.localAddress}:${socket.localPort}`
        : 'нет сокета'
      res.resume()
      res.on('end', () => resolve({ status: res.statusCode, socketInfo }))
    })
    req.on('error', reject)
    req.setTimeout(timeoutMs, () => req.destroy(new Error(`таймаут ${timeoutMs} мс`)))
    req.end()
  })

  console.log(`[${stamp()}] HTTP/1.1 ${url.origin}${requestPath}`)
  const first = await request()
  console.log(`[${stamp()}] первый запрос: HTTP ${first.status}, сокет ${first.socketInfo}`)
  await waitIdle(request, 'HTTP/1.1')
  const second = await request()
  console.log(`[${stamp()}] второй запрос: HTTP ${second.status}, сокет ${second.socketInfo}`)
  console.log(
    first.socketInfo === second.socketInfo
      ? 'ИТОГ: HTTP/1.1-соединение пережило простой (тот же локальный порт)'
      : 'ИТОГ: соединение было пересоздано (новый локальный порт) — старый сокет закрылся во время простоя'
  )
  agent.destroy()
}

/**
 * Проверяет возобновление TLS-сессии (session resumption).
 *
 * Браузеры после простоя открывают новое TCP-соединение, но пытаются
 * возобновить старую TLS-сессию по тикету. Curl каждый раз делает полный
 * handshake. Если среда ломает именно resumption, браузеры падают, а curl
 * работает. Скрипт делает то же: получает тикет, ждёт, затем подключается
 * с ним и проверяет isSessionReused().
 */
async function checkTlsResume() {
  const host = url.hostname
  const port = Number(url.port) || 443
  const requestText = [
    `GET ${requestPath} HTTP/1.1`,
    `Host: ${url.host}`,
    'User-Agent: kege-idle-check/1.0',
    'Connection: close',
    '',
    ''
  ].join('\r\n')

  const connectOptions = {
    host,
    port,
    servername: host,
    rejectUnauthorized: false,
    ALPNProtocols: ['http/1.1']
  }

  const readStatus = (data) => {
    const match = data.match(/^HTTP\/1\.[01] (\d{3})/)
    return match ? Number(match[1]) : null
  }

  const run = (session) => new Promise((resolve, reject) => {
    const options = session ? { ...connectOptions, session } : connectOptions
    const socket = tls.connect(options)
    let data = ''
    let ticket = null
    let settled = false

    const finish = (error, result) => {
      if (settled) return
      settled = true
      socket.destroy()
      if (error) reject(error)
      else resolve(result)
    }

    socket.setTimeout(timeoutMs, () => finish(new Error(`таймаут ${timeoutMs} мс`)))
    socket.on('session', (value) => { ticket = value })
    socket.on('secureConnect', () => {
      socket.write(requestText)
    })
    socket.on('data', (chunk) => { data += chunk.toString('utf8') })
    socket.on('end', () => {
      let captured = ticket
      if (!captured) {
        try {
          captured = socket.getSession()
        } catch {
          captured = null
        }
      }
      finish(null, {
        status: readStatus(data),
        session: captured,
        reused: socket.isSessionReused()
      })
    })
    socket.on('error', (error) => finish(error))
  })

  console.log(`[${stamp()}] TLS resume ${url.origin}${requestPath}`)
  const first = await run(null)
  console.log(`[${stamp()}] первый handshake: HTTP ${first.status}, reused=${first.reused}, ticket=${first.session ? 'есть' : 'нет'}`)
  if (!first.session) {
    console.log('ИТОГ: сервер не выдал TLS-сессию, проверять resumption нечем')
    return
  }

  await waitIdle(async () => {
    // Во время ожидания не трогаем соединение: тикет уже сохранён.
    return 204
  }, 'TLS resume')

  const second = await run(first.session)
  console.log(`[${stamp()}] второй handshake: HTTP ${second.status}, reused=${second.reused}`)
  if (second.reused) {
    console.log('ИТОГ: TLS-сессия успешно возобновлена после простоя')
  } else {
    console.log('ИТОГ: сервер сделал полный handshake вместо возобновления (это не ошибка, но resumption не сработал)')
  }
}

/**
 * Проверяет тот же путь, которым ходят браузеры: HTTP CONNECT через
 * локальный прокси (например, Happ/xray на 127.0.0.1:10809).
 *
 * Если без прокси соединение живёт, а через прокси умирает — виноват
 * локальный прокси/его idle timeout, а не сервер и не MTU.
 */
async function checkProxyIdle() {
  const host = url.hostname
  const port = Number(url.port) || 443
  const proxy = new URL(proxyUrl)
  const proxyPort = Number(proxy.port) || 8080

  const connectProxy = () => new Promise((resolve, reject) => {
    const socket = net.connect(proxyPort, proxy.hostname)
    let buffer = ''
    let settled = false

    const finish = (error) => {
      if (settled) return
      settled = true
      socket.off('data', onData)
      socket.off('error', onError)
      if (error) {
        socket.destroy()
        reject(error)
      } else {
        socket.setTimeout(0)
        resolve(socket)
      }
    }

    const onData = (chunk) => {
      buffer += chunk.toString('utf8')
      if (!buffer.includes('\r\n\r\n')) return
      if (!/^HTTP\/1\.[01] 200/.test(buffer)) {
        finish(new Error(`CONNECT отклонён: ${buffer.split('\r\n')[0]}`))
        return
      }
      finish(null)
    }
    const onError = (error) => finish(error)

    socket.setTimeout(timeoutMs, () => finish(new Error(`таймаут прокси ${timeoutMs} мс`)))
    socket.on('data', onData)
    socket.on('error', onError)
    socket.write(
      `CONNECT ${host}:${port} HTTP/1.1\r\n` +
      `Host: ${host}:${port}\r\n` +
      'Proxy-Connection: Keep-Alive\r\n\r\n'
    )
  })

  const requestOn = (socket) => new Promise((resolve, reject) => {
    let buffer = ''
    let settled = false

    const cleanup = () => {
      socket.off('data', onData)
      socket.off('error', onError)
      socket.off('close', onClose)
    }
    const finish = (error, result) => {
      if (settled) return
      settled = true
      cleanup()
      if (error) reject(error)
      else resolve(result)
    }
    const onData = (chunk) => {
      buffer += chunk.toString('utf8')
      const headerEnd = buffer.indexOf('\r\n\r\n')
      if (headerEnd === -1) return
      const headers = buffer.slice(0, headerEnd)
      const statusMatch = headers.match(/^HTTP\/1\.[01] (\d{3})/)
      const lengthMatch = headers.match(/\r\nContent-Length:\s*(\d+)/i)
      const length = lengthMatch ? Number(lengthMatch[1]) : 0
      if (buffer.length < headerEnd + 4 + length) return
      finish(null, { status: statusMatch ? Number(statusMatch[1]) : null })
    }
    const onError = (error) => finish(error)
    const onClose = () => finish(new Error('сокет закрыт'))

    socket.on('data', onData)
    socket.on('error', onError)
    socket.on('close', onClose)
    socket.write(
      `GET ${requestPath} HTTP/1.1\r\n` +
      `Host: ${url.host}\r\n` +
      'User-Agent: kege-idle-check/1.0\r\n' +
      'Connection: keep-alive\r\n\r\n'
    )
  })

  console.log(`[${stamp()}] proxy ${proxy.origin} -> ${host}:${port}${requestPath}`)
  const proxySocket = await connectProxy()
  const tlsSocket = tls.connect({
    socket: proxySocket,
    servername: host,
    rejectUnauthorized: false,
    ALPNProtocols: ['http/1.1']
  })

  await new Promise((resolve, reject) => {
    tlsSocket.once('secureConnect', resolve)
    tlsSocket.once('error', reject)
  })

  const socketInfo = `${tlsSocket.remoteAddress}:${tlsSocket.remotePort} -> ${tlsSocket.localAddress}:${tlsSocket.localPort}`
  const first = await withTimeout(requestOn(tlsSocket), timeoutMs, 'первый запрос через прокси')
  console.log(`[${stamp()}] первый запрос через прокси: HTTP ${first.status}, сокет ${socketInfo}`)

  await waitIdle(() => withTimeout(requestOn(tlsSocket), timeoutMs, 'heartbeat через прокси'), 'proxy')
  const second = await withTimeout(requestOn(tlsSocket), timeoutMs, 'второй запрос через прокси')
  console.log(`[${stamp()}] второй запрос через прокси: HTTP ${second.status}, сокет ${socketInfo}`)
  console.log('ИТОГ: соединение через локальный прокси пережило простой')
  tlsSocket.destroy()
}

try {
  if (proxyUrl) {
    await checkProxyIdle()
  } else if (protocol === 'tls-resume' || protocol === 'resume' || protocol === 'tls') {
    await checkTlsResume()
  } else if (protocol === 'h1' || protocol === 'http1' || protocol === 'http1.1') {
    await checkHttp1()
  } else {
    await checkHttp2()
  }
} catch (error) {
  console.error(`[${stamp()}] ОШИБКА: ${error.code ?? ''} ${error.message}`)
  console.error('Соединение не пережило простой. Смотрите Wireshark на этом ПК: кто присылает RST и с какого IP/TTL.')
  process.exitCode = 1
}

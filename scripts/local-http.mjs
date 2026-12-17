import { request } from 'node:http'
import { originFor, validPort } from './dev-config.mjs'

export function requireLocalURL(input, port) {
  const expected = originFor(port)
  const target = new URL(input)
  if (typeof input !== 'string' || !input.startsWith(expected + '/') ||
      target.origin !== expected || target.username || target.password ||
      target.hash || !/^\/(api|health)\//.test(target.pathname)) {
    throw new Error('Request is not an allowed loopback demo URL.')
  }
  return target.pathname + target.search
}

export function loopbackFetch(url, options, port) {
  const path = requireLocalURL(url, port)
  const callerSignal = options.signal
  const timeoutSignal = AbortSignal.timeout(5000)
  const signal = callerSignal ? AbortSignal.any([callerSignal, timeoutSignal]) : timeoutSignal
  const body = options.body
  const headers = { ...options.headers }
  if (typeof body === 'string') headers['Content-Length'] = Buffer.byteLength(body)
  return new Promise((resolve, reject) => {
    const req = request({
      protocol: 'http:', hostname: '127.0.0.1', port: validPort(port), path,
      method: options.method, headers, agent: false, signal,
    }, (response) => {
      if (response.statusCode >= 300 && response.statusCode < 400) {
        response.destroy()
        reject(new Error('Redirects are not allowed.'))
        return
      }
      const parts = []
      let total = 0
      response.on('data', (part) => {
        total += part.length
        if (total > 2 * 1024 * 1024) {
          response.destroy()
          reject(new Error('Local response is too large.'))
        } else {
          parts.push(part)
        }
      })
      response.on('error', reject)
      response.on('end', () => resolve({
        status: response.statusCode,
        headers: { getSetCookie: () => response.headers['set-cookie'] ?? [] },
        text: async () => Buffer.concat(parts).toString('utf8'),
      }))
    })
    req.on('error', reject)
    req.end(body)
  })
}

import { createHash, randomBytes } from 'node:crypto'

export const CONFIG = '.env.local'
export const SECRET_KEYS = Object.freeze([
  'LOCAL_DB_PASSWORD', 'LOCAL_DB_ROOT_PASSWORD', 'APP_SESSION_SECRET', 'DEMO_PASSWORD',
])
const REQUIRED = new Set(['COMPOSE_PROJECT_NAME', 'DEV_WEB_PORT', ...SECRET_KEYS])

export function validProject(value) {
  if (typeof value !== 'string' || !/^cpac-[a-z0-9](?:[a-z0-9-]{0,27}[a-z0-9])?$/.test(value)) {
    throw new Error('Project must start cpac- and contain 1..29 lowercase letters/digits or interior hyphens.')
  }
  return value
}

export function validPort(value) {
  const port = String(value)
  if (!/^[1-9][0-9]{3,4}$/.test(port) || Number(port) < 1024 || Number(port) > 65535) {
    throw new Error('Local port must be a whole number from 1024 to 65535.')
  }
  return Number(port)
}

export function parseInitArgs(args, randomSuffix = () => randomBytes(6).toString('hex')) {
  const found = {}
  for (let i = 0; i < args.length; i += 2) {
    const flag = args[i]
    if (!['--project', '--port'].includes(flag) || Object.hasOwn(found, flag) || args[i + 1] === undefined) {
      throw new Error('Usage: node scripts/init-local-env.mjs [--project cpac-name] [--port 8080]')
    }
    found[flag] = args[i + 1]
  }
  return {
    project: validProject(found['--project'] ?? 'cpac-' + randomSuffix()),
    port: validPort(found['--port'] ?? 8080),
  }
}

export function parseDevConfig(source) {
  const values = Object.create(null)
  for (const line of source.replace(/^\uFEFF/, '').split(/\r?\n/)) {
    if (/^\s*(?:#.*)?$/.test(line)) continue
    const m = line.match(/^([A-Z_][A-Z0-9_]*)=([a-zA-Z0-9-]*)$/)
    if (!m || !REQUIRED.has(m[1]) || Object.hasOwn(values, m[1])) {
      throw new Error('.env.local has an unsupported or duplicate entry; no values were printed.')
    }
    values[m[1]] = m[2]
  }
  if (!values.COMPOSE_PROJECT_NAME || !values.DEV_WEB_PORT) {
    throw new Error('Add COMPOSE_PROJECT_NAME=cpac-unique and DEV_WEB_PORT=8080 (or a free port) to your existing .env.local locally. No credentials changed.')
  }
  validProject(values.COMPOSE_PROJECT_NAME)
  validPort(values.DEV_WEB_PORT)
  for (const key of SECRET_KEYS) {
    if (!/^[0-9a-f]{64}$/.test(values[key] ?? '')) {
      throw new Error('A credential is absent or not a 64-character lowercase hex value. Keep existing generated values private.')
    }
  }
  return Object.freeze(values)
}

export function checkoutId(path, platform = process.platform) {
  const normalized = platform === 'win32' ? path.toLowerCase() : path
  return createHash('sha256').update(normalized).digest('hex').slice(0, 20)
}

export function actualProject(logicalName, owner) {
  if (typeof owner !== 'string' || !/^[0-9a-f]{20}$/.test(owner)) throw new Error('Invalid private checkout identity.')
  return validProject(logicalName) + '-' + owner
}

export function dockerEnv(base, config, owner) {
  const env = {}
  for (const [key, value] of Object.entries(base)) {
    // On Windows, differently cased environment keys can alias each other.
    const upper = key.toUpperCase()
    if (upper.startsWith('COMPOSE_') || upper.startsWith('DOCKER_') ||
        REQUIRED.has(upper) || upper === 'DEV_CHECKOUT_ID') continue
    env[key] = value
  }
  return { ...env, ...config, COMPOSE_PROJECT_NAME: actualProject(config.COMPOSE_PROJECT_NAME, owner),
    DEV_CHECKOUT_ID: owner }
}

export function isLocalDockerHost(host) {
  if (typeof host !== 'string') return false
  return /^unix:\/\/\/[^\s;]+$/.test(host) || /^npipe:\/{4}\.\/pipe\/[^\/\\\s;]+$/i.test(host)
}

export function composeArgs(context, root, envPath, filePath, logicalName, owner) {
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/.test(context)) throw new Error('Invalid Docker context name.')
  return ['--context', context, 'compose', '--project-directory', root, '--env-file', envPath,
    '-f', filePath, '-p', actualProject(logicalName, owner)]
}

export function originFor(port) {
  return 'http://127.0.0.1:' + validPort(port)
}

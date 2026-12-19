import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { readFile, realpath } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { createServer } from 'node:net'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { checkoutId, originFor, parseDevConfig, validPort } from './dev-config.mjs'
import { loopbackFetch } from './local-http.mjs'
import { runSmoke } from './smoke-demo.mjs'

const root = await realpath(fileURLToPath(new URL('../', import.meta.url)))
const backend = join(root, 'backend')
const python = join(backend, '.venv', 'Scripts', 'python.exe')
const distro = process.env.CPAC_WSL_DISTRO || 'Arch'
const action = process.argv[2]
const ephemeral = action === 'test' || action === 'smoke'
const secret = () => randomBytes(32).toString('hex')

function wsl(...args) {
  return spawn('wsl.exe', ['-d', distro, '--exec', 'python3', 'scripts/wsl-mysql.py', ...args],
    { cwd: root, windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] })
}

function exited(child) {
  return once(child, 'exit').then(([code]) => code)
}

async function checkFree(port) {
  const probe = createServer().listen(port, '127.0.0.1')
  await once(probe, 'listening')
  probe.close()
  await once(probe, 'close')
}

function bridge(port) {
  const server = createServer(socket => {
    const relay = wsl(String(port))
    relay.stdout.pipe(socket).pipe(relay.stdin)
    const close = () => socket.destroy()
    relay.stdin.on('error', close)
    relay.on('error', close)
    relay.on('close', close)
    socket.on('error', close)
    socket.on('close', () => relay.stdin.end())
  })
  server.listen(0, '127.0.0.1')
  return server
}

async function run(config, dbPort) {
  const port = validPort(config.DEV_WEB_PORT)
  const test = action === 'test'
  const db = test ? 'cpac_test' : 'cpac_demo'
  const env = { ...process.env, APP_ENV: test ? 'test' : 'local_demo',
    APP_SESSION_SECRET: config.APP_SESSION_SECRET, APP_ORIGIN: originFor(port),
    DATABASE_URL: 'mysql+pymysql://courseapp:' + config.LOCAL_DB_PASSWORD +
      '@127.0.0.1:' + dbPort + '/' + db + '?charset=utf8mb4' }
  function start(args, extra = {}) {
    return spawn(python, ['-m', ...args], { cwd: backend, env: { ...env, ...extra },
      windowsHide: true, stdio: ['ignore', 'inherit', 'inherit'] })
  }
  async function execute(args, extra) {
    if (await exited(start(args, extra)) !== 0) throw new Error(args[0] + ' failed')
  }
  await execute(['alembic', 'upgrade', 'head'])
  if (test) return execute(['pytest', '-q', '-rs', '--tb=short'])
  if (action !== 'dev') {
    await execute(['app.seed_demo'], { DEMO_PASSWORD: config.DEMO_PASSWORD })
    if (action === 'seed') return
  }

  const apiPort = validPort(port - 1)
  await checkFree(apiPort)
  const target = originFor(apiPort)
  const vite = createRequire(join(root, 'frontend', 'package.json'))('vite')
  const web = await vite.createServer({ root: join(root, 'frontend'),
    server: { host: '127.0.0.1', port, strictPort: true,
      proxy: { '/api': { target }, '/health/ready': { target } } } })
  const api = start(['uvicorn', 'app.main:create_app', '--factory', '--host', '127.0.0.1',
    '--port', String(apiPort), '--no-access-log'])
  const done = exited(api)
  try {
    for (let attempt = 0; attempt < 40; attempt++) {
      await delay(250)
      if (api.exitCode !== null) throw new Error('API exited during startup')
      try {
        const ready = await loopbackFetch(target + '/health/ready', {}, apiPort)
        if (ready.status === 200) break
      } catch (error) {
        if (error.code !== 'ECONNREFUSED') throw error
      }
      if (attempt === 39) throw new Error('API readiness timed out')
    }
    await web.listen()
    console.log('Local development:', originFor(port))
    if (action === 'dev') {
      await Promise.race([once(process, 'SIGINT'), done.then(() => {
        throw new Error('API stopped')
      })])
    } else {
      await runSmoke({ port, secret: config.DEMO_PASSWORD,
        fetchFn: (url, options) => loopbackFetch(url, options, port),
        fixture: { eligible: 'demo_leader', sameCoursePeer: 'demo_member', otherCourse: 'demo_outside',
          teacher: 'demo_teacher', admin: 'demo_admin', noCreate: 'demo_member' } })
    }
  } finally {
    await web.close()
    api.kill()
    await done
  }
}

async function main() {
  if (process.argv.length !== 3 || !['seed', 'dev', 'test', 'smoke'].includes(action)) {
    throw new Error('Usage: node scripts/podman.mjs seed|dev|test|smoke')
  }
  if (process.platform !== 'win32' || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(distro)) {
    throw new Error('Requires Windows and a local WSL distribution.')
  }
  const config = ephemeral ? { DEV_WEB_PORT: process.env.CPAC_TEST_PORT || '18180',
    LOCAL_DB_PASSWORD: secret(), APP_SESSION_SECRET: secret(), DEMO_PASSWORD: secret() }
    : parseDevConfig(await readFile(join(root, '.env.local'), 'utf8'))
  const port = validPort(config.DEV_WEB_PORT)
  if (action === 'dev' || action === 'smoke') {
    await checkFree(port)
    await checkFree(validPort(port - 1))
  }
  const owner = ephemeral ? randomBytes(10).toString('hex') : checkoutId(root + '/' + config.COMPOSE_PROJECT_NAME)
  const name = 'cpac-' + owner + '-' + (ephemeral ? action : 'dev')
  console.log('Starting isolated Podman MySQL:', name)
  const db = wsl()
  const stopped = exited(db)
  const output = createInterface({ input: db.stdout })
  db.stdin.write(JSON.stringify({ name, password: config.LOCAL_DB_PASSWORD }) + '\n')
  let server
  try {
    const first = await output[Symbol.asyncIterator]().next()
    if (first.done) throw new Error('WSL MySQL failed to start')
    server = bridge(validPort(first.value))
    await once(server, 'listening')
    await run(config, server.address().port)
  } finally {
    server?.close()
    db.stdin.end()
    if (await stopped !== 0) throw new Error('Check local WSL and Podman status for ' + name)
  }
}

main().catch(error => {
  console.error(error.message)
  process.exitCode = 1
})

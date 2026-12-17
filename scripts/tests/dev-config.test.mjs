import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { once } from 'node:events'
import test from 'node:test'
import {
  actualProject, checkoutId, composeArgs, dockerEnv, isLocalDockerHost, originFor,
  parseDevConfig, parseInitArgs, SECRET_KEYS, validPort, validProject,
} from '../dev-config.mjs'
import { loopbackFetch, requireLocalURL } from '../local-http.mjs'

const text = (name = 'cpac-team', port = 8081) =>
  ['COMPOSE_PROJECT_NAME=' + name, 'DEV_WEB_PORT=' + port,
    ...SECRET_KEYS.map((key, i) => key + '=' + String(i).repeat(64))].join('\n') + '\n'

test('init defaults are reproducible via injected random source; invalid input is refused', () => {
  assert.deepEqual(parseInitArgs([], () => 'random'), { project: 'cpac-random', port: 8080 })
  assert.deepEqual(parseInitArgs(['--project', 'cpac-t1', '--port', '8081']), { project: 'cpac-t1', port: 8081 })
  for (const s of ['cpac-', 'myproject', 'cpac-A', 'cpac-a-', 'cpac-a_b', 'cpac-../a']) {
    assert.throws(() => validProject(s))
  }
  for (const s of ['1023', '65536', '08', '8080.5', 'http://127.0.0.1:8080', ' 8080']) {
    assert.throws(() => validPort(s))
  }
  assert.throws(() => parseInitArgs(['--port', '8081', '--port', '8082']))
  assert.throws(() => parseInitArgs(['--host', 'example.invalid']))
})

test('env parsing allows generated LF, Windows CRLF and BOM, refuses unsafe/legacy entries', () => {
  assert.equal(parseDevConfig('\uFEFF' + text().replace(/\n/g, '\r\n')).DEV_WEB_PORT, '8081')
  assert.throws(() => parseDevConfig(text() + 'DOCKER_HOST=example\n'))
  assert.throws(() => parseDevConfig(text() + 'DEV_WEB_PORT=8082\n'))
  assert.throws(() => parseDevConfig(text().replace('DEV_WEB_PORT=8081\n', '')), /Add COMPOSE_PROJECT_NAME/)
  assert.throws(() => parseDevConfig(text().replace('LOCAL_DB_PASSWORD=', 'LOCAL_DB_PASSWORD=unsafe-')))
})

test('same logical name in different checkouts gets distinct projects and shell overrides are excluded', () => {
  const a = checkoutId('/home/alex/repo-alpha', 'linux')
  const b = checkoutId('/home/alex/repo-beta', 'linux')
  assert.notEqual(actualProject('cpac-team', a), actualProject('cpac-team', b))
  assert.equal(checkoutId('C:\\Local\\Repo', 'win32'), checkoutId('c:\\local\\repo', 'win32'))
  const c = parseDevConfig(text())
  const env = dockerEnv({ COMPOSE_FILE: 'wrong', compose_project_name: 'wrong',
    dev_web_port: '8188', DEMO_PASSWORD: 'wrong', DOCKER_CONTEXT: 'remote', DOCKER_HOST: 'wrong',
    DEV_CHECKOUT_ID: 'wrong', PATH: '/bin' }, c, a)
  assert.equal(env.COMPOSE_PROJECT_NAME, actualProject('cpac-team', a))
  assert.equal(env.DEV_WEB_PORT, '8081')
  assert.equal(env.DEMO_PASSWORD, c.DEMO_PASSWORD)
  assert.ok(!('COMPOSE_FILE' in env || 'compose_project_name' in env || 'dev_web_port' in env))
  assert.ok(!('DOCKER_CONTEXT' in env || 'DOCKER_HOST' in env))
  assert.equal(env.PATH, '/bin')
  assert.deepEqual(composeArgs('default', '/repo folder', '/repo folder/.env.local',
    '/repo folder/compose.yaml', 'cpac-team', a),
    ['--context', 'default', 'compose', '--project-directory', '/repo folder', '--env-file',
      '/repo folder/.env.local', '-f', '/repo folder/compose.yaml', '-p', actualProject('cpac-team', a)])
})

test('runtime endpoints are restricted to local Docker socket and validated demo ports', () => {
  assert.ok(isLocalDockerHost('unix:///var/run/docker.sock'))
  assert.ok(isLocalDockerHost('npipe:////./pipe/docker_engine'))
  for (const h of ['ssh://host.example', 'tcp://127.0.0.1:2375', 'npipe:////remote/pipe/docker_engine', 'unix://remote/socket']) {
    assert.ok(!isLocalDockerHost(h))
  }
  assert.equal(requireLocalURL(originFor(8081) + '/api/projects', 8081), '/api/projects')
  for (const address of ['http://localhost:8081/api/projects', 'http://127.0.0.1:8082/api/projects',
    'https://example.invalid/api/projects', 'http://127.0.0.1:8081/assets/x', 'http://127.0.0.1:8081/api/a#z']) {
    assert.throws(() => requireLocalURL(address, 8081))
  }
})

test('HTTP transport posts to loopback and does not follow redirects', async () => {
  const routes = []
  const server = createServer((req, res) => {
    routes.push(req.url)
    if (req.url === '/api/redirect') {
      res.writeHead(302, { Location: '/api/must-not-follow' })
      res.end()
      return
    }
    const received = []
    req.on('data', (piece) => received.push(piece))
    req.on('end', () => {
      res.setHeader('Set-Cookie', ['example=synthetic; HttpOnly'])
      res.end(Buffer.concat(received))
    })
  })
  server.listen(0, '127.0.0.1')
  try {
    await once(server, 'listening')
    const {port} = server.address()
    const response = await loopbackFetch(originFor(port) + '/api/mock', { method: 'POST', body: 'sample' }, port)
    assert.equal(response.status, 200)
    assert.equal(await response.text(), 'sample')
    assert.deepEqual(response.headers.getSetCookie(), ['example=synthetic; HttpOnly'])
    await assert.rejects(loopbackFetch(originFor(port) + '/api/redirect', { method: 'GET' }, port), /Redirects/)
    assert.deepEqual(routes, ['/api/mock', '/api/redirect'])
  } finally {
    server.close()
  }
})

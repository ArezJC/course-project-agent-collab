import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { once } from 'node:events'
import { createServer } from 'node:net'
import { fileURLToPath } from 'node:url'
import test from 'node:test'

const script = fileURLToPath(new URL('../podman.mjs', import.meta.url))

function refusal(args, env, message) {
  const result = spawnSync(process.execPath, [script, ...args], {
    env: { ...process.env, CPAC_WSL_DISTRO: 'Arch', ...env },
    encoding: 'utf8', timeout: 5000, windowsHide: true,
  })
  assert.equal(result.status, 1)
  assert.match(result.stderr, message)
  assert.doesNotMatch(result.stdout, /Starting isolated/)
}

test('Podman command refuses arbitrary container operations', () => {
  refusal(['stop', 'mysql'], {}, /Usage/)
})

test('Podman command rejects invalid WSL or port values before startup', { skip: process.platform !== 'win32' }, () => {
  refusal(['test'], { CPAC_WSL_DISTRO: '--help' }, /distribution/)
  refusal(['smoke'], { CPAC_TEST_PORT: '1024' }, /port/)
})

test('smoke refuses occupied API port before creating a database', { skip: process.platform !== 'win32' }, async t => {
  const server = createServer().listen(0, '127.0.0.1')
  t.after(() => server.close())
  await once(server, 'listening')
  refusal(['smoke'], { CPAC_TEST_PORT: String(server.address().port + 1) }, /EADDRINUSE/)
})

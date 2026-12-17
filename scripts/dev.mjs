import { execFile } from 'node:child_process'
import { readFile, realpath } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import {
  CONFIG, checkoutId, composeArgs, dockerEnv, isLocalDockerHost, originFor, parseDevConfig,
} from './dev-config.mjs'
import { loopbackFetch } from './local-http.mjs'

const docker = promisify(execFile)
const command = new Set(['config', 'up', 'status', 'seed', 'smoke', 'down'])
const services = new Set(['api', 'db', 'migrate', 'seed', 'web'])
const contextName = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/

async function dockerOut(args, cwd, env, timeout = 30000) {
  try {
    const result = await docker('docker', args, {
      cwd, env, timeout, maxBuffer: 2 * 1024 * 1024, windowsHide: true,
    })
    return result.stdout.trim()
  } catch (error) {
    // Do not print command output, stderr, arguments, environment, or full paths.
    if (error.code === 'ENOENT') throw new Error('Docker is not installed or not on PATH.')
    const part = args.includes('compose') ? 'Compose' : 'Docker context'
    throw new Error(part + ' command failed. Check that the local engine is running, Compose v2 is available and the configured loopback port is free.')
  }
}

export async function main(args) {
  if (args.length !== 1 || !command.has(args[0])) {
    throw new Error('Usage: node scripts/dev.mjs config|up|status|seed|smoke|down')
  }
  const action = args[0]
  let root, content
  try {
    root = await realpath(fileURLToPath(new URL('../', import.meta.url)))
    content = await readFile(join(root, CONFIG), 'utf8')
  } catch {
    throw new Error('Could not read .env.local in this checkout; run node scripts/init-local-env.mjs first.')
  }
  const config = parseDevConfig(content)
  const owner = checkoutId(root)
  const env = dockerEnv(process.env, config, owner)
  const context = await dockerOut(['context', 'show'], root, env)
  if (!contextName.test(context)) throw new Error('Docker selected an invalid context name.')
  const host = await dockerOut(['context', 'inspect', context, '--format', '{{.Endpoints.docker.Host}}'], root, env)
  if (!isLocalDockerHost(host)) throw new Error('Only a Docker context backed by a local Unix socket or Windows named pipe is permitted.')
  const prefix = composeArgs(context, root, join(root, CONFIG), join(root, 'compose.yaml'), config.COMPOSE_PROJECT_NAME, owner)
  const invoke = (tail, timeout) => dockerOut([...prefix, ...tail], root, env, timeout)
  const origin = originFor(config.DEV_WEB_PORT)

  switch (action) {
    case 'config':
      await invoke(['config', '--quiet'])
      console.log('Local Compose config is valid for', origin)
      break
    case 'up':
      await invoke(['up', '--detach', '--build', '--wait'], 15 * 60 * 1000)
      console.log('Local stack is ready at', origin)
      break
    case 'status': {
      const output = await invoke(['ps', '--status', 'running', '--services'])
      const running = output.split(/\r?\n/).filter((name) => services.has(name)).sort()
      console.log('Running local services:', running.join(', ') || 'none')
      break
    }
    case 'seed':
      await invoke(['--profile', 'bootstrap', 'run', '--rm', 'seed'], 5 * 60 * 1000)
      console.log('Synthetic demo data created for this checkout.')
      break
    case 'smoke': {
      const bound = await invoke(['port', 'web', '8080'])
      if (bound !== origin.slice('http://'.length)) {
        throw new Error('The configured local port is not published by this checkout. Start its stack first.')
      }
      const { runSmoke } = await import('./smoke-demo.mjs')
      try {
        await runSmoke({
          fetchFn: (url, opts) => loopbackFetch(url, opts, config.DEV_WEB_PORT),
          secret: config.DEMO_PASSWORD, port: config.DEV_WEB_PORT,
          fixture: {
            eligible: 'demo_leader', sameCoursePeer: 'demo_member', otherCourse: 'demo_outside',
            teacher: 'demo_teacher', admin: 'demo_admin', noCreate: 'demo_member',
          },
        })
      } catch {
        throw new Error('Local smoke failed. Verify the stack is seeded and review the last completed step.')
      }
      break
    }
    case 'down':
      await invoke(['down'], 2 * 60 * 1000)
      console.log('Stopped this checkout stack. Its database volume was preserved.')
      break
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
}

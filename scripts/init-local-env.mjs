import { randomBytes } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { parseDevConfig, parseInitArgs, SECRET_KEYS } from './dev-config.mjs'

const file = new URL('../.env.local', import.meta.url)

try {
  const args = process.argv.slice(2)
  const requested = parseInitArgs(args)
  const prefix = ['COMPOSE_PROJECT_NAME=' + requested.project, 'DEV_WEB_PORT=' + requested.port]
  const values = SECRET_KEYS.map((name) => name + '=' + randomBytes(32).toString('hex'))
  try {
    await writeFile(file, [...prefix, ...values].join('\n') + '\n', {
      encoding: 'utf8', flag: 'wx', mode: 0o600,
    })
    console.log('Created .env.local for this checkout; keep it private. Loopback port:', requested.port)
  } catch (error) {
    if (error.code !== 'EEXIST') throw new Error('Could not create the private .env.local file.')
    let existing
    try { existing = await readFile(file, 'utf8') } catch {
      throw new Error('Existing .env.local was not changed and cannot be read.')
    }
    const current = parseDevConfig(existing)
    if ((args.includes('--project') && current.COMPOSE_PROJECT_NAME !== requested.project) ||
        (args.includes('--port') && Number(current.DEV_WEB_PORT) !== requested.port)) {
      throw new Error('Existing .env.local was not changed. Stop the old stack before editing its project or port.')
    }
    console.log('Kept the existing .env.local unchanged. Loopback port:', current.DEV_WEB_PORT)
  }
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}

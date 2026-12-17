import { randomBytes } from 'node:crypto'
import { writeFile } from 'node:fs/promises'

const file = new URL('../.env.local', import.meta.url)
const names = ['LOCAL_DB_PASSWORD', 'LOCAL_DB_ROOT_PASSWORD', 'APP_SESSION_SECRET', 'DEMO_PASSWORD']
const contents = names.map((name) => name + '=' + randomBytes(32).toString('hex')).join('\n') + '\n'
try {
  await writeFile(file, contents, { encoding: 'utf8', flag: 'wx', mode: 0o600 })
  console.log('Created .env.local for local demonstration. Do not commit or share it.')
} catch (error) {
  if (error.code !== 'EEXIST') throw error
  console.log('Kept the existing .env.local unchanged.')
}

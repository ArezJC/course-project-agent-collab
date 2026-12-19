import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const read = file => readFileSync(new URL('../../docs/development/' + file, import.meta.url), 'utf8')
const ids = (text, pattern) => [...text.matchAll(pattern)].map(match => match[1])
const requirements = text => ids(text, /^\| (N?FR-\d+) \|/gm)
const [cases, matrix] = read('05-acceptance.md').split('## Traceability')

test('each SRS requirement has one matrix row with defined test cases', () => {
  const source = requirements(read('01-srs.md'))
  const defined = ids(cases, /^\| (TC-\d+) /gm)
  assert.ok(source.length && defined.length && matrix)
  assert.equal(new Set(source).size, source.length)
  assert.equal(new Set(defined).size, defined.length)
  assert.deepEqual(requirements(matrix).sort(), source.sort())
  const used = new Set()
  for (const row of matrix.split('\n').filter(line => requirements(line).length)) {
    const refs = ids(row.split('|')[2], /(TC-\d+)(?:\.[A-Z])?/g)
    assert.ok(refs.length, row)
    for (const ref of refs) used.add(ref)
  }
  assert.deepEqual(used, new Set(defined))
})

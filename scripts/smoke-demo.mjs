import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { pathToFileURL } from 'node:url'

const BASE = 'http://127.0.0.1:8080'

export async function runSmoke({ fetchFn, secret, fixture, uuid = randomUUID, log = console.log }) {
  assert.ok(typeof secret === 'string' && secret.length >= 12, 'Load only the local demo .env.local')
  for (const role of ['eligible','sameCoursePeer','otherCourse','teacher','admin','noCreate']) {
    assert.ok(fixture[role], 'Missing local fixture username: ' + role)
  }

  async function api(path, options = {}) {
    assert.ok(/^\/(?:api\/|health\/)/.test(path), 'Only the local demo API is allowed')
    const method = options.method || 'GET'
    const headers = {}
    if (method !== 'GET') headers.Origin = BASE
    if (options.session) headers.Cookie = options.session.cookie
    if (options.session && options.csrf !== false && method !== 'GET') headers['X-CSRF-Token'] = options.session.csrf
    if (options.idem) headers['Idempotency-Key'] = options.idem
    if (options.body != null) headers['Content-Type'] = 'application/json'
    const res = await fetchFn(BASE + path, {
      method, headers, redirect: 'error', signal: AbortSignal.timeout(5000),
      body: options.body == null ? undefined : JSON.stringify(options.body),
    })
    const raw = await res.text()
    let json
    try { json = raw ? JSON.parse(raw) : null } catch { json = null }
    return { status: res.status, json, setCookie: res.headers.getSetCookie?.() || [] }
  }

  function status(result, expected, label) {
    const offered = Array.isArray(expected) ? expected : [expected]
    assert.ok(offered.includes(result.status), label + ': expected ' + offered.join('/') + ', received ' + result.status + (result.json?.code ? ' (' + result.json.code + ')' : ''))
    return result.json
  }

  async function login(username) {
    const r = await api('/api/auth/login', { method: 'POST', body: { username, password: secret } })
    const b = status(r, 200, 'Login as demo fixture ' + username)
    assert.equal(b.username, username)
    assert.ok(b.csrf_token)
    const cookie = r.setCookie.find((x) => /;\s*HttpOnly(?:;|$)/i.test(x))
    assert.ok(cookie, 'Expected server session HttpOnly cookie')
    return { cookie: cookie.split(';', 1)[0], csrf: b.csrf_token, id: b.id }
  }

  const session = await login(fixture.eligible)
  const me = status(await api('/api/auth/me', { session }), 200, 'Current session')
  assert.equal(me.id, session.id)
  status(await api('/health/ready'), 200, 'Service readiness through web proxy')
  status(await api('/api/projects'), 401, 'Anonymous project list')
  log('TC-01 / session subcase: login, current user, and anonymous refusal')

  const courses = status(await api('/api/courses', { session }), 200, 'Eligible student courses')
  const course = courses.find((c) => c.can_create_project)
  assert.ok(course, 'Seed should include a course where the student may create')
  const initialProjects = status(await api('/api/projects', { session }), 200, 'Project-specific roles')
  assert.ok(initialProjects.some((p) => p.course_id === course.id && p.my_role === 'LEADER'))
  assert.ok(initialProjects.some((p) => p.course_id === course.id && p.my_role === 'MEMBER'))
  const peer = await login(fixture.sameCoursePeer)
  const outsider = await login(fixture.otherCourse)
  const teacher = await login(fixture.teacher)
  const admin = await login(fixture.admin)
  const noCreate = await login(fixture.noCreate)
  const peerCourses = status(await api('/api/courses', { session: peer }), 200, 'Same-course peer courses')
  assert.ok(peerCourses.some((c) => c.id === course.id), 'Seed peer must be in the same course')
  const outsiderCourses = status(await api('/api/courses', { session: outsider }), 200, 'Other-course student courses')
  assert.ok(!outsiderCourses.some((c) => c.id === course.id), 'Seed outsider must not be in the selected course')
  const noCreateCourses = status(await api('/api/courses', { session: noCreate }), 200, 'Student without project-create grant')
  assert.equal(noCreateCourses.find((c) => c.id === course.id)?.can_create_project, false)
  const create = (who, key, body, csrf = true) => api('/api/projects', { method: 'POST', session: who, body, idem: key, csrf })
  const body = { course_id: course.id, title: 'DEV-010 本地验收 ' + uuid(), raw_requirement: '使用完全虚构的课程示例验证立项。' }
  status(await create(session, uuid(), body, false), 403, 'Write without CSRF token')
  status(await create(noCreate, uuid(), body), 403, 'Same-course student without create grant')
  status(await create(outsider, uuid(), body), 404, 'Student cannot create in invisible course')
  log('TC-01 / TC-12.A subcases: request protection and course eligibility')

  const key = uuid()
  const [createdResponse, repeatedResponse] = await Promise.all([create(session, key, body), create(session, key, body)])
  const created = status(createdResponse, 201, 'Create project')
  const repeated = status(repeatedResponse, 201, 'Same-key concurrent replay')
  assert.ok(Number.isInteger(created.id))
  assert.equal(created.id, repeated.id)
  assert.equal(created.course_id, course.id)
  assert.equal(created.current_stage, 'REQUIREMENT')
  assert.equal(created.my_role, 'LEADER')
  const mismatch = status(await create(session, key, { ...body, title: body.title + ' 不同正文' }), 409, 'Same key with changed body')
  assert.equal(mismatch?.code, 'IDEMPOTENCY_MISMATCH')
  const ownProjects = status(await api('/api/projects', { session }), 200, 'Leader list')
  assert.equal(ownProjects.filter((p) => p.title === body.title).length, 1)
  log('TC-12.A / TC-16 subcases: leader creation, one project for concurrent same-key requests, one 409 for different body')

  const path = '/api/projects/' + created.id
  assert.equal(status(await api(path, { session }), 200, 'Leader detail').id, created.id)
  assert.equal(status(await api(path, { session: teacher }), 200, 'Own-course teacher detail').id, created.id)
  for (const [label, actor] of [['same-course peer', peer], ['other-course student', outsider], ['platform admin', admin]]) {
    const list = status(await api('/api/projects', { session: actor }), 200, label + ' project list')
    assert.ok(!list.some((p) => p.id === created.id), label + ' should not list the project')
    status(await api(path, { session: actor }), 404, label + ' project detail')
  }
  status(await api('/api/auth/logout', { method: 'POST', session }), 204, 'Logout')
  status(await api('/api/auth/me', { session }), 401, 'Previous session after logout')
  log('TC-01 subcases: leader and own-course teacher can read; peer, cross-course student, and admin cannot; logout revokes session')
  log('HTTP smoke subcases only. Separately inspect database event, replay authorization, rollback, production cookies, and browser.')
  return { created: created.id }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await runSmoke({
      fetchFn: fetch, secret: process.env.DEMO_PASSWORD,
      fixture: {
        eligible: 'demo_leader', sameCoursePeer: 'demo_member', otherCourse: 'demo_outside',
        teacher: 'demo_teacher', admin: 'demo_admin', noCreate: 'demo_member',
      },
    })
  } catch (error) {
    console.error('Local smoke verification failed:', error.message)
    process.exitCode = 1
  }
}

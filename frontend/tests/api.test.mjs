import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

test("请求键仅复用同一规范化内容", () => {
  const cmd=api.createCommand()
  const form={course_id:1,title:" x ",initial_requirement:""}
  const first=cmd(form,"csrf")
  assert.equal(first.body.title,"x")
  assert.equal(first.key,cmd({...form,title:"x"},"csrf").key)
  assert.notEqual(first.key,cmd({...form,course_id:2},"csrf").key)
  assert.equal(first.key,cmd(form,"csrf").key)
  assert.notEqual(first.key,api.createCommand()(form,"csrf").key)
})

test("校验结构及状态，丢弃陈旧结果",()=>{
  const row={id:1,course_id:1,title:"x",project_role:"MEMBER",stage:"REQUIREMENT",stage_version:1}
  assert.ok(api.list([row]))
  assert.equal(api.detail(row),false)
  assert.equal(api.list([{...row,stage:"unknown"}]),false)
  assert.equal(api.session({user:{role:"ADMIN"}}),false)
  const begin=api.latestOnly(),old=begin(),fresh=begin()
  assert.equal(old(),false)
  assert.equal(fresh(),true)
})

test("限定同源，传递请求头并拒绝伪成功",async t=>{
  const cmd={csrf:"token",key:"test",body:{title:"x"}}
  const fn=t.mock.method(globalThis,"fetch",async (_path,init)=>{
    assert.equal(init.headers.get("X-CSRF-Token"),cmd.csrf)
    assert.equal(init.headers.get("Idempotency-Key"),cmd.key)
    assert.equal(init.body,JSON.stringify(cmd.body))
    return Response.json({id:42},{status:201})
  })
  await assert.rejects(api.request("//example.org",api.result,cmd))
  assert.equal(fn.mock.callCount(),0)
  assert.deepEqual(await api.request("/api/projects",api.result,cmd),{id:42})
  fn.mock.mockImplementation(async()=>Response.json({id:"42"}))
  await assert.rejects(api.request("/api/projects",api.result,cmd),/INVALID_RESPONSE/)
  fn.mock.mockImplementation(async()=>Response.json({code:"IDEMPOTENCY_MISMATCH",request_id:"ref1"},{status:409}))
  await assert.rejects(api.request("/api/projects",api.result,cmd),e=>e.status===409 && api.requestId(e)==="ref1")
  fn.mock.mockImplementation(async()=>new Response("offline",{status:503,headers:{"X-Request-ID":"ref2"}}))
  await assert.rejects(api.request("/api/projects",api.result,cmd),e=>e.status===503 && api.requestId(e)==="ref2")
})

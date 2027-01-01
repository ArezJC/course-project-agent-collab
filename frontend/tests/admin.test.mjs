import { test } from "node:test"
import assert from "node:assert/strict"
import * as a from "../src/admin/contracts.ts"
import { request,session } from "../src/api.ts"

test("管理员只进入六个合法页签，师生直访后台拒绝",()=>{
  assert.equal(a.tabs.length,6)
  for(const tab of a.tabs){
    const hash="#admin/"+tab
    assert.equal(a.destination("ADMIN",hash).tab,tab)
    for(const role of ["TEACHER","STUDENT"])assert.ok(a.destination(role,hash).denied)
  }
  for(const hash of ["","#project/1","#admin/unknown","#admin/../courses"])
    assert.equal(a.destination("ADMIN",hash).tab,"users")
  assert.equal(a.destination("STUDENT","#project/1").denied,false)
})

test("筛选参数编码与强版本条件遵循同源客户端",async t=>{
  const path=a.query("users",{display_name:"李 明&乙",active:false,limit:20,cursor:null})
  assert.equal(new URLSearchParams(path.split("?")[1]).get("display_name"),"李 明&乙")
  assert.ok(!path.includes("cursor") && path.includes("active=false"))
  const call=t.mock.method(globalThis,"fetch",async (url,init)=>{
    if(init.method==="PATCH"){
      assert.equal(init.headers.get("If-Match"),'"users-1-2"')
      assert.equal(init.headers.get("X-CSRF-Token"),"sample")
    }
    return Response.json({items:[],next_cursor:null})
  })
  await request(path,a.page(a.person))
  await request(a.query("users/1"),a.page(a.person),{method:"PATCH",body:{active:false},etag:'"users-1-2"',csrf:"sample"})
  for(const url of ["//outside","/api/admin/../users?name=x","/api/admin/users?name=x#data"])
    await assert.rejects(request(url,a.page(a.person)))
  assert.equal(call.mock.callCount(),2)
})
test("新增和发布仅在目标、内容及版本一致时重用请求键",()=>{
  const submit=a.command(),body={reason:"恢复"}
  const key=submit("a",body,"s","v1").key
  assert.equal(submit("a",body,"s","v1").key,key)
  assert.notEqual(submit("a",body,"s","v2").key,key)
  assert.notEqual(submit("b",body,"s","v1").key,key)
  assert.notEqual(submit("a",{reason:"发布"},"s","v1").key,key)
  assert.notEqual(a.command()("a",body,"s","v1").key,key)
})
test("师生账号仅有合法归属和权限，拒绝敏感数据",()=>{
  const user={id:1,version:1,resource_etag:'"users-1-1"',active:false,role:"STUDENT",username:"test",
    display_name:"示例",college_id:null,class_id:2,can_create_course:false,credential_ready:false,permissions:["STUDENT"]}
  assert.ok(a.person(user))
  for(const patch of [{active:true},{role:"ADMIN"},{college_id:1},{can_create_course:true},{version:2},{password_hash:"unexpected"}])
    assert.equal(a.person({...user,...patch}),false)
  assert.ok(a.person({...user,role:"TEACHER",college_id:1,class_id:null,can_create_course:true,permissions:["MANAGE_OWN_COURSES","CREATE_COURSE"]}))
})
test("层级、分页和版本均须与目标匹配",()=>{
  const row={id:1,version:1,resource_etag:'"majors-1-1"',name:"专业",active:true,code:"A",college_id:2}
  assert.ok(a.page(a.org("majors"))({items:[row],next_cursor:1}))
  assert.equal(a.org("classes")(row),false)
  assert.equal(a.org("majors")({...row,major_id:1}),false)
  assert.equal(a.page(a.person)({items:[],next_cursor:2}),false)
})
const at="2027-01-01T00:00:00Z"
test("五角色配置须完整、唯一，恢复参数不夹带发布元数据",()=>{
  const items=a.roles.map(role_code=>({role_code,version:1,resource_etag:'"agent-'+role_code+'-1"',published_at:at,published_by:null,
    model_id:"deepseek-flash",instruction_version:"v1",max_input_tokens:900,max_output_tokens:600,timeout_ms:1000,
    allowed:{instruction_versions:["v1"],model_ids:["deepseek-flash"],max_input_tokens:[1,16000],max_output_tokens:[1,2048],timeout_ms:[1,40000]}}))
  assert.ok(a.agents({items,next_cursor:null}))
  assert.ok(!a.agents({items:items.map(()=>items[0]),next_cursor:null}))
  for(const patch of [{model_id:"unknown"},{timeout_ms:40001},{instruction_version:"v2"},{role_code:"unknown"},{version:2}])
    assert.equal(a.agent({...items[0],...patch}),false)
  assert.equal(Object.keys(a.values(items[0])).length,5)
})
test("时间窗、心跳过期、无数据、未知和零分别处理",()=>{
  const health={from:at,to:at,sampled_at:at,heartbeat_at:null,worker:"UNKNOWN",service:"UNKNOWN",failed:2,timed_out:1,queued:0,running:1}
  assert.ok(a.health(health))
  const normal={...health,worker:"HEALTHY",service:"HEALTHY"}
  assert.ok(!a.health(normal))
  assert.ok(!a.health({...normal,heartbeat_at:"2026-12-31T23:59:40Z"}))
  assert.ok(a.health({...normal,heartbeat_at:at}))
  assert.throws(()=>a.timeFilter("2027-01-02","2027-01-01"))
  assert.ok(a.platformUsage({roles:[],to:at}))
  const r={role:"req_analyst",attempts:1,input_tokens:null,output_tokens:null,estimated_cny:null,reserved:3,unpriced:0,unknown:1}
  assert.ok(a.platformUsage({roles:[r],to:at}))
  assert.ok(!a.platformUsage({roles:[{...r,unknown:2}],to:at}))
  assert.ok(a.platformUsage({roles:[{...r,unknown:0,input_tokens:0,output_tokens:0,estimated_cny:"0.000000"}],to:at}))
})
test("审计与故障分开校验，拒绝原文和凭据字段",()=>{
  const common={id:1,request_id:"a".repeat(32),occurred_at:at}
  const event={...common,actor_id:1,action:"CREATE_USERS",target_type:"users",target_id:"2",result:"SUCCESS",
    reason_code:"APPLIED",before_version:null,after_version:1}
  const fault={...common,level:"ERROR",component:"HTTP",error_code:"UNAVAILABLE"}
  assert.ok(a.audit(event) && a.fault(fault))
  assert.ok(!a.audit({...event,body:"text"}) && !a.fault({...fault,token:"text"}))
  assert.ok(!a.audit(fault) && !a.fault(event))
})

test("登录与恢复会话必须包含布尔建课权，且仅教师可获授",()=>{
  const info={id:1,username:"demo",display_name:"教师",role:"TEACHER",can_create_course:true}
  const valid=patch=>session({user:{...info,...patch},demo:true,csrf_token:"test"})
  assert.ok(valid({}) && valid({can_create_course:false}))
  assert.ok(!valid({role:"ADMIN"}) && !valid({role:"STUDENT"}) && !valid({can_create_course:1}))
})

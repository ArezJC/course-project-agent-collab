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

test("补答按前序运行与规范化内容复用请求键",()=>{
  const send=api.requirementCommand()
  assert.deepEqual(send(null,"","csrf").body,{action:"GENERATE_SRS"})
  const first=send(7," 先到先得 ","csrf")
  assert.deepEqual(first.body,{action:"GENERATE_SRS",context_run_id:7,user_input:"先到先得"})
  assert.equal(send(7,"先到先得","csrf").key,first.key)
  assert.notEqual(send(8,"先到先得","csrf").key,first.key)
  assert.notEqual(send(7,"抽签","csrf").key,first.key)
  assert.throws(()=>send(7,"  ","csrf"))
  assert.throws(()=>send(7,"字".repeat(4001),"csrf"))
})

test("恢复组长的最新追问并拒绝错误的项目、运行和状态",async t=>{
  const detail={id:2,course_id:1,title:"预约",stage:"REQUIREMENT",stage_version:1,
    project_role:"LEADER",members:[],activity:[{action:"REQUIREMENT_STARTED",created_at:"2026-12-27T12:00:00Z"}],
    actions:["GENERATE_SRS"],requirement_version:null,initial_requirement:"预约",requirement_run_id:7}
  const run={run_id:7,status:"NEEDS_HUMAN",mode:"SAMPLE",input_revision:1,context_run_id:null,
    result:{missing_questions:["谁先成功？"],answers:[]}}
  const fetchMock=t.mock.method(globalThis,"fetch",async path=>{
    if(path==="/api/projects/2")return Response.json(detail)
    assert.equal(path,"/api/projects/2/agent-runs/7")
    return Response.json(run)
  })
  assert.deepEqual((await api.projectDetail(2)).run,run)
  assert.equal(api.requirementRun({...run,status:"SUCCEEDED"}),false)
  assert.equal(api.requirementRun({...run,mode:"REAL"}),false)
  assert.equal(api.requirementRun({...run,result:{missing_questions:[" "],answers:[]}}),false)
  run.run_id=8
  await assert.rejects(api.projectDetail(2),/INVALID_RESPONSE/)
  detail.project_role="MEMBER"
  await assert.rejects(api.projectDetail(2),/INVALID_RESPONSE/)
  assert.equal(fetchMock.mock.callCount(),5)
  detail.id=3
  await assert.rejects(api.projectDetail(2),/INVALID_RESPONSE/)
})

test("复核必须覆盖本版全部条目，旧版补录 A2 后允许一次完整复核",()=>{
  const items=["F1","N1","A1","A2"].map((id,i)=>({id,text:"有效内容",
    kind:["FUNCTIONAL","CONSTRAINT","ACCEPTANCE","ACCEPTANCE"][i],
    related_ids:["F1","N1"].slice(0,Math.min(2,i))}))
  const draft={title:"预约",scope:"设备",items,missing_questions:[]}
  const advice={round:1,role:"arch_planner",candidate_version:2,verdict:"AGREE",
    checked_ids:items.map(i=>i.id),summary:"已复核"}
  const gate={gate_id:8,gate_kind:"SRS",run_id:9,status:"PENDING_CONFIRM",draft_version:2,
    feedback:null,draft,review:{author:"req_analyst",mode:"SAMPLE",feedback:"冲突结果",
      before:{...draft,items:items.slice(0,3)},rounds:[advice]}}
  const run={run_id:9,status:"SUCCEEDED",mode:"SAMPLE",input_revision:4,context_run_id:8,
    result:{answers:[{question:"规则",answer:"先到先得"},{question:"验收",answer:"一人成功"}],
      missing_questions:[]},gate}
  assert.ok(api.requirementRun(run))
  advice.candidate_version=1
  assert.equal(api.requirementRun(run),false)
  advice.candidate_version=2
  advice.checked_ids[3]="A1"
  assert.equal(api.requirementRun(run),false)
  assert.equal(api.decided({decision:"ACCEPT",stage:"REQUIREMENT",stage_version:1,
    gate_id:8,draft_version:2}),false)
})

test("正式需求必须与项目返回的文档编号和版本相符",async t=>{
  const project={id:2,course_id:1,title:"设备",project_role:"MEMBER",stage:"DESIGN_PLANNING",
    stage_version:2,requirement_version:1,requirement_document_id:5,
    members:[],actions:[],activity:[],initial_requirement:""}
  const doc={id:5,version:1,title:"设备",kind:"SRS",markdown:"# 正式版"}
  t.mock.method(globalThis,"fetch",async path=>{
    if(path==="/api/projects/2")return Response.json(project)
    assert.equal(path,"/api/projects/2/documents/5")
    return Response.json(doc)
  })
  assert.deepEqual((await api.projectDetail(2)).document,doc)
  doc.version=2
  await assert.rejects(api.projectDetail(2),/INVALID_RESPONSE/)
})

test("真实模型必须显式选择，失败用量未知时不得伪装已结算",()=>{
  const send=api.requirementCommand()
  const start=send(null,"","csrf","deepseek-flash")
  assert.equal(start.body.model,"deepseek-flash")
  assert.notEqual(start.key,send(null,"","csrf").key)
  const run={mode:"REAL",model:"deepseek-flash",error_code:null,status:"QUEUED",run_id:1,
    input_revision:1,context_run_id:null,result:{missing_questions:[],answers:[]},attempts:[]}
  assert.equal(api.requirementRun(run),true)
  assert.equal(api.requirementRun({...run,status:"SUCCEEDED"}),false)
  const a={attempt_no:1,role_code:"req_analyst",state:"UNKNOWN",reserved:256,input_tokens:null,output_tokens:null}
  const failed={...run,status:"FAILED",error_code:"PROVIDER_TIMEOUT",attempts:[a]}
  assert.equal(api.requirementRun(failed),true)
  assert.equal(api.requirementRun({...failed,error_code:null}),false)
  assert.equal(api.requirementRun({...failed,attempts:[{...a,state:"SETTLED"}]}),false)
  assert.equal(api.requirementRun({...failed,mode:"SAMPLE"}),false)
})

test("争议只用于补答，不能混入通过结论、缺项或伪造角色",()=>{
  const items=["F1","N1","A1","A2"].map((id,i)=>({id,text:"预约",
    kind:["FUNCTIONAL","CONSTRAINT","ACCEPTANCE","ACCEPTANCE"][i],
    related_ids:["F1","N1"].slice(0,Math.min(2,i))}))
  const draft={title:"预约",scope:"设备",items,missing_questions:[]}
  const round={role:"arch_planner",round:1,candidate_version:1,verdict:"ESCALATE",
    checked_ids:items.map(x=>x.id),summary:"需确认",findings:[]}
  const dispute={before:draft,draft,rounds:[round]}
  const run={mode:"REAL",model:"deepseek-flash",error_code:null,status:"NEEDS_HUMAN",run_id:2,
    input_revision:2,context_run_id:1,result:{answers:[],missing_questions:["请说明理由"],dispute},
    attempts:[{attempt_no:1,role_code:"arch_planner",reserved:128,state:"SETTLED",input_tokens:11,output_tokens:8}]}
  assert.ok(api.requirementRun(run))
  for(const invalid of [{role:"leader"},{verdict:"AGREE"},{checked_ids:["F1"]},{round:2}]) {
    dispute.rounds=[{...round,...invalid}]
    assert.equal(api.requirementRun(run),false)
  }
})

test("反向复核按版本与验收集合校验，教师只看待决摘要",()=>{
  const draft={architecture:"表单到服务",interface:"提交",contract_ref:"demo-v1",tasks:[{
    id:"T1",title:"表单",type:"SOURCE",delivery:"src/Form.vue",skills:["Vue"],
    hours:4,due_at:"2027-01-01",assignee_id:null,dependencies:[],
    checks:[{id:"T1-C1",item_id:"A1",text:"成功",contribution:"显示编号"},
      {id:"T1-C2",item_id:"A2",text:"冲突",contribution:"显示原因"}]}]}
  const batch={batch:1,checked_ids:["A1","A2"],missing:[],verdict:"AGREE"}
  const round={round:1,role:"req_analyst",candidate_version:3,batches:[batch],verdict:"AGREE"}
  const data={criteria:{A1:"成功",A2:"冲突"},team:[],run:{run_id:9,input_revision:3,status:"SUCCEEDED",
    gate_id:8,gate_status:"PENDING_CONFIRM",feedback:null,
    result:{draft,errors:[],review:{before:draft,rounds:[round]}}}}
  const valid=()=>api.validPlanning(data,"LEADER","DESIGN_PLANNING")
  assert.ok(valid())
  assert.ok(api.validPlanning({pending_version:3},"TEACHER","DESIGN_PLANNING"))
  assert.equal(api.validPlanning(data,"TEACHER","DESIGN_PLANNING"),false)
  assert.equal(api.validPlanning(data,"MEMBER","DESIGN_PLANNING"),false)
  round.candidate_version=2
  assert.equal(valid(),false)
  round.candidate_version=3
  batch.checked_ids=["A2","A2"]
  assert.equal(valid(),false)
  round.batches=[]
  assert.equal(valid(),false)
})

test("派发回执必须对应当前草案和开发阶段",()=>{
  const receipt={decision:"ACCEPT",gate_id:7,draft_version:2,stage_version:3,
    stage:"DEVELOPMENT",task_count:4,plan_version:2}
  assert.ok(api.planDecision(receipt))
  for(const patch of [{stage:"DESIGN_PLANNING"},{task_count:0},{plan_version:1}]){
    assert.equal(api.planDecision({...receipt,...patch}),false)
  }
})

test("只接受完整 Git SHA、只读绑定和可复核的成功快照",()=>{
  const sha="a".repeat(40)
  const refs={version:1,default_branch:"main",heads:{main:sha}}
  assert.ok(api.refs(refs))
  assert.ok(!api.refs({...refs,heads:{main:sha.slice(0,8)}}))
  const binding={repository:"demo/repo",read_only:true,version:1,default_branch:"main",
    resource_etag:'"repository-1-1"',platform:"GITHUB"}
  const job={job_id:1,binding_version:1,branch:"main",sha,status:"SUCCEEDED",error_code:null,
    sha256:"b".repeat(64),size_bytes:100}
  const row={target:null,binding,jobs:[job]}
  assert.ok(api.repository(row))
  assert.ok(!api.repository({...row,binding:{...binding,read_only:false}}))
  assert.ok(!api.repository({...row,jobs:[{...job,sha256:null}]}))
})

test("新绑定、换绑与解除使用不同的条件头",async t=>{
  const mock=t.mock.method(globalThis,"fetch",async ()=>new Response(null,{status:204}))
  for(const [method,etag] of [["PUT","*"],["PUT",'"repository-1-1"'],["DELETE",'"repository-1-2"']]){
    await api.request("/api/projects/1/repository",api.empty,{method,etag,csrf:"demo"})
    const init=mock.mock.calls.at(-1).arguments[1]
    assert.equal(init.method,method)
    assert.equal(init.headers.get(etag==="*"?"If-None-Match":"If-Match"),etag)
    assert.equal(init.headers.get("X-CSRF-Token"),"demo")
  }
})

test("协作设置拒绝未知策略、无版本名单和异常容量",()=>{
  assert.ok(api.policy({mode:"OFF",resource_etag:'"policy-1-0"'}))
  assert.ok(!api.policy({mode:"OTHER",resource_etag:'"policy-1-0"'}))
  assert.ok(api.profile({skills:["QA"],weekly_hours:0,resource_etag:'"profile-1-0"'}))
  assert.ok(!api.profile({skills:[],weekly_hours:169,resource_etag:'"profile-1-1"'}))
  assert.ok(!api.roster([{user_id:1,display_name:"甲",active:true,can_create:true}]))
  assert.ok(api.transfer({id:5,previous_id:1,target_id:2}))
  assert.ok(!api.transfer({id:5,previous_id:1,target_id:null}))
})

test("任务看板区分软依赖可开始和提交阻塞，拒绝矛盾结果",()=>{
  const task={task_id:"T3",title:"表单",task_type:"SOURCE",hours:4,task_version:2,status:"IN_PROGRESS",
    due_at:"2026-12-31T12:00:00Z",delivery:"form.vue",assignee_id:2,resource_etag:'"task-1-T3-2"',
    start_sha:"a".repeat(40),checks:[{check_id:"T3-C1",check_text:"冲突反馈"}],
    dependencies:[{kind:"SOFT",predecessor:"T2",contract_ref:"v1",blocks_start:false,blocks_submit:true}],
    start_blocked:false,submit_blocked:true}
  assert.ok(api.work([task]))
  assert.ok(!api.work([{...task,submit_blocked:false}]))
  assert.ok(!api.work([{...task,start_sha:"abc"}]))
  assert.ok(!api.started({task_version:1,start_sha:"abc"}))
})

import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

const at="2026-12-28T00:00:00Z"
test("未巡检、无风险、解释失败分别保留",()=>{
  const data={checked_at:null,failed_at:null,risks:[]}
  assert.ok(api.scan(data))
  assert.ok(api.scan({...data,checked_at:at}))
  const risk={id:1,task_id:"T1",kind:"BLOCKED",advice:null,created_at:at,opened_at:at,
    facts:{version:1,due_at:null,status:"TODO",assignee_id:null,blocked_by:["T2"]}}
  assert.ok(api.scan({...data,checked_at:at,risks:[risk]}))
  assert.equal(api.scan({...data,risks:[risk]}),false)
  assert.equal(api.scan({...data,checked_at:at,risks:[{...risk,kind:"UNKNOWN"}]}),false)
})
test("空分母和承接明细必须可以复算",()=>{
  const row={id:1,display_name:"甲",accepted:0,hours:0,assisted:0,on_time:0,active_events:2,assist_rate:null,tasks:[]}
  const valid=m=>api.stats({at,hours:0,on_time:0,task_count:0,members:[m]})
  assert.ok(valid(row))
  assert.equal(valid({...row,assist_rate:0}),false)
  const task={task_id:"T1",assisted:true,on_time:false,hours:4}
  const one={...row,accepted:1,hours:4,assisted:1,assist_rate:1,tasks:[task]}
  assert.ok(valid(one))
  assert.equal(valid({...one,hours:6}),false)
  assert.equal(valid({...one,accepted:2,hours:8,assisted:2,tasks:[task,task]}),false)
})
test("历史文档拒绝错版、错来源及缺失证据编号",()=>{
  const d={id:2,version:1,source_ref:"2/1/FAIL",kind:"REVIEW",submission_id:2,task_id:"T2",issuer_id:null,
    created_at:at,is_current:false,requirement_version:1,plan_version:2,markdown:"报告"}
  assert.ok(api.selectedDocument(d)(d))
  for(const patch of [{id:3},{version:3},{submission_id:null},{source_ref:"2/1/PASS"}])
    assert.equal(api.selectedDocument(d)({...d,...patch}),false)
})
test("用量未知和零分开，周报回执必须引用正式文档",()=>{
  const role={role:"req_analyst",attempts:1,unknown:1,reserved:12,input_tokens:null,output_tokens:null,
    estimated_cny:null,unpriced:0}
  assert.ok(api.usage({to:at,roles:[role]}))
  assert.equal(api.usage({to:at,roles:[{...role,estimated_cny:"0.000000"}]}),false)
  assert.ok(api.usage({to:at,roles:[{...role,unknown:0,reserved:0,input_tokens:0,output_tokens:0,estimated_cny:"0.000000"}]}))
  assert.equal(api.brief({run_id:1,mode:"SAMPLE",status:"SUCCEEDED"}),false)
})
test("项目概览识别失败重发，时间轴保留独立事件",()=>{
  const event={action:"REQUIREMENT_RETRIED",created_at:at}
  assert.ok(api.detail({id:1,course_id:1,title:"样例",stage:"REQUIREMENT",stage_version:1,
    project_role:"LEADER",initial_requirement:"",requirement_version:null,actions:[],members:[],activity:[event]}))
  assert.ok(api.timeline([{...event,id:"log-1",track:"USER",actor_id:1,detail:{version:2}}]))
})

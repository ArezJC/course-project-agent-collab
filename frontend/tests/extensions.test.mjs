import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

test("跨平台只读绑定与推送计数",()=>{
  const binding={platform:"GITEE",repository:"sample/course",version:1,default_branch:"main",
    read_only:true,resource_etag:'"repository-1-1"',pushes:{verified:2,unknown:1}}
  const check=patch=>api.repository({target:null,target_platform:"GITEE",binding:{...binding,...patch},jobs:[]})
  assert.ok(check({}))
  assert.ok(!check({platform:"other"}))
  assert.ok(!check({pushes:{verified:-1,unknown:1}}))
})

test("变更预览和申诉回执必须符合契约",()=>{
  const preview={change_id:2,before:"旧",after:"新",hours:3,impact:["T3"],reuse:["T1"],
    request:{item_id:"A2",reason:"提示",requirement_version:1,plan_version:1}}
  assert.ok(api.changePreview(preview))
  assert.ok(!api.changePreview({...preview,impact:[]}))
  assert.ok(!api.changePreview({...preview,request:null}))
  assert.ok(api.changeReceipt({change_id:2,status:"CANCELLED"}))
  assert.ok(api.appealReceipt({appeal_id:2,status:"SUPERSEDED"}))
  assert.ok(!api.appealReceipt({appeal_id:2,status:"PASS"}))
})

test("复核进度按版本、批号与已结算尝试核对",()=>{
  const step={node:"check",round:1,batch:1,role:"arch_planner",attempt:1}
  const run={mode:"REAL",model:"deepseek-flash",error_code:null,status:"RUNNING",run_id:2,
    input_revision:2,context_run_id:1,result:{missing_questions:[],answers:[]},
    attempts:[{attempt_no:1,role_code:"arch_planner",reserved:128,state:"SETTLED",input_tokens:11,
      output_tokens:8,node_key:"check/1/1"}]}
  const progress={revision:2,next:"check",round:1,checked:1,batches:2,completed:[step]}
  const valid=patch=>api.requirementRun({...run,progress:{...progress,...patch}})
  assert.ok(valid({}))
  assert.ok(!valid({checked:2}))
  assert.ok(!valid({revision:1}))
  assert.ok(!valid({completed:[step,step]}))
  assert.ok(!valid({completed:[{...step,batch:2}]}))
})

test("成功必须有完整复核，只有确认未发且同节点结算的重试可释放预留",()=>{
  const items=["F1","N1","A1","A2"].map((id,i)=>({id,text:"规则",
    kind:["FUNCTIONAL","CONSTRAINT","ACCEPTANCE","ACCEPTANCE"][i],related_ids:["F1","N1"].slice(0,Math.min(i,2))}))
  const draft={title:"预约",scope:"设备",items,missing_questions:[]}
  const advice={round:1,role:"arch_planner",candidate_version:2,verdict:"AGREE",
    checked_ids:items.map(i=>i.id),summary:"已复核"}
  const gate={gate_id:8,gate_kind:"SRS",run_id:9,status:"PENDING_CONFIRM",draft_version:2,
    feedback:null,draft,review:{author:"req_analyst",mode:"REAL",feedback:null,before:draft,rounds:[advice]}}
  const initial={attempt_no:1,role_code:"arch_planner",reserved:128,node_key:"check/1/1",
    state:"RELEASED",outcome:"NOT_SENT",input_tokens:null,output_tokens:null}
  const final={...initial,attempt_no:2,state:"SETTLED",outcome:"RECEIVED",input_tokens:2,output_tokens:3}
  const progress={revision:2,next:"end",round:1,checked:1,batches:1,
    completed:[{node:"check",round:1,batch:1,role:"arch_planner",attempt:2}]}
  const run={run_id:9,status:"SUCCEEDED",mode:"REAL",input_revision:2,context_run_id:8,
    result:{answers:[],missing_questions:[]},gate,model:"deepseek-flash",error_code:null,attempts:[initial,final],progress}
  assert.ok(api.requirementRun(run))
  for(const patch of [{outcome:"CONNECTION_UNKNOWN"},{state:"UNKNOWN"},{node_key:"check/1/2"}]){
    assert.equal(api.requirementRun({...run,attempts:[{...initial,...patch},final]}),false)
  }
  assert.equal(api.requirementRun({...run,progress:{...progress,batches:2}}),false)
})

test("变更预览允许仅移除任务，拒绝无效排期与缺失基线",()=>{
  const estimate={hours:0,finish:null,late_days:{T2:1},unknown:["T1"]}
  const preview={change_id:3,before:"旧",after:"新",hours:0,impact:["T3"],reuse:["T1"],
    forecast:{as_of:"2027-01-01",before:estimate,after:estimate},
    request:{item_id:"A2",reason:"变更",requirement_version:2,plan_version:3}}
  assert.ok(api.changePreview(preview))
  assert.ok(!api.changePreview({...preview,forecast:{...preview.forecast,after:{...estimate,late_days:{T2:-1}}}}))
  assert.ok(!api.changePreview({...preview,request:{...preview.request,kind:"STRUCTURE"}}))
  assert.ok(!api.changeBase({items:[],plan:{tasks:[]}}))
})

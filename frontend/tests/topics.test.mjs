import { test } from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

const id="a".repeat(32)
const topic={id,version:1,resource_etag:'"topic-1-'+id+'-1"',title:"设备预约",requirements:"分时段",
  deadline:"2099-12-31T00:00:00Z",criteria:[{id:"C1",text:"不能重复预约"}]}

test("命题要求完整快照、连续编号及同版本强标签",()=>{
  assert.ok(api.topics([topic]))
  for(const patch of [{deadline:""}, {version:2}, {criteria:[]}, {requirements:" "},
    {criteria:[{id:"C2",text:"遗漏"}]}, {resource_etag:"W/"+topic.resource_etag}]){
    assert.equal(api.topics([{...topic,...patch}]),false)
  }
})

test("退回须提供意见，通过必须产生项目，待审不得带项目",()=>{
  const proposal={...topic,resource_etag:'"proposal-1-'+id+'-1"',author_id:2,
    status:"RETURNED",feedback:"补充验证方法",project_id:null}
  assert.ok(api.proposals([proposal]))
  assert.ok(!api.proposals([{...proposal,feedback:" "}]))
  assert.ok(!api.proposals([{...proposal,status:"PENDING",project_id:2}]))
  assert.ok(!api.proposals([{...proposal,status:"APPROVED"}]))
  assert.ok(api.topicDecision({status:"CLAIMED",leader_id:3,project_id:1}))
  assert.ok(!api.topicDecision({status:"APPROVED",leader_id:3,project_id:null}))
  assert.ok(!api.topicDecision({status:"RETURNED",leader_id:3,project_id:1}))
})

test("选题草案两轮复核保留课程标准，不允许漏查",()=>{
  const items=["F1","N1","A1","A2","C1","C2"].map((id,i)=>({id,text:"课程标准",
    kind:i===0?"FUNCTIONAL":i===1?"CONSTRAINT":"ACCEPTANCE",related_ids:["F1","N1"].slice(0,i)}))
  const draft={title:"预约",scope:"设备",items,missing_questions:[]}
  const before={...draft,items:items.filter(i=>i.id!=="A2")}
  const rounds=[before,draft].map((d,i)=>({round:i+1,role:"arch_planner",candidate_version:1,
    verdict:i?"AGREE":"REVISE",checked_ids:d.items.map(i=>i.id),summary:"检查"}))
  const gate={gate_id:8,gate_kind:"SRS",run_id:9,status:"PENDING_CONFIRM",draft_version:1,
    feedback:null,draft,review:{author:"req_analyst",mode:"SAMPLE",feedback:null,before,rounds}}
  const run={run_id:9,status:"SUCCEEDED",mode:"SAMPLE",input_revision:3,context_run_id:8,
    result:{answers:[{question:"规则",answer:"先到先得"},{question:"验收",answer:"一人成功"}],
      missing_questions:[]},gate}
  assert.ok(api.requirementRun(run))
  rounds[1].checked_ids.pop()
  assert.equal(api.requirementRun(run),false)
})

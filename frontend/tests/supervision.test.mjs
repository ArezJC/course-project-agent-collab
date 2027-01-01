import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

test("风险解释逐项引用，只有阻塞允许规划咨询",()=>{
  const at="2027-01-01T00:00:00Z"
  const risk={id:1,task_id:"T2",kind:"BLOCKED",opened_at:at,created_at:at,advice:null,
    facts:{version:1,status:"TODO",assignee_id:2,due_at:null,blocked_by:["T1"]}}
  const advice={risk_id:1,advice:"核对前置"}
  const scan={checked_at:at,failed_at:null,risks:[risk],
    supervision:{run_id:6,explanations:[advice],consultations:[advice]}}
  assert.ok(api.scan(scan))
  assert.ok(!api.scan({...scan,risks:[{...risk,kind:"DUE"}]}))
  assert.ok(!api.scan({...scan,supervision:{...scan.supervision,consultations:[advice,advice]}}))
  assert.ok(!api.scan({...scan,supervision:{...scan.supervision,explanations:[{...advice,risk_id:2}]}}))
})

test("教师汇总绑定轮次、任务提交、证据和集成状态",()=>{
  const finding={task_id:"T1",submission_id:4,item_id:"A2",difference:"MISSING",note:"缺失",evidence_ids:["E4"]}
  const row={acceptance_round_id:2,stage_version:6,decision:null,document_id:null,assessment:null,
    requirement_version:1,plan_version:2,dependencies:[],integration:{sha:"a".repeat(40),branch:"main",paths:{T1:"MISSING"}},
    tasks:[{task_id:"T1",task_version:7,submission_id:4,sha256:"0".repeat(64),review_round:1,delivery:"db.sql",evidence_ids:["E4"]}],
    items:[{item_id:"A2",text:"冲突",checks:[{task_id:"T1",check_id:"T1-C2",check_text:"检查",contribution:"约束"}]}],
    coverage:{confirmed:0,total:1,gaps:["A2"]},quality_review:{run_id:9,acceptance_round_id:2,findings:[finding]}}
  assert.ok(api.acceptance(row))
  for(const patch of [{difference:"UNCHANGED"},{evidence_ids:["E3"]},{submission_id:1},{item_id:"A1"}]){
    assert.ok(!api.acceptance({...row,quality_review:{...row.quality_review,findings:[{...finding,...patch}]}}))
  }
  assert.ok(!api.acceptance({...row,quality_review:{...row.quality_review,acceptance_round_id:1}}))
})

test("周报轮询只打开已发布的真实文档",()=>{
  const run={action:"WEEKLY_BRIEF",run_id:7,status:"SUCCEEDED",mode:"REAL",document_id:4,error_code:null}
  assert.ok(api.supervisionRun(run))
  assert.ok(api.brief(run))
  assert.ok(!api.supervisionRun({...run,document_id:null}))
  assert.ok(!api.supervisionRun({...run,mode:"SAMPLE"}))
  assert.ok(!api.supervisionRun({...run,action:"EXPLAIN_RISKS"}))
  assert.ok(api.supervisionRun({...run,status:"FAILED",document_id:null,error_code:"PROVIDER_DENIED"}))
})

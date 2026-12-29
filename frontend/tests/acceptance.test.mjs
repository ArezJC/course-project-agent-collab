import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

test("整改范围包含多层硬依赖，软依赖单独提示",()=>{
  const graph=[
    {predecessor:"T2",task_id:"T3",kind:"HARD"},
    {predecessor:"T1",task_id:"T2",kind:"HARD"},
    {predecessor:"T3",task_id:"T4",kind:"SOFT",contract_ref:"v1"}]
  assert.deepEqual(api.reworkScope(["T1"],graph),{required:["T1","T2","T3"],optional:[graph[2]]})
})
test("轮次拒绝未关联的贡献、错误计数和短 SHA",()=>{
  const row={acceptance_round_id:1,stage_version:4,decision:null,document_id:null,assessment:null,
    requirement_version:1,plan_version:1,dependencies:[],integration:null,
    tasks:[{task_id:"T1",task_version:4,submission_id:3,sha256:"0".repeat(64),review_round:1,delivery:"报告"}],
    items:[{item_id:"A1",text:"核对记录",checks:[{task_id:"T1",check_id:"T1-C1",check_text:"检查",contribution:"报告"}]}],
    coverage:{confirmed:0,total:1,gaps:["A1"]}}
  assert.ok(api.acceptance(row))
  assert.ok(!api.acceptance({...row,integration:{sha:"abc",branch:"main",paths:{}}}))
  assert.ok(!api.acceptance({...row,coverage:{...row.coverage,confirmed:1}}))
  row.items[0].checks[0].task_id="T2"
  assert.ok(!api.acceptance(row))
})
test("集成作业只接受带验收轮次的成功回执",()=>{
  const job={job_id:7,status:"SUCCEEDED"}
  assert.ok(!api.integrationJob({...job,submission_id:1}))
  assert.ok(api.integrationJob({...job,acceptance_round_id:1}))
})

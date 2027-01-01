import {test} from "node:test"
import assert from "node:assert/strict"
import * as api from "../src/api.ts"

test("拒绝截断的远端 SHA 和跨类型取件回执",()=>{
  assert.equal(api.selection({repo_binding_version:1,repository:"sample/course",heads:{main:"f".repeat(40)}}),true)
  assert.equal(api.selection({repo_binding_version:1,repository:"sample/course",heads:{main:"abcdef"}}),false)
  assert.equal(api.submitted({job_id:3}),false)
  assert.equal(api.queued({submission_id:3}),false)
})
test("交付历史必须保留可信的摘要、轮次、差异与定位",()=>{
  const r={submission_id:1,version_no:1,actor_id:1,review_round:1,review_status:"INCONCLUSIVE",reason:"核对",
    format:"zip",sha256:"a".repeat(64),sha:"b".repeat(40),branch:"work",withdrawn:false,
    evidence:[{id:"E1",rule:"材料已定位",checks:[{check_id:"T1-C1",item_id:"A1",check_text:"核对冲突",observation:"UNKNOWN"}],path:"schema.sql",lines:[1,3]}],comparison:{available:false,base_sha:null}}
  const check=(changes)=>api.history({rounds:[{...r,...changes}],job:null})
  assert.equal(check({}),true)
  for(const invalid of [{review_round:0},{sha256:"a"},{comparison:{available:true,base_sha:null}},{evidence:[{}]}]){
    assert.equal(check(invalid),false)
  }
})
test("上传保留浏览器生成的 multipart 边界、请求键和 CSRF",async context=>{
  const body=new FormData()
  body.append("task_version","2")
  body.append("file",new Blob(["test"]),"sample.pdf")
  context.mock.method(globalThis,"fetch",async (_,options)=>{
    assert.equal(options.body,body)
    assert.equal(options.headers.has("Content-Type"),false)
    assert.equal(options.headers.get("Idempotency-Key"),"submit")
    assert.equal(options.headers.get("X-CSRF-Token"),"test")
    return Response.json({submission_id:2},{status:201})
  })
  await api.request("/api/projects/1/tasks/T4/submissions",api.submitted,{body,key:"submit",csrf:"test"})
})
test("报告审查必须逐项对应检查编号和原件位置",()=>{
  const r={submission_id:2,version_no:1,actor_id:2,review_round:1,review_status:"INCONCLUSIVE",
    reason:"待复核",format:"docx",sha256:"a".repeat(64),sha:null,branch:null,withdrawn:false,comparison:null}
  const f={check_id:"T4-C1",section:"数据核验",position:4,observation:"UNKNOWN",reason:"缺编号",suggestion:"回读"}
  const check=findings=>api.history({job:null,rounds:[{...r,evidence:[{id:"E2",rule:"核对",
    checks:[{item_id:"A1",check_id:"T4-C1",check_text:"编号",observation:"UNKNOWN"}],
    unit:"paragraph",locations:{"数据核验":4},advice:{run_id:7,findings}}]}]})
  assert.ok(check([f]))
  for(const bad of [[],[f,f],[{...f,position:3}],[{...f,check_id:"T4-C2"}],[{...f,observation:"PASS"}]]){
    assert.equal(check(bad),false)
  }
})

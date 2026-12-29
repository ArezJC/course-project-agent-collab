import {test} from "node:test"
import assert from "node:assert/strict"
import {effectScope,reactive} from "vue"
import {useAssistance} from "../src/useAssistance.ts"

function setup(ctx){
  const props=reactive({uid:2,csrf:"test",project:{id:1,stage:"DEVELOPMENT",project_role:"MEMBER",
    assistance_policy:"FULL",members:[{id:2,resource_etag:"member-1"}]},
    task:{task_id:"T1",task_version:2,status:"IN_PROGRESS",assignee_id:2}})
  const scope=effectScope()
  ctx.after(()=>scope.stop())
  const view=scope.run(()=>useAssistance(props))
  const started=Promise.withResolvers(),reply=Promise.withResolvers()
  const fetch=ctx.mock.method(globalThis,"fetch",async (_,options)=>{
    if(options.method==="POST") return Response.json({run_id:1,mode:"SAMPLE",status:"SUCCEEDED"})
    started.resolve()
    await reply.promise
    return Response.json({action:"ASSIST",level:"FULL",result:{reference:"示例",explanation:"说明",verification:"核对"}})
  })
  return {view,scope,props,started,reply,fetch}
}
for(const [name,change] of Object.entries({
  关闭辅助:({props})=>{props.project.assistance_policy="OFF"},
  降为脚手架:({props})=>{props.project.assistance_policy="SCAFFOLD_ONLY"},
  转派:({props})=>{props.task.assignee_id=1},
  任务更新:({props})=>{props.task.task_version++},
  切换身份:({props})=>{props.uid=1},
  会话变更:({props})=>{props.csrf="next"},
  离组:({props})=>{props.project.members=[]},
  离开开发阶段:({props})=>{props.project.stage="ARCHIVED"},
  关闭后又恢复:({props})=>{props.project.assistance_policy="OFF";props.project.assistance_policy="FULL"},
  页面卸载:({scope})=>scope.stop()
})){
  test(name+"后不展示迟到的完整参考",async ctx=>{
    const state=setup(ctx)
    const pending=state.view.assist("FULL")
    await state.started.promise
    change(state)
    state.reply.resolve()
    await pending
    assert.equal(state.view.hint.value,undefined)
  })
}
test("受理后授权已变化则不再领取结果",async ctx=>{
  const {props,view,fetch,reply}=setup(ctx)
  const pending=view.assist("FULL")
  props.project.assistance_policy="OFF"
  reply.resolve()
  await pending
  assert.equal(fetch.mock.callCount(),1)
  assert.equal(view.hint.value,undefined)
})
test("有效的完整参考在策略降级时立即隐藏",async ctx=>{
  const {props,view,reply}=setup(ctx)
  reply.resolve()
  await view.assist("FULL")
  assert.equal(view.hint.value.reference,"示例")
  props.project.assistance_policy="SCAFFOLD_ONLY"
  assert.equal(view.hint.value,undefined)
})

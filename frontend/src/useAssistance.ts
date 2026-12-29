import {computed,onScopeDispose,shallowRef,watch} from "vue"
import * as api from "./api.ts"

type Level="FULL"|"SCAFFOLD_ONLY"
type Context={project:api.OverviewData,task:api.Work,uid:number,csrf:string}

// 授权上下文发生过变化，即使之后恢复原值，也不得交付之前发出的请求。
export function useAssistance(props:Context){
  const result=shallowRef<{level:Level,content:api.Reference}>()
  let epoch=0,disposed=false,command=api.formCommand()
  function allowed(level:Level){
    const {project,task,uid}=props
    return !disposed && project.stage==="DEVELOPMENT" &&
      (project.project_role==="MEMBER" || project.project_role==="LEADER") &&
      project.members.some(m=>m.id===uid) && task.assignee_id===uid &&
      ["IN_PROGRESS","REJECTED"].includes(task.status) &&
      (project.assistance_policy==="FULL" ||
        (level==="SCAFFOLD_ONLY" && project.assistance_policy==="SCAFFOLD_ONLY"))
  }
  const hint=computed(()=>result.value && allowed(result.value.level)?result.value.content:undefined)
  function clearHint(){
    epoch++
    result.value=undefined
    command=api.formCommand()
  }
  watch(()=>[props.uid,props.csrf,props.project.id,props.project.stage,props.project.stage_version,
    props.project.project_role,props.project.assistance_policy,
    props.project.members.find(m=>m.id===props.uid)?.resource_etag,
    props.task,props.task.task_id,props.task.task_version,props.task.status,props.task.assignee_id],
  clearHint,{flush:"sync"})
  onScopeDispose(()=>{disposed=true;clearHint()})

  async function assist(level:Level){
    if(!allowed(level)) return
    const stamp=++epoch
    const valid=()=>stamp===epoch && allowed(level)
    result.value=undefined
    const path="/api/projects/"+props.project.id+"/agent-runs"
    const body={action:"ASSIST",task_id:props.task.task_id,task_version:props.task.task_version,level}
    const run=await api.request(path,api.receipt,command(body,props.csrf))
    if(!valid()) return
    const data=await api.request(path+"/"+run.run_id,api.assistance)
    if(!valid() || data.level!==level) return
    result.value={level,content:data.result}
    command=api.formCommand()
  }
  return {hint,assist,clearHint}
}

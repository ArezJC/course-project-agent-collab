<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from "vue"
import {ElButton} from "element-plus"
import {Finished} from "@element-plus/icons-vue"
import * as api from "./api"
import {t} from "./ui"

const props=defineProps<{project:api.Detail,tasks:api.Work[],csrf:string,pendingChange?:boolean}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const project=props.project,base="/api/projects/"+project.id,url=base+"/acceptance-rounds"
const ids=ref<number[]>([]),round=ref<api.Acceptance>(),busy=ref(false),error=ref(""),heads=ref<api.Refs>()
const done=computed(()=>props.tasks.filter(t=>t.status==="DONE").length)
const source=computed(()=>props.tasks.some(t=>t.task_type==="SOURCE"))
const ready=computed(()=>props.tasks.length>0 && done.value===props.tasks.length)
const teacher=computed(()=>project.project_role==="TEACHER" && project.stage==="QA_ACCEPTANCE" &&
  round.value?.stage_version===project.stage_version && !round.value.decision)
const evaluations=ref<api.Evaluation[]>([]),selected=ref<string[]>([]),reason=ref(""),returning=ref(false)
const scope=computed(()=>api.reworkScope(selected.value,round.value?.dependencies??[]))
const missing=(id:string)=>round.value?.integration?.paths[id]==="MISSING"
const pathLabel=(state:string)=>({MISSING:t("缺失，不能归档","Missing · blocked"),
  CHANGED:t("内容变动，核对行为","Changed · verify behavior"),UNCHANGED:t("内容一致","Identical")}[state])
let command=api.formCommand(),disposed=false,timer:number|undefined
async function perform(action:()=>Promise<void>){
  if(busy.value || disposed)return
  busy.value=true
  error.value=""
  try{await action()}catch(e){
    if(e instanceof api.ApiError && e.status===401)emit("expired")
    error.value=e instanceof api.ApiError?e.message+" "+api.requestId(e):t("请求失败","Request failed")
  }finally{busy.value=false}
}
async function show(id:number){
  const r=await api.request(url+"/"+id,api.acceptance)
  if(r.acceptance_round_id!==id)throw new Error()
  round.value=r
  selected.value=[]
  reason.value=""
  returning.value=false
  evaluations.value=r.items.map(i=>({item_id:i.item_id,comment:"",confirmed:false,
    test:r.integration?{version:r.integration.sha,target:"",steps:"",result:""}:null}))
}
onMounted(()=>perform(async()=>{
  ids.value=(await api.request(url,api.rounds)).map(r=>r.acceptance_round_id)
  if(ids.value.length)await show(ids.value[0])
}))
onBeforeUnmount(()=>{disposed=true;clearTimeout(timer)})
async function readHeads(){
  heads.value=undefined
  heads.value=await api.request(base+'/repository/refs',api.refs)
}
async function start(){
  const body={stage_version:project.stage_version}
  if(source.value){
    const h=heads.value
    if(!h)return
    const integration={binding_version:h.version,branch:h.default_branch,sha:h.heads[h.default_branch]}
    const job=await api.request(url,api.queued,command({...body,integration},props.csrf))
    while(!disposed){
      const r=await api.request(base+"/capture-jobs/"+job.job_id,api.integrationJob)
      if(r.status==="SUCCEEDED")break
      if(r.error_code){
        command=api.formCommand()
        heads.value=undefined
        error.value=r.error_code
        return
      }
      await new Promise(resolve=>{timer=window.setTimeout(resolve,1200)})
    }
  }else await api.request(url,api.roundReceipt,command(body,props.csrf))
  if(!disposed)emit("refresh")
}
async function assess(){
  const r=round.value
  if(!r || !teacher.value || !project.supervision_model)return
  const valid=()=>!disposed && round.value===r
  const run=await api.supervise(base,{action:"ASSESS_ACCEPTANCE",model:project.supervision_model,
    stage_version:r.stage_version,acceptance_round_id:r.acceptance_round_id},props.csrf,command,valid)
  if(!run || !valid())return
  const data=await api.request(url+"/"+r.acceptance_round_id,api.acceptance)
  if(!valid())return
  if(data.decision || data.acceptance_round_id!==r.acceptance_round_id || data.quality_review?.run_id!==run.run_id){
    emit("refresh")
    return
  }
  r.quality_review=data.quality_review
}
async function decide(){
  const r=round.value!
  const body={stage_version:r.stage_version,reason:reason.value,decision:returning.value?"RETURN_FOR_REWORK":"ARCHIVE",
    evaluations:evaluations.value.map(e=>({...e,test:e.confirmed?e.test:null})),
    rework:returning.value?scope.value.required:[]}
  await api.request(url+"/"+r.acceptance_round_id+"/decision",api.roundReceipt,command(body,props.csrf))
  emit("refresh")
}
</script>
<template>
  <section class="card acceptance" :aria-busy="busy">
    <h2><Finished/>{{t("项目验收","Project acceptance")}}</h2>
    <p v-if="error" role="alert">{{t("未完成，请核对版本和证据后重试","Check versions and evidence, then retry")}} · {{error}}</p>
    <fieldset :disabled="busy">
      <div v-if="project.stage==='DEVELOPMENT'">
        <p>{{t("任务完成","Tasks done")}} {{done}} / {{tasks.length}} ·
          {{pendingChange?t("需求变更待决，暂缓验收","Resolve the pending change first"):
            ready?t("待组长发起验收","Ready for acceptance"):t("须全部通过审查","All tasks must pass review")}}</p>
        <template v-if="ready && !pendingChange && project.project_role==='LEADER'">
          <button v-if="source" @click="perform(readHeads)">
            {{t("核对默认分支","Check default branch")}}</button>
          <p v-if="source && heads">{{heads.default_branch}} · <code>{{heads.heads[heads.default_branch]}}</code></p>
          <ElButton type="primary" :loading="busy" :disabled="source && !heads" @click="perform(start)">
            {{source?t("保存集成快照并发起验收","Capture and submit"):t("发起报告验收","Submit reports")}}
          </ElButton>
        </template>
      </div>
      <nav v-if="ids.length">
        <button v-for="id in ids" :key="id" :aria-pressed="round?.acceptance_round_id===id"
          :disabled="round?.acceptance_round_id===id" @click="perform(()=>show(id))">{{t("轮次","Round")}} #{{id}}</button>
      </nav>
      <template v-if="round">
        <p>{{t("需求","SRS")}} v{{round.requirement_version}} · {{t("计划","Plan")}} v{{round.plan_version}} ·
          {{t("教师确认","Confirmed")}} {{round.coverage.confirmed}} / {{round.coverage.total}}
          <span v-if="round.coverage.gaps.length"> · {{t("未核实","Pending")}} {{round.coverage.gaps.join(" / ")}}</span></p>
        <p v-if="round.integration"><a :href="url+'/'+round.acceptance_round_id+'/download'" download>
          {{t("集成快照","Integration")}} · {{round.integration.branch}}</a> <code>{{round.integration.sha}}</code></p>
        <button v-if="teacher && project.supervision_model && !round.quality_review" @click="perform(assess)">
          {{t("DeepSeek 汇总本轮验收证据","DeepSeek evidence summary")}}</button>
        <details v-if="round.quality_review" open>
          <summary>{{t("质量审查建议，须教师逐项核验","Quality advice · teacher verification required")}} · #{{round.quality_review.run_id}}</summary>
          <p v-for="f in round.quality_review.findings" :key="f.item_id+'-'+f.task_id">
            <b>{{f.item_id}} · {{f.task_id}} · {{f.difference==='REPORT'?t("报告","Report"):pathLabel(f.difference)}}</b>
            · #{{f.submission_id}} · {{f.evidence_ids.join(", ")}} — {{f.note}}
          </p>
        </details>
        <details v-for="task in round.tasks" :key="task.task_id">
          <summary>{{task.task_id}} v{{task.task_version}} · {{task.delivery}}
            <strong v-if="round.integration?.paths[task.task_id]">{{pathLabel(round.integration.paths[task.task_id])}}</strong></summary>
          <a :href="base+'/artifacts/'+task.submission_id" download>{{t("交付原件","Original")}} #{{task.submission_id}}</a>
          · {{t("审查轮次","Review round")}} {{task.review_round}} · SHA-256 <code>{{task.sha256}}</code>
        </details>
        <form @submit.prevent="perform(decide)">
          <article v-for="(item,i) in round.items" :key="item.item_id">
            <h3>{{item.item_id}} · {{item.text}}</h3>
            <p v-for="check in item.checks" :key="check.check_id">{{check.check_id}} · {{check.contribution}} · {{check.check_text}}</p>
            <template v-if="teacher">
              <label><input type="checkbox" v-model="evaluations[i].confirmed" :disabled="item.checks.some(c=>missing(c.task_id))">
                {{t("已核实全部贡献和交付行为","Verified contributions and behavior")}}</label>
              <label>{{t("逐项评价","Evaluation")}}<input required maxlength="300" v-model.trim="evaluations[i].comment"></label>
              <template v-if="evaluations[i].confirmed && evaluations[i].test">
                <label>{{t("测试对象","Target")}}<input required maxlength="300" v-model.trim="evaluations[i].test!.target"></label>
                <label>{{t("复现步骤","Steps")}}<input required maxlength="300" v-model.trim="evaluations[i].test!.steps"></label>
                <label>{{t("实际结果","Result")}}<input required maxlength="300" v-model.trim="evaluations[i].test!.result"></label>
              </template>
            </template>
            <p v-for="e in round.assessment?.evaluations.filter(e=>e.item_id===item.item_id)" :key="e.item_id">
              {{e.confirmed?t("通过","Passed"):t("未通过","Failed")}} · {{e.comment}}
              <span v-if="e.test">{{e.test.target}} · {{e.test.steps}} · {{e.test.result}}</span></p>
          </article>
          <p v-if="round.assessment">{{round.decision==="ARCHIVE"?t("已归档","Archived"):t("退回整改","Returned")}}
            · {{round.assessment.reason}} · {{round.assessment.rework.join(" / ")}}</p>
          <template v-if="teacher">
            <label>{{t("决定理由","Reason")}}<input v-model.trim="reason" required maxlength="300"></label>
            <label><input v-model="returning" type="checkbox">{{t("退回整改","Return for rework")}}</label>
            <template v-if="returning">
              <label v-for="task in round.tasks" :key="task.task_id">
                <input type="checkbox" :value="task.task_id" v-model="selected">{{task.task_id}} · {{task.delivery}}</label>
              <p>{{t("确认重开范围，含硬依赖下游","Reopen including hard dependencies")}} · {{scope.required.join(" / ")}}</p>
              <p v-for="d in scope.optional" :key="d.predecessor+d.task_id">
                {{d.predecessor}} → {{d.task_id}} · {{d.contract_ref}} · {{t("软依赖，契约或证据失效时勾选","Select if contract or evidence is invalid")}}</p>
            </template>
            <ElButton type="primary" native-type="submit" :loading="busy"
              :disabled="returning?!selected.length:evaluations.some(e=>!e.confirmed)">
              {{returning?t("确认退回","Confirm return"):t("确认归档并发布报告","Archive and publish")}}
            </ElButton>
          </template>
        </form>
      </template>
    </fieldset>
  </section>
</template>
<style scoped>
.acceptance {overflow-wrap:anywhere}
fieldset {border:0;padding:0;margin:0;min-width:0}
nav,form,article {display:flex;gap:12px;flex-wrap:wrap}
form,article {flex-direction:column;align-items:stretch}
nav,article,details {margin-block:14px}
label {display:flex;gap:10px;align-items:center}
input:not([type=checkbox]) {flex:1;min-width:0}
input[type=checkbox] {width:auto}
</style>

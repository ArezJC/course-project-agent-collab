<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from "vue"
import * as api from "./api"
import {t} from "./ui"
import {useAssistance} from "./useAssistance"

const props=defineProps<{project:api.OverviewData,task:api.Work,uid:number,csrf:string}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const base="/api/projects/"+props.project.id
const path=base+"/tasks/"+props.task.task_id
const owner=computed(()=>props.task.assignee_id===props.uid && ["IN_PROGRESS","REJECTED"].includes(props.task.status))
const enabled=computed(()=>props.project.actions.includes("VIEW_DELIVERY"))
const busy=ref(false),error=ref(""),reason=ref(""),branch=ref("")
const file=ref<File>(),history=ref<api.History>()
const {hint,assist,remediate,clearHint}=useAssistance(props)
const heads=ref<Record<string,string>>({}),binding=ref(0),repository=ref("")
const current=computed(()=>history.value?.rounds[0])
const pending=computed(()=>["QUEUED","RUNNING"].includes(history.value?.job?.status??"") ||
  (current.value?.review_status==="QUEUED" && !current.value.withdrawn))
let command=api.formCommand(),timer:number|undefined,revision=0
const appealReason=ref(""),supplement=ref(""),reply=ref("")
async function appeal(row:api.ReviewRound,decision?:"ACCEPT"|"REJECT"){
  const url=path+"/submissions/"+row.submission_id+"/appeals"
  const body=decision?{decision,reason:reply.value}:{task_version:props.task.task_version,
    review_round:row.review_round,reason:appealReason.value,evidence:supplement.value}
  await api.request(url+(decision?"/"+row.appeal!.appeal_id+"/decision":""),api.appealReceipt,command(body,props.csrf))
  appealReason.value=supplement.value=reply.value=""
  await load(true)
}
const modelPending=ref(false)
async function withModel(action:()=>Promise<void>){
  modelPending.value=true
  try{await action()}finally{modelPending.value=false}
}
async function reviewReport(row:api.ReviewRound){
  const stamp=revision
  const path=base+"/agent-runs"
  const body={action:"REVIEW_REPORT",model:props.project.delivery_model,task_id:props.task.task_id,
    task_version:props.task.task_version,submission_id:row.submission_id,review_round:row.review_round}
  const run=await api.request(path,api.receipt,command(body,props.csrf))
  if(await api.awaitDelivery(path,run,"REVIEW_REPORT",()=>stamp===revision))await load()
}
const messages:Record<string,[string,string]>={
  INVALID_REVIEW:["审查引用不完整，请人工核对原件。","Invalid review references. Check the original."],
  REVIEW_CHANGED:["当前轮次已有审查或状态已变，请刷新。","Review changed or already requested. Refresh."],
  PROVIDER_DENIED:["模型服务拒绝了请求，请人工核对。","Provider declined the request."],
  INVALID_REPORT:["请选择有效的 DOCX 或 PDF（最大 10 MiB）。","Choose a valid DOCX or PDF up to 10 MiB."],
  BINDING_CHANGED:["请组长核对仓库绑定。","Check repository binding."],
  HEAD_MOVED:["分支已变化，请重新选版。","Branch moved. Select a revision again."],
  UNSAFE_TREE:["快照包含不支持的文件，请检查交付内容。","Check for unsupported files."],
  ASSIST_DENIED:["策略或责任已变化，请刷新。","Policy or ownership changed. Refresh."],
  EVIDENCE_MISMATCH:["原件无法核验，请联系教师。","Evidence unavailable. Contact your teacher."],
  TASK_BLOCKED:["请先完成所有前置任务。","Complete all dependencies first."]
}
function message(code:string){
  return messages[code]?t(...messages[code]):t("请刷新后重试","Refresh and retry")+" · "+code
}
async function perform(fn:()=>Promise<void>){
  if(busy.value) return
  busy.value=true
  error.value=""
  try{await fn()}
  catch(e){
    if(e instanceof api.ApiError && e.status===401) emit("expired")
    error.value=message(e instanceof api.ApiError?e.message:"ERROR")+" "+api.requestId(e)
    clearHint()
  }finally{busy.value=false}
}
async function load(changed=false){
  clearTimeout(timer)
  const stamp=++revision
  const data=await api.request(path+"/submissions",api.history)
  if(stamp!==revision) return
  history.value=data
  if(pending.value) timer=window.setTimeout(()=>perform(()=>load(true)),1500)
  else if(changed) emit("refresh")
}
watch(()=>props.task,()=>{
  appealReason.value=supplement.value=reply.value=""
  reason.value=branch.value=""
  heads.value={}
  if(enabled.value) perform(()=>load())
},{immediate:true})
onUnmounted(()=>{revision++;clearTimeout(timer)})
async function refs(){
  heads.value={}
  branch.value=""
  const data=await api.request(path+"/refs",api.selection)
  heads.value=data.heads
  binding.value=data.repo_binding_version
  repository.value=data.repository
}
function pick(e:Event){file.value=(e.target as HTMLInputElement).files?.[0]}
async function submit(){
  const task_version=props.task.task_version, csrf=props.csrf
  if(props.task.task_type==="SOURCE"){
    const body={branch:branch.value,repo_binding_version:binding.value,expected_sha:heads.value[branch.value],task_version}
    await api.request(path+"/submissions",api.queued,command(body,csrf))
    heads.value={}
    branch.value=""
  }else{
    const raw=file.value
    if(!raw || !raw.size || raw.size>10485760){error.value=message("INVALID_REPORT");return}
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await raw.arrayBuffer())))
    const form=new FormData()
    form.append("task_version",String(task_version))
    // 部分浏览器没有注册 Office 媒体类型。服务端仍独立校验格式与内容。
    const mime=raw.name.toLowerCase().endsWith(".docx")?
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document":"application/pdf"
    form.append("file",raw.slice(0,raw.size,mime),raw.name)
    await api.request(path+"/submissions",api.submitted,{body:form,key:command({task_version,digest},csrf).key,csrf})
    file.value=undefined
  }
  clearHint()
  command=api.formCommand()
  await load(true)
}
async function decide(decision:string){
  const row=current.value
  if(!row || !reason.value.trim()) return
  const body={decision,reason:reason.value,review_round:row.review_round,evidence_ids:row.evidence.map(e=>e.id)}
  await api.request(path+"/submissions/"+row.submission_id+"/review-decisions",api.submitted,command(body,props.csrf))
  reason.value=""
  command=api.formCommand()
  await load(true)
}
function verdict(row:api.ReviewRound){
  if(row.withdrawn) return t("已撤回","Withdrawn")
  return ({QUEUED:t("检查中","Checking"),INCONCLUSIVE:t("待教师复核","Teacher review"),
    FAIL:t("退回整改","Revision required"),PASS:t("已通过","Approved")} as Record<string,string>)[row.review_status]
}
</script>
<template>
  <fieldset :disabled="busy">
    <div v-if="owner && project.assistance_policy && project.assistance_policy!=='OFF'" class="bar">
      <button @click="perform(()=>assist('SCAFFOLD_ONLY'))">{{t("查看脚手架","Scaffold")}}</button>
      <button v-if="project.assistance_policy==='FULL'" @click="perform(()=>assist('FULL'))">{{t("任务参考","Reference")}}</button>
      <small>{{t("本地样例 · 仅本人可见","Local sample · Private")}}</small>
    </div>
    <p v-if="modelPending" role="status">{{t("正在等待 DeepSeek 返回建议…","Waiting for DeepSeek…")}}</p>
    <aside v-if="hint" role="status">
      <strong>{{hint.check_id?"DeepSeek · "+hint.check_id:t("本地样例","Local sample")}} · {{t("仅本人可见","Private")}}</strong>
      <pre>{{hint.reference}}</pre>
      <p>{{hint.explanation}}</p>
      <p>{{t("复查方法","Verification")}} · {{hint.verification}}</p>
    </aside>
    <template v-if="enabled">
      <form v-if="owner && !task.submit_blocked && !pending" @submit.prevent="perform(submit)">
        <template v-if="task.task_type==='SOURCE'">
          <button type="button" @click="perform(refs)">{{t("读取分支","Load branches")}}</button>
          <span v-if="Object.keys(heads).length">{{repository}} · {{t("绑定版本","Binding")}} {{binding}}</span>
          <select v-if="Object.keys(heads).length" required v-model="branch" :aria-label="t('选择分支','Branch')">
            <option disabled value="">{{t("请选择分支","Select a branch")}}</option>
            <option v-for="(_,name) in heads" :key="name">{{name}}</option>
          </select>
          <code v-if="branch">{{heads[branch]}}</code>
        </template>
        <label v-else>DOCX / PDF · ≤ 10 MiB
          <input type="file" required accept=".docx,.pdf" @change="pick">
          <small v-if="file">{{file.name}} · {{file.size}} B</small>
        </label>
        <button class="primary" :disabled="task.task_type==='SOURCE'?!branch:!file">
          {{task.status==="REJECTED"?t("整改重提","Resubmit"):t("确认送审","Submit for review")}}
        </button>
      </form>
      <p v-if="pending" role="status">{{t("正在固化原件或检查材料…","Saving or checking evidence…")}}</p>
      <p v-else-if="history?.job?.error_code" role="alert">{{message(history.job.error_code)}}</p>
      <details v-for="(row,i) in history?.rounds" :key="row.submission_id+'-'+row.review_round" :open="i===0">
        <summary>v{{row.version_no}} · {{t("第","Round ")}}{{row.review_round}}{{t(" 轮","")}} · {{verdict(row)}}</summary>
        <p v-if="row.review_status!=='INCONCLUSIVE' || !row.evidence.length">{{row.reason}}</p>
        <p v-if="row.sha">{{row.branch}} · <code>{{row.sha}}</code></p>
        <p v-if="row.comparison">{{t("差异基线","Comparison base")}} · {{row.comparison.base_sha || "—"}}
          <template v-if="row.comparison.available">
            <span v-for="name in row.comparison.added" :key="name"> + {{name}}</span>
            <span v-for="name in row.comparison.removed" :key="name"> − {{name}}</span>
            <span v-for="name in row.comparison.modified" :key="name"> △ {{name}}</span>
          </template>
          <strong v-else>{{t("差异不可用","Comparison unavailable")}}</strong>
        </p>
        <div v-for="e in row.evidence" :key="e.id">
          <p>{{t("规则检查","Rule check")}} · {{e.rule}}</p>
          <p v-for="c in e.checks" :key="c.check_id">
            {{c.item_id}} / {{c.check_id}} · {{c.check_text}} · {{t("静态证据无法确认","Not verified by static checks")}}
          </p>
          {{e.id}} · {{e.path}} {{e.lines?.join("–")}}
          <span v-for="(n,k) in e.locations" :key="k">{{k}} · {{e.unit==="page"?t("页","Page"):t("段","Paragraph")}} {{n}}　</span>
        </div>
        <div v-if="i===0 && project.delivery_model && row.actor_id===uid && task.assignee_id===uid &&
          task.task_type==='REPORT' && task.status==='PENDING_REVIEW' && row.review_status==='INCONCLUSIVE' &&
          !row.withdrawn && row.evidence.length===1 && row.evidence[0]?.locations &&
          !row.evidence[0].uncertain && !row.evidence[0].advice">
          <small>{{t("仅限虚构预约报告。发送检查项及约定章节标题行，每行最多 240 字。由教师裁决。",
            "Fictional report only. Sends checks and section heading lines, up to 240 characters each. Teacher decides.")}}</small>
          <button @click="perform(()=>withModel(()=>reviewReport(row)))">{{t("请求 DeepSeek 审查","Request DeepSeek review")}}</button>
        </div>
        <aside v-if="row.evidence[0]?.advice">
          <strong>{{t("质量审查建议","Review advice")}} · DeepSeek #{{row.evidence[0].advice.run_id}}</strong>
          <div v-for="f in row.evidence[0].advice.findings" :key="f.check_id">
            <p>{{f.check_id}} · {{f.observation==="SUPPORT"?t("有支持","Support"):
              f.observation==="CONTRADICT"?t("存在反证","Contradiction"):t("证据不足","Unknown")}}
              · {{f.section}} · {{row.format==="pdf"?t("页","Page"):t("段","Paragraph")}} {{f.position}}</p>
            <p>{{f.reason}}</p><p>{{f.suggestion}}</p>
            <button v-if="i===0 && owner && project.delivery_model && project.assistance_policy==='FULL' &&
              row.actor_id===uid && !row.withdrawn && task.status==='REJECTED' && row.review_status==='FAIL'"
              @click="perform(()=>withModel(()=>remediate(row,f.check_id)))">
              {{t("仅用此项向 DeepSeek 求助","Ask DeepSeek about this check only")}}
            </button>
          </div>
        </aside>
        <p><a :href="base+'/artifacts/'+row.submission_id" download>{{t("下载原件","Download original")}} · {{row.format.toUpperCase()}}</a>
          <small> SHA-256 {{row.sha256}}</small></p>
        <aside v-if="row.appeal">
          <strong>{{t("申诉","Appeal")}} #{{row.appeal.appeal_id}} · {{row.appeal.status}}</strong>
          <p>{{row.appeal.reason}}</p>
          <a :href="path+'/submissions/'+row.submission_id+'/appeals/'+row.appeal.appeal_id+'/evidence'" download>
            {{t("下载补证","Download supplement")}}</a>
          <p v-if="row.appeal.reply">{{t("教师答复","Reply")}} · {{row.appeal.reply}}</p>
          <div v-if="i===0 && row.appeal.status==='PENDING' && project.project_role==='TEACHER'" class="bar">
            <input v-model.trim="reply" maxlength="300" :placeholder="t('受理或拒绝的理由','Decision reason')">
            <button :disabled="!reply" @click="perform(()=>appeal(row,'ACCEPT'))">{{t("受理并重审原件","Reopen review")}}</button>
            <button :disabled="!reply" @click="perform(()=>appeal(row,'REJECT'))">{{t("拒绝受理","Decline")}}</button>
          </div>
        </aside>
        <form v-else-if="i===0 && owner && row.actor_id===uid && row.review_status==='FAIL' && !row.withdrawn"
          @submit.prevent="perform(()=>appeal(row))">
          <input required v-model.trim="appealReason" maxlength="300" :placeholder="t('申诉理由','Appeal reason')">
          <textarea required v-model.trim="supplement" maxlength="8000" :placeholder="t('补证记录与复现步骤','Additional evidence and steps')"/>
          <button>{{t("提交申诉","Appeal")}}</button>
          <small>{{t("重提将使未受理申诉失效。","Resubmitting supersedes pending appeals.")}}</small>
        </form>
        <div class="bar" v-if="i===0 && !row.withdrawn && row.review_status==='INCONCLUSIVE' &&
          project.project_role==='TEACHER' && task.status==='PENDING_REVIEW'">
          <input v-model.trim="reason" :aria-label="t('复核理由','Reason')" required maxlength="500" :placeholder="t('依据上述证据填写复核理由','Decision based on the evidence above')">
          <button v-for="(label,key) in {RETRY:t('原件重试','Retry'),FAIL:t('退回','Reject'),PASS:t('通过','Approve')}"
            :key="key" :disabled="!reason" @click="perform(()=>decide(key))">{{label}}</button>
        </div>
      </details>
    </template>
    <p v-if="error" role="alert">{{error}}</p>
  </fieldset>
</template>
<style scoped>
fieldset{min-width:0;border:0;padding:0;margin:0}
.bar,form{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-block:10px}
aside,details{padding:12px 16px;background:var(--soft);border-radius:10px;margin-top:8px}
summary,a{color:var(--brand);cursor:pointer}
input,select,label{max-width:100%;min-width:0}
input:not([type=file]){flex:1 1 230px}
pre{white-space:pre-wrap}
small{display:block;overflow-wrap:anywhere;margin-top:4px}
code{user-select:all}
</style>

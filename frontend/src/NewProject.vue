<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from "vue"
import { ElButton } from "element-plus"
import * as api from "./api"
import { language, t } from "./ui"

const props=defineProps<{course:api.Course,teacher:boolean,csrf:string}>()
const emit=defineEmits<{created:[pid:number,cid:number],cancel:[],expired:[],denied:[id:string]}>()
const path="/api/courses/"+props.course.id
const topics=ref<api.Topic[]>([]), proposals=ref<api.Proposal[]>([])
const view=ref<"topics"|"proposals"|"form">("topics")
const source=ref<api.Topic>(),title=ref(""),requirements=ref(""),deadline=ref(""),criteria=ref("")
const notes=ref<Record<string,string>>({}),busy=ref(false),error=ref(""),message=ref("")
const pending=computed(()=>proposals.value.filter(p=>p.status==="PENDING"))
const rows=computed(()=>view.value==="topics"?topics.value:
  [...pending.value,...proposals.value.filter(p=>p.status!=="PENDING")])
const canApply=computed(()=>props.course.can_create && !pending.value.length)
const lines=computed(()=>criteria.value.split("\n").map(s=>s.trim()).filter(Boolean))
const dirty=computed(()=>!!(title.value||requirements.value||deadline.value||criteria.value||Object.values(notes.value).some(Boolean)))
let alive=true, command=api.formCommand(), unknown=""
function leave(){
  return !busy.value && (!dirty.value || confirm(t("放弃未保存的内容？","Discard unsaved changes?")))
}
defineExpose({leave})
function warn(e:BeforeUnloadEvent){if(dirty.value)e.preventDefault()}
onMounted(()=>{window.addEventListener("beforeunload",warn);refresh()})
onBeforeUnmount(()=>{alive=false;window.removeEventListener("beforeunload",warn)})
function reset(){
  title.value=requirements.value=deadline.value=criteria.value=""
  source.value=undefined
  notes.value={}
}
function show(next:typeof view.value,row?:api.Topic){
  if(!leave())return
  reset()
  view.value=next
  error.value=message.value=""
  if(row){
    source.value=row
    title.value=row.title
    requirements.value=row.requirements
    criteria.value=row.criteria.map(c=>c.text).join("\n")
    const date=new Date(row.deadline)
    deadline.value=new Date(+date-date.getTimezoneOffset()*60000).toISOString().slice(0,16)
  }
}
function failed(e:unknown){
  if(e instanceof api.ApiError){
    if(e.status===401)return emit("expired")
    if([403,404].includes(e.status))return emit("denied",e.requestId)
  }
  error.value=(e instanceof api.ApiError && e.status<500?
    e.status===422?t("检查题目、标准和截止时间。","Check the topic, criteria and deadline."):
    t("选题已变化，请核对最新版本。","Check the latest version."):
    t("结果未确认，请核对列表。同一内容可安全重试。","Check the list before retrying unchanged."))+" "+api.requestId(e)
}
async function load(){
  const [a,b]=await Promise.all([api.request(path+"/topics",api.topics),api.request(path+"/proposals",api.proposals)])
  if(alive){topics.value=a;proposals.value=b}
}
async function refresh(){
  if(busy.value)return
  busy.value=true
  error.value=""
  try{await load()}catch(e){if(alive)failed(e)}finally{busy.value=false}
}
async function send(url:string,body:object,etag:string,expected?:string){
  if(busy.value)return
  const data={url,body,etag}
  if(unknown && unknown!==JSON.stringify(data) &&
    !confirm(t("上次操作结果未确认，仍提交新的内容？","Previous result unknown. Submit a different request?")))return
  busy.value=true
  message.value=error.value=""
  const write={...command(data,props.csrf),body,etag}
  try{
    if(expected){
      const saved=await api.request(path+url,api.topicDecision,write)
      if(!alive)return
      if(saved.status!==expected)throw Error("INVALID_RESPONSE")
      if(saved.project_id && !props.teacher)return emit("created",saved.project_id,props.course.id)
      message.value=saved.project_id?t("已通过，项目已创建。","Approved and created."):t("已退回。","Returned.")
    }else{
      await api.request(path+url,api.topicRef,write)
      if(!alive)return
      message.value=props.teacher?t("命题已发布。","Topic published."):t("已提交，等待教师审核。","Awaiting review.")
      view.value=props.teacher?"topics":"proposals"
    }
    unknown=""
    command=api.formCommand()
    if(expected && props.teacher){
      const id=url.split("/")[2]
      delete notes.value[id]
    }else reset()
  }catch(e){
    if(!alive)return
    if(!(e instanceof api.ApiError) || e.status>=500)unknown=JSON.stringify(data)
    else if([409,412].includes(e.status))view.value=props.teacher?"topics":"proposals"
    failed(e)
  }finally{
    if(alive)try{await load()}catch(e){if(alive)failed(e)}
    busy.value=false
  }
}
function save(){
  if(!lines.value.length || lines.value.length>32 || lines.value.some(s=>Array.from(s).length>300) ||
    !title.value.trim() || !requirements.value.trim() || !(Date.parse(deadline.value)>Date.now())){
    error.value=t("请填写完整内容、未来时间和 1–32 条标准，每条最多 300 字。","Enter a future deadline and 1–32 criteria of up to 300 characters each.")
    return
  }
  const row=source.value
  send(props.teacher?"/topics":"/proposals",{title:title.value.trim(),requirements:requirements.value.trim(),
    deadline:new Date(deadline.value).toISOString(),criteria:lines.value,...(row?{source_id:row.id}:{})},row?.resource_etag??"*")
}
function decide(row:api.Proposal,approve:boolean){
  if(approve && !confirm(t("确认按此版本立项？","Approve this version and create the project?")))return
  const feedback=notes.value[row.id]?.trim()
  send("/proposals/"+row.id+"/decision",{version:row.version,decision:approve?"APPROVE":"RETURN",
    ...(feedback?{feedback}:{})},row.resource_etag,approve?"APPROVED":"RETURNED")
}
function isProposal(row:api.Topic):row is api.Proposal{return "status" in row}
function latest(row:api.Proposal){return !proposals.value.some(p=>p.id===row.id && p.version>row.version)}
</script>
<template>
  <div class="title">
    <h1 id="title" tabindex="-1">{{teacher?t("发布与审核选题","Manage topics"):t("选题与立项","Course topics")}}</h1>
    <ElButton :disabled="busy" @click="$emit('cancel')">{{t("返回大厅","Back")}}</ElButton>
  </div>
  <section class="card choices">
    <h2>{{course.name}} · {{course.term}}</h2>
    <p>{{teacher?t("发布后可供多组领取。修订只影响后续领取。","Multiple teams may claim a topic. Revisions apply to future claims."):
      !course.can_create?t("目前仅可查看，请向教师申请立项许可。","Ask your instructor for permission to start a project."):
      pending.length?t("选题待审核，暂不能领取或另行提交。","Your proposal is awaiting review."):
      t("领取或审核通过后，你将成为组长，进入需求分析。","Once claimed or approved, you lead the project and start requirements analysis.")}}</p>
    <div class="tools">
      <button :aria-pressed="view==='topics'" @click="show('topics')">{{t("课程命题","Topics")}} · {{topics.length}}</button>
      <button :aria-pressed="view==='proposals'" @click="show('proposals')">{{teacher?t("审核学生选题","Review proposals"):t("我的提案","My proposals")}} · {{pending.length}} {{t("待审","pending")}}</button>
      <button :disabled="busy" @click="refresh">{{t("刷新","Refresh")}}</button>
      <ElButton v-if="view!=='form' && (teacher||canApply)" type="primary" :disabled="busy" @click="show('form')">
        {{teacher?t("发布课程项目","Publish topic"):t("提交自拟选题","Propose a topic")}}</ElButton>
    </div>
    <p role="alert" v-if="error">{{error}}</p><p role="status" v-if="message">{{message}}</p>
  </section>
  <form v-if="view==='form'" class="card" @submit.prevent="save">
    <h2>{{teacher?t("发布课程项目","Publish topic"):t("提交自拟选题","Propose a topic")}} <small v-if="source">v{{source.version+1}}</small></h2>
    <label>{{t("项目题目","Title")}}<input required maxlength="160" v-model="title" :disabled="busy"></label>
    <label>{{t("项目要求","Requirements")}}<textarea rows="4" required maxlength="12000" v-model="requirements" :disabled="busy"/></label>
    <label>{{t("截止时间（本地）","Deadline (local)")}}<input type="datetime-local" required v-model="deadline" :disabled="busy"></label>
    <label>{{t("验收标准（每行一条）","Acceptance criteria (one per line)")}}<textarea rows="4" required v-model="criteria" :disabled="busy"/></label>
    <div class="tools"><small>{{lines.length}} / 32</small>
      <ElButton native-type="submit" type="primary" :loading="busy" :disabled="!teacher&&!canApply">{{teacher?t("确认发布","Publish"):t("提交审核","Submit")}}</ElButton>
    </div>
  </form>
  <section v-else-if="!rows.length" class="card">{{busy?t("加载中…","Loading…"):t("暂无记录","No records yet")}}</section>
  <template v-else>
    <article class="card choices" v-for="row in rows" :key="row.id+row.version">
      <h2>{{row.title}} <span class="tag">v{{row.version}}</span></h2>
      <p v-if="isProposal(row)">{{t("申请人","Applicant")}} #{{row.author_id}} ·
        {{row.status==="APPROVED"?t("已通过","Approved"):row.status==="PENDING"?t("待审核","Pending"):t("已退回","Returned")}}</p>
      <small>{{t("截止","Due")}} {{new Date(row.deadline).toLocaleString(language)}}</small>
      <p class="copy">{{row.requirements}}</p>
      <h3>{{t("验收标准","Acceptance criteria")}}</h3>
      <p v-for="c in row.criteria" :key="c.id"><b>{{c.id}}</b> · {{c.text}}</p>
      <template v-if="isProposal(row)">
        <p v-if="row.feedback">{{t("审核意见","Feedback")}} · {{row.feedback}}</p>
        <ElButton v-if="row.project_id" @click="leave() && $emit('created',row.project_id,course.id)">{{t("查看项目","Open project")}} #{{row.project_id}}</ElButton>
        <template v-if="teacher && row.status==='PENDING'">
          <label>{{t("审核意见（退回必填）","Feedback (required for return)")}}<textarea v-model="notes[row.id]" maxlength="1000" :disabled="busy"/></label>
          <div class="tools">
            <ElButton :disabled="busy||!notes[row.id]?.trim()" @click="decide(row,false)">{{t("退回","Return")}}</ElButton>
            <ElButton type="primary" :disabled="busy||Date.parse(row.deadline)<=Date.now()" @click="decide(row,true)">{{t("通过并立项","Approve and create")}}</ElButton>
          </div>
        </template>
        <ElButton v-if="!teacher && canApply && row.status==='RETURNED' && latest(row)" @click="show('form',row)">{{t("修改重提","Revise and resubmit")}}</ElButton>
      </template>
      <ElButton v-else-if="teacher" @click="show('form',row)">{{t("修订命题","Revise")}}</ElButton>
      <ElButton v-else type="primary" :disabled="busy||!canApply||Date.parse(row.deadline)<=Date.now()"
        @click="send('/topics/'+row.id+'/claim',{version:row.version},row.resource_etag,'CLAIMED')">{{t("确认领取并立项","Claim and create")}}</ElButton>
    </article>
  </template>
</template>
<style scoped>
.choices{display:grid;gap:12px;justify-items:start;grid-template-columns:minmax(0,1fr)}
.choices label,.tools{width:100%}
.tools{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.tools .el-button:last-child{margin-left:auto}
[aria-pressed=true]{background:var(--selected);color:var(--brand);font-weight:600}
.copy{white-space:pre-wrap}
h2{flex-wrap:wrap}
label input,label textarea{margin-top:6px;font-weight:400}
small{color:var(--muted)}
</style>

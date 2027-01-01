<script setup lang="ts">
import { ref,computed,onBeforeUnmount } from "vue"
import { Bell,DataAnalysis,Clock,FolderOpened,Refresh } from "@element-plus/icons-vue"
import * as api from "./api"
import { t,language,statusLabel } from "./ui"
import DocumentCenter from "./DocumentCenter.vue"
import UsagePanel from "./UsagePanel.vue"

const props=defineProps<{project:api.Detail,csrf:string}>()
const emit=defineEmits<{expired:[],refresh:[]}>()
const path="/api/projects/"+props.project.id
const views=computed(()=>[
  {name:t("进度督导","Supervision"),icon:Bell},
  {name:t("贡献统计","Contributions"),icon:DataAnalysis},
  {name:t("时间轴","Timeline"),icon:Clock},
  {name:t("文档中心","Documents"),icon:FolderOpened},
])
const tab=ref(-1),busy=ref(false),failed=ref(false),rid=ref(""),cutoff=ref(""),selected=ref<number>()
const scan=ref<api.Scan>(),stats=ref<api.Stats>(),entries=ref<api.Entry[]>([])
const modelError=ref("")
const next=api.latestOnly()
let command=api.formCommand()
const date=(v:string)=>new Date(v).toLocaleString(language.value)
const person=(id:number|null)=>id?props.project.members.find(m=>m.id===id)?.display_name??"#"+id:t("待分配","Unassigned")
const riskName=(k:api.Risk["kind"])=>({DUE:t("临期","Due soon"),BLOCKED:t("阻塞","Blocked"),OVERDUE:t("逾期","Overdue")})[k]
const titles=computed<Record<string,string>>(()=>({
  APPEALED:t("提交申诉","Appealed"),APPEAL_ACCEPTED:t("受理申诉","Appeal accepted"),
  APPEAL_REJECTED:t("拒绝受理","Appeal declined"),REQUIREMENT_CHANGED:t("需求换版","Requirements updated"),
  START_QA:t("发起验收","Acceptance started"),TASK_REOPENED:t("重开任务","Reopened"),
  RETURN_FOR_REWORK:t("退回整改","Returned"),ARCHIVE:t("归档项目","Archived"),
  TASK_DISPATCHED:t("派发任务","Task dispatched"),TASK_STARTED:t("开始任务","Task started"),
  ASSIGNEE_CHANGED:t("更换负责人","Reassigned"),
  SUBMITTED:t("提交送审","Submitted"),RULE_REVIEW:t("规则审查","Rule review"),
  TEACHER_REVIEW:t("教师复核","Teacher review"),ASSIST_DELIVERED:t("已收到辅助","Assistance delivered"),
  RISK_OPEN:t("发现风险","Risk opened"),RISK_CHANGE:t("风险变化","Risk changed"),RISK_CLOSE:t("解除风险","Risk resolved"),
  EXPLAIN_RISKS:t("解释风险","Risk analysis"),ASSESS_ACCEPTANCE:t("验收证据汇总","Evidence summary"),
  INSPECTED:t("教师巡检","Inspection"),WEEKLY_BRIEF:t("周报运行","Weekly brief"),
  DOCUMENT_PUBLISHED:t("发布文档","Published"),SRS_ACCEPTED:t("确认需求","Requirements confirmed"),
  PLAN_ACCEPTED:t("确认规划","Plan confirmed"),PROJECT_CREATED:t("立项","Project created"),
  REQUIREMENT_RETRIED:t("需求重试","Requirements retry"),
  REQUIREMENT_ANSWERED:t("需求补答","Requirements answer"),REQUIREMENT_STARTED:t("需求追问","Questions"),
  GENERATE_SRS:t("需求分析","Requirements analysis"),GENERATE_PLAN:t("规划运行","Planning run"),
  PLAN_REVISED:t("调整规划","Plan revised"),PLAN_REJECTED:t("驳回规划","Plan rejected"),
  SRS_REVISED:t("修订需求","Requirements revised"),SRS_REJECTED:t("驳回需求","Requirements rejected"),
  REVISE_SRS:t("复核需求","Requirements review"),REVIEW_RETRY:t("重新审查","Review requested"),
  SUBMISSION_WITHDRAWN:t("撤回送审","Submission withdrawn"),TRANSFER_REQUESTED:t("发起交接","Transfer requested"),
  TRANSFER_CANCELLED:t("取消交接","Transfer cancelled"),EMERGENCY_TRANSFER:t("应急交接","Emergency transfer"),
  REPOSITORY_BOUND:t("绑定仓库","Repository linked"),REPOSITORY_REVOKED:t("解除绑定","Repository unlinked"),
  BINDING_REVOKED:t("仓库授权失效","Repository access revoked"),SNAPSHOT_VERIFIED:t("快照已验证","Snapshot verified"),
  RUN_CANCELLED:t("取消运行","Run cancelled"),
  PLAN_CREATED:t("生成规划","Plan created"),LEADER_CHANGED:t("组长移交","Leadership changed"),
  MEMBER_ADDED:t("加入成员","Member added"),MEMBER_REMOVED:t("移除成员","Member removed"),
}))
function details(entry:api.Entry){
  const names:Record<string,string>={
    task_id:t("任务","Task"),version:t("版本","Version"),source_ref:t("来源","Source"),
    kind:t("类型","Type"),status:t("状态","Status"),role:t("角色","Role"),
    assignee_id:t("负责人","Owner"),previous_id:t("前任","Previous"),target_id:t("接任人","Successor"),
    user_id:t("成员","Member"),reason:t("理由","Reason"),hours:t("估时","Hours"),
    submission_id:t("提交编号","Submission"),version_no:t("提交版本","Submission version"),
    review_round:t("审查轮次","Review round"),verdict:t("结论","Verdict"),risk_id:t("风险编号","Risk"),
    due_at:t("截止","Due"),advice:t("建议","Advice"),changes:t("风险变化数","Changes"),
    run_id:t("运行编号","Run"),evidence_ids:t("证据","Evidence"),rule_version:t("规则版本","Rule version"),
    blocked_by:t("阻塞前置","Blocked by"),binding_version:t("绑定版本","Binding version"),
    branch:t("分支","Branch"),start_sha:t("起始提交","Base SHA"),checked_at:t("检查时间","Checked"),
    decided_at:t("决定时间","Decided at"),document_id:t("文档编号","Document"),
  }
  const fields={...entry.detail,...(entry.detail.facts??{})}
  const lines=[]
  for(const [key,value] of Object.entries(fields)){
    if(!names[key] || value===undefined || value===null || (Array.isArray(value) && !value.length)) continue
    let text=Array.isArray(value)?value.join(", "):String(value)
    if(key.endsWith("_at")) text=date(text)
    if(key==="status") text=statusLabel(text)
    if(["assignee_id","previous_id","target_id","user_id"].includes(key)) text=person(Number(value))
    lines.push({key,label:names[key],text})
  }
  return lines
}
async function open(index:number,id?:number,action?:"inspect"|"brief"|"explain"){
  const fresh=next()
  tab.value=index
  selected.value=id
  failed.value=false
  modelError.value=""
  scan.value=stats.value=undefined
  entries.value=[]
  busy.value=index>=0 && index<3
  try{
    if((action==="explain" || action==="brief") && props.project.supervision_model){
      try{
        const response=await api.supervise(path,{action:action==="brief"?"WEEKLY_BRIEF":"EXPLAIN_RISKS",
          stage_version:props.project.stage_version,model:props.project.supervision_model},props.csrf,command,fresh)
        if(!fresh() || !response)return
        command=api.formCommand()
        if(response.document_id){await open(3,response.document_id);return}
      }catch(e){
        if(!fresh())return
        if(e instanceof api.ApiError && [401,403,404].includes(e.status))throw e
        command=api.formCommand()
        if(!(e instanceof api.ApiError && e.message==="NO_RISKS")){
          modelError.value=e instanceof api.ApiError?e.message:"REQUEST_FAILED"
        }
      }
    }else if(action==="brief"){
      const result=await api.request(path+"/agent-runs",api.brief,command({action:"WEEKLY_BRIEF"},props.csrf))
      if(fresh()){ command=api.formCommand(); await open(3,result.document_id) }
      return
    }
    if(action==="inspect"){
      await api.request(path+"/inspections",api.inspected,command({},props.csrf))
      if(!fresh()) return
      command=api.formCommand()
    }
    if(index===0){
      const data=await api.request(path+"/risks",api.scan)
      if(fresh()) scan.value=data
    }
    if(index===1 || index===2){
      const query=cutoff.value?"?at="+new Date(cutoff.value).toISOString():""
      if(index===1){
        const data=await api.request(path+"/statistics"+query,api.stats)
        if(fresh()) stats.value=data
      }else{
        const data=await api.request(path+"/timeline"+query,api.timeline)
        if(fresh()) entries.value=data
      }
    }
  }catch(e){
    if(!fresh()) return
    if(e instanceof api.ApiError){
      if(e.status===401) emit("expired")
      if([403,404].includes(e.status)) emit("refresh")
    }
    failed.value=true
    rid.value=api.requestId(e)
  }finally{if(fresh()) busy.value=false}
}
function show(index:number){
  open(index)
  document.getElementById("progress")?.scrollIntoView({block:"start"})
}
defineExpose({show})
onBeforeUnmount(()=>next())
</script>
<template>
  <section class="card progress" id="progress">
    <div class="toolbar">
      <button v-for="(v,i) in views" :key="i" :aria-pressed="tab===i" :class="{active:tab===i}"
        @click="open(tab===i?-1:i)"><component :is="v.icon"/>{{v.name}}</button>
      <button v-if="tab>=0 && tab<3" :disabled="busy" @click="open(tab)"><Refresh/>{{t("刷新","Refresh")}}</button>
    </div>
    <div v-if="tab===0 && project.stage==='DEVELOPMENT'" class="toolbar">
      <button v-if="project.project_role==='TEACHER'" class="active" :disabled="busy" @click="open(0,undefined,'inspect')">
        {{t("立即巡检","Inspect now")}}</button>
      <button v-if="project.supervision_model" :disabled="busy" @click="open(0,undefined,'explain')">
        {{t("DeepSeek 解释风险并按需咨询规划","DeepSeek risk review and planning advice")}}</button>
      <button v-if="project.project_role!=='MEMBER'" :disabled="busy" @click="open(0,undefined,'brief')">
        {{project.supervision_model?'DeepSeek · ':''}}{{t("生成或查看本周周报","Create or open this week’s brief")}}</button>
    </div>
    <form v-if="tab===1 || tab===2" class="toolbar" @submit.prevent="open(tab)">
      <label>{{t("截止时点（本地时间）","As of (local time)")}}
        <input type="datetime-local" step="1" v-model="cutoff"/>
      </label>
      <button :disabled="busy">{{t("回放","Replay")}}</button>
      <button type="button" :disabled="busy" @click="cutoff='';open(tab)">{{t("回到现在","Now")}}</button>
    </form>
    <p v-if="failed" role="alert">{{t("操作失败，请核对时间和访问权限后重试。","Check time and access, then retry.")}} <small>{{rid}}</small></p>
    <p v-else-if="busy" role="status">{{t("正在读取…","Loading…")}}</p>
    <template v-else-if="tab===0 && scan">
      <p v-if="modelError" role="alert">{{t("模型操作未完成，仍可查看规则结果","Model unavailable. Rule results remain visible.")}} · {{modelError}}</p>
      <p v-if="scan.supervision">{{t("模型建议仅供参考，改派由组长确认","Advice only. The leader decides reassignments.")}} · #{{scan.supervision.run_id}}</p>
      <p v-if="scan.failed_at" role="alert">{{t("上次巡检失败，以下为旧结果","Last scan failed. Previous results shown.")}} · {{date(scan.failed_at)}}</p>
      <p v-if="scan.checked_at">{{t("最近巡检","Last checked")}} {{date(scan.checked_at)}} · {{t("本地规则样例，每 30 分钟巡检","Local rules, every 30 minutes")}}</p>
      <p v-else-if="!scan.failed_at">{{t("尚未巡检，进入开发阶段后开始检查。","Not inspected yet. Scans start in development.")}}</p>
      <p v-if="scan.checked_at && !scan.failed_at && !scan.risks.length">{{t("本次未发现风险","No risks detected")}}</p>
      <article v-for="r in scan.risks" :key="r.id" class="sub">
        <h3><b class="tag">{{riskName(r.kind)}}</b>{{r.task_id}} · {{person(r.facts.assignee_id)}}</h3>
        <small>R{{r.id}} · v{{r.facts.version}} · {{statusLabel(r.facts.status)}} · {{t("发现于","Opened")}} {{date(r.opened_at)}}
          <template v-if="r.facts.due_at"> · {{t("截止","Due")}} {{date(r.facts.due_at)}}</template>
          <template v-if="r.facts.blocked_by.length"> · {{t("前置","Blocked by")}} {{r.facts.blocked_by.join(", ")}}</template>
        </small>
        <p>{{r.advice??t("解释不可用，请核对任务事实。","Explanation unavailable. Check the task.")}}</p>
        <template v-if="scan.supervision">
          <p><b>{{t("督导意见","Supervisor")}}</b> · {{scan.supervision.explanations.find(e=>e.risk_id===r.id)?.advice}}</p>
          <p v-if="r.kind==='BLOCKED'"><b>{{t("规划咨询","Planner")}}</b> · {{scan.supervision.consultations?.find(e=>e.risk_id===r.id)?.advice}}</p>
        </template>
      </article>
    </template>
    <template v-else-if="tab===1 && stats">
      <h3>{{t("团队合计","Team total")}} · {{stats.task_count}} {{t("项任务","tasks")}} · {{stats.hours}} h ·
        {{t("按时通过","On time")}} {{stats.on_time}}</h3>
      <small>{{date(stats.at)}} · {{t("团队按任务去重，个人按承接任务去重。辅助占比为收到辅助的任务数除以承接数。",
        "Distinct tasks per team and per member. Assistance share uses accepted tasks as the denominator.")}}</small>
      <div class="scroll">
        <table>
          <thead><tr><th>{{t("成员","Member")}}</th><th>{{t("承接","Accepted")}}</th><th>{{t("按时通过","On time")}}</th>
            <th>{{t("估时","Estimate")}}</th><th>{{t("站内辅助","Assisted")}}</th><th>{{t("主动协作","Actions")}}</th></tr></thead>
          <tbody><tr v-for="m in stats.members" :key="m.id">
            <td><details v-if="m.tasks.length"><summary>{{m.display_name}}</summary>
              <p v-for="a in m.tasks" :key="a.task_id">{{a.task_id}} · {{a.hours}} h
                {{a.assisted?t("辅助","Assisted"):""}} {{a.on_time?t("按时","On time"):""}}</p>
            </details><template v-else>{{m.display_name}}</template></td>
            <td>{{m.accepted}}</td><td>{{m.on_time}}</td><td>{{m.hours}} h</td>
            <td>{{m.assist_rate===null?t("不适用","N/A"):m.assisted+"/"+m.accepted+" · "+(m.assist_rate*100).toFixed(1)+"%"}}</td>
            <td>{{m.active_events}}</td>
          </tr></tbody>
        </table>
      </div>
      <UsagePanel v-if="!cutoff" :pid="project.id" @expired="emit('expired')"/>
    </template>
    <template v-else-if="tab===2">
      <small>{{t("按时间倒序，最近 100 条","Most recent 100 events, newest first")}}</small>
      <p v-if="!entries.length">{{t("截至所选时间暂无事件","No events as of this time")}}</p>
      <div v-else class="tracks">
        <section v-for="track in ['USER','SYSTEM']" :key="track">
          <h3>{{track==="USER"?t("成员与教师","People"):t("规则与智能体","Rules and agents")}}</h3>
          <div class="event" v-for="e in entries.filter(e=>e.track===track)" :key="e.id">
            <b>{{titles[e.action]??e.action}}</b> {{e.actor_id?person(e.actor_id):""}} {{e.detail.task_id}}
            <small>{{date(e.created_at)}}</small>
            <button v-if="e.detail.document_id" @click="open(3,e.detail.document_id)">{{t("打开文档","Read document")}} #{{e.detail.document_id}}</button>
            <details><summary>{{t("事件明细","Details")}}</summary>
              <p v-for="line in details(e)" :key="line.key">{{line.label}} · {{line.text}}</p>
            </details>
          </div>
        </section>
      </div>
    </template>
    <DocumentCenter v-else-if="tab===3" :pid="project.id" :key="selected" :initial="selected"
      @expired="emit('expired')" @denied="emit('refresh')"/>
  </section>
</template>
<style scoped>
.progress{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;scroll-margin-top:84px}
.toolbar,.toolbar label{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.toolbar button{padding:8px 12px}
input{width:auto;max-width:100%}
small{display:block;color:var(--muted);margin:4px 0}
.scroll{overflow:auto}
table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:left;font-variant-numeric:tabular-nums}
th,td{padding:12px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--soft)}
summary{cursor:pointer;color:var(--brand)}
.tracks{display:grid;grid-template-columns:1fr 1fr;gap:24px;max-height:34rem;overflow:auto}
.tracks section{min-width:0}
details p{font-size:14px;padding:3px 0}
@media(max-width:760px){.tracks{grid-template-columns:minmax(0,1fr)}}
</style>

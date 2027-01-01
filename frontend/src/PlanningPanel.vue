<script setup lang="ts">
import { computed, ref, onBeforeUnmount } from "vue"
import { ElButton } from "element-plus"
import { List, ArrowRight } from "@element-plus/icons-vue"
import * as api from "./api"
import { t } from "./ui"

const props=defineProps<{project:api.OverviewData,data:api.Planning,csrf:string}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const current=props.data.run
const run=current?.status==="SUCCEEDED" || current?.status==="NEEDS_HUMAN"?current:null
const real=current?current.mode==="REAL":!!props.data.model
const running=current?.status==="QUEUED" || current?.status==="RUNNING"
if(running){
  const timer=setInterval(()=>emit("refresh"),3000)
  onBeforeUnmount(()=>clearInterval(timer))
}
const plan=ref<api.Plan|undefined>(run?.result.draft?JSON.parse(JSON.stringify(run.result.draft)):props.data.published)
const mode=ref<"view"|"edit"|"accept"|"reject">("view")
const editing=computed(()=>mode.value==="edit")
const selected=ref(0), busy=ref(false), feedback=ref(""),error=ref("")
const tasks=computed(()=>plan.value?.tasks??[])
const task=computed(()=>tasks.value[selected.value])
const total=computed(()=>tasks.value.reduce((n,a)=>n+Number(a.hours),0))
const vacancies=computed(()=>tasks.value.filter(a=>a.assignee_id===null).length)
const criteria=computed(()=>props.data.criteria??{})
const name=(id:number|null)=>id===null?t("待分配","Unassigned"):
  props.project.members.find(m=>m.id===id)?.display_name??t("成员已失效","Inactive member")
const reasons:Record<string,[string,string]>={
  CAPACITY:["超出周容量","Over weekly capacity"],MEMBER:["成员已失效","Inactive member"],
  DEADLINE:["截止日期无效","Invalid deadline"],CYCLE:["依赖存在环","Dependency cycle"],
  DEPENDENCY:["依赖无效或重复","Invalid or duplicate dependency"],CONTRACT:["契约版本不符","Contract mismatch"],
  MISSING:["缺少验收贡献","Missing coverage"],PATH:["交付路径无效","Invalid delivery path"],
  CHECK:["检查编号或映射无效","Invalid check or reference"],DUPLICATE_TASK:["任务号重复","Duplicate task"]
}
function explain(raw:string){
  return raw.split(" ").map(k=>reasons[k]?t(...reasons[k]):k).join(" · ")
}
function links(id:string){
  return tasks.value.flatMap(a=>a.checks.filter(c=>c.item_id===id).map(c=>({task:a.id,check:c})))
}
function week(iso:string){
  const d=new Date(iso+"T00:00:00Z")
  if(!Number.isFinite(+d))return ""
  d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7)
  return d.toISOString().slice(0,10)
}
const loads=computed(()=>[...new Set(tasks.value.map(a=>week(a.due_at)))].sort().flatMap(start=>
  (props.data.team??[]).map(m=>({...m,start,used:tasks.value.filter(a=>a.assignee_id===m.id &&
    week(a.due_at)===start).reduce((n,a)=>n+Number(a.hours),0)}))))
function cancel(){
  if(run)plan.value=JSON.parse(JSON.stringify(run.result.draft))
  mode.value="view"
  error.value=""
}
const command=api.formCommand(),next=api.latestOnly()
onBeforeUnmount(()=>next())
async function submit(){
  if(busy.value)return
  const active=next()
  busy.value=true
  error.value=""
  const path="/api/projects/"+props.project.id
  try{
    if(mode.value==="accept" || mode.value==="reject"){
      if(!run?.gate_id || run.gate_status!=="PENDING_CONFIRM")return
      const decision=mode.value==="accept"?"ACCEPT":"REJECT"
      const body={draft_version:run.input_revision,decision,...(decision==="REJECT"?{feedback:feedback.value.trim()}:{})}
      const receipt=await api.request(path+"/gates/"+run.gate_id+"/decision",api.planDecision,command(body,props.csrf))
      if(receipt.gate_id!==run.gate_id || receipt.draft_version!==run.input_revision || receipt.decision!==decision)
        throw Error("INVALID_RESPONSE")
    }else{
      const body={action:"GENERATE_PLAN",...(real?{model:props.data.model}:{}),...(current?{context_run_id:current.run_id,draft:plan.value}:{})}
      if(real && !props.data.model){
        error.value=t("规划模型授权已失效。","Model authorization expired.")
        return
      }
      if(real && !confirm(t("将向 DeepSeek 发送虚构项目的正式需求、成员编号、技能和工时、规划及反馈，可能产生费用。确认继续？",
        "Send the fictional specification, member IDs, skills, capacity, plan and feedback to DeepSeek? Charges may apply.")))return
      await api.request(path+"/agent-runs",api.receipt,command(body,props.csrf))
    }
    if(active())emit("refresh")
  }catch(e){
    if(!active())return
    if(e instanceof api.ApiError){
      if(e.status===401)return emit("expired")
      if(e.status===403 || e.status===404)return emit("refresh")
      if(e.status===409){error.value=t("版本、权限或容量已变化，请刷新后重审。","Refresh and review the latest plan.");return}
      if(e.status===422){error.value=t("请检查必填项和工时范围。","Check required fields and hours.");return}
    }
    error.value=t("未能确认操作结果，请刷新核对。","Result unknown. Refresh to verify.")
  }finally{if(active())busy.value=false}
}
</script>

<template>
  <section class="card planning">
    <div class="row">
      <h2><List/>{{data.published?t("已派发任务","Dispatched tasks"):t("架构与任务规划","Architecture and tasks")}}</h2>
      <span class="tag">{{real?"DeepSeek":t("本地规则","Local rules")}} · SRS v{{project.requirement_version}}</span>
      <b v-if="data.pending_version">{{t("待组长确认","Awaiting approval")}} · v{{data.pending_version}}</b>
      <b v-if="plan">WBS v{{run?.input_revision??data.version}}</b>
    </div>
    <p v-if="running" role="status">{{t("规划与反查进行中，结果将自动更新。","Planning and review in progress.")}}</p>
    <p v-if="current?.status==='FAILED'" role="alert">{{t("规划未完成。请核对用量后决定是否重新调用。","Planning failed. Check usage before retrying.")}}</p>
    <div v-if="!running && !plan && !data.pending_version" class="row">
      <p>{{t("依据已锁定的需求生成接口、工作分解和验收映射。确认前不会派发。","Draft interfaces and tasks from the locked specification. Dispatch requires approval.")}}</p>
      <ElButton type="primary" :loading="busy" @click="submit">{{t("生成规划","Generate plan")}}<ArrowRight/></ElButton>
    </div>
    <form v-if="plan" @submit.prevent="submit">
      <div class="row metrics">
        <b>{{tasks.length}} {{t("项任务","tasks")}}</b><span>{{total}} h</span>
        <span>{{vacancies}} {{t("项待分配","unassigned")}}</span><span>{{plan.contract_ref}}</span>
        <a v-for="d in data.documents" :key="d.id" :href="'/api/projects/'+project.id+'/documents/'+d.id+'/download?format=md'" download>
          {{d.kind==="WBS"?"WBS":t("架构","Architecture")}} ↓ Markdown
        </a>
      </div>
      <div v-if="editing" class="pair">
        <label>{{t("架构","Architecture")}}<textarea v-model="plan.architecture" maxlength="500" required/></label>
        <label>{{t("接口","Interface")}}<textarea v-model="plan.interface" maxlength="500" required/></label>
      </div>
      <template v-else><p>{{plan.architecture}}</p><p>{{plan.interface}}</p></template>
      <div v-if="run" class="trace">
        <strong>{{t("需求反查","Coverage review")}}</strong>
        <div v-for="r in run.result.review.rounds" :key="r.round">
          {{t("映射检查 · 第","Coverage · Round ")}}{{r.round}}{{t(" 轮","")}} · {{r.verdict}} ·
          <span v-for="b in r.batches" :key="b.batch">
            {{t("批次","Batch")}} {{b.batch}} ({{b.checked_ids.length-b.missing.length}}/{{b.checked_ids.length}})
            <b v-if="b.missing.length" class="warn">{{t("遗漏","Missing")}} {{b.missing.join(", ")}}</b>
          </span>
        </div>
        <div v-for="(opinions,i) in run.result.review.opinions" :key="'review'+i">
          <p v-for="(op,j) in opinions" :key="j">{{t("需求复核","Analyst review")}} {{i+1}} · {{op.checked_ids.join(", ")}} · {{op.verdict}} · {{op.summary}}</p>
        </div>
        <div v-if="run.feedback" class="warn">{{t("驳回理由","Rejected")}} · {{run.feedback}}</div>
        <div v-for="(issue,i) in run.result.errors" :key="i" class="warn">{{explain(issue)}}</div>
      </div>
      <div class="workspace">
        <div class="tree">
          <button type="button" v-for="(a,i) in tasks" :key="a.id" :aria-pressed="i===selected" @click="selected=i">
            <b>{{a.id}} · {{a.title}}</b><small>{{name(a.assignee_id)}} · {{a.hours}} h</small>
          </button>
        </div>
        <div class="body" v-if="task" :key="task.id">
          <h3>{{task.id}} · {{task.type}}</h3>
          <template v-if="editing">
            <label>{{t("任务名称","Task title")}}<input v-model="task.title" maxlength="500" required/></label>
            <div class="pair">
              <label>{{t("负责人","Assignee")}}
                <select v-model="task.assignee_id">
                  <option :value="null">{{name(null)}}</option>
                  <option v-for="m in data.team" :key="m.id" :value="m.id">{{name(m.id)}}</option>
                </select>
              </label>
              <label>{{t("估时","Hours")}}<input type="number" required min="2" max="8" v-model.number="task.hours"/></label>
            </div>
            <label>{{t("截止日期","Due date")}} UTC<input type="date" v-model="task.due_at" required/></label>
            <label>{{t("文件或章节","Path or sections")}}<input v-model="task.delivery" maxlength="500" required/></label>
          </template>
          <p v-else>{{task.title}} · {{task.due_at}} UTC<br>{{task.delivery}}</p>
          <h4>{{t("前置任务","Dependencies")}}</h4>
          <p v-if="!task.dependencies.length">{{t("无前置任务","None")}}</p>
          <div v-for="(d,i) in task.dependencies" :key="i" class="row">
            <template v-if="editing">
              <select :aria-label="t('前置任务','Predecessor')" v-model="d.task_id">
                <option v-for="a in tasks.filter(a=>a.id!==task.id)" :key="a.id">{{a.id}}</option>
              </select>
              <select :aria-label="t('依赖类型','Dependency type')" v-model="d.kind"
                @change="d.contract_ref=d.kind==='SOFT'?plan.contract_ref:null">
                <option>HARD</option><option>SOFT</option>
              </select>
              <button type="button" @click="task.dependencies.splice(i,1)">{{t("移除","Remove")}}</button>
            </template>
            <span v-else>{{d.task_id}} · {{d.kind==="HARD"?t("硬依赖","Hard"):t("软依赖","Soft")}} {{d.contract_ref}}</span>
          </div>
          <button v-if="editing && tasks.length>1" type="button"
            @click="task.dependencies.push({task_id:tasks.find(a=>a.id!==task.id)!.id,kind:'HARD',contract_ref:null})">
            ＋ {{t("前置任务","Dependency")}}
          </button>
          <h4>{{t("局部检查与贡献","Local checks and contributions")}}</h4>
          <div v-for="c in task.checks" :key="c.id" class="check">
            <b>{{c.id}} · {{c.item_id}}</b>
            <template v-if="editing">
              <select v-model="c.item_id" :aria-label="t('验收项','Criterion')">
                <option v-for="(_,k) in criteria" :key="k">{{k}}</option>
              </select>
              <label>{{t("检查内容","Check")}}<textarea required v-model="c.text" maxlength="500"/></label>
              <label>{{t("贡献说明","Contribution")}}<textarea required v-model="c.contribution" maxlength="500"/></label>
            </template>
            <template v-else><p>{{c.text}}</p><small>{{c.contribution}}</small></template>
          </div>
        </div>
        <aside v-if="run" class="coverage">
          <h3>{{t("验收映射","Coverage")}}</h3>
          <div v-for="(body,k) in criteria" :key="k">
            <b>{{k}}</b> {{body}}
            <div class="refs">
              <button type="button" v-for="x in links(k)" :key="x.check.id" :title="x.check.contribution"
                @click="selected=tasks.findIndex(a=>a.id===x.task)">{{x.check.id}}</button>
              <b v-if="!links(k).length" class="warn">{{t("未覆盖","Uncovered")}}</b>
            </div>
          </div>
          <h3>{{t("周容量","Weekly capacity")}}</h3>
          <p v-for="m in loads" :key="m.start+'-'+m.id" :class="{warn:m.used>m.capacity}">
            <small>{{m.start}} · {{m.skills.join(" / ")}}</small><br>{{name(m.id)}} · {{m.used}} / {{m.capacity}} h
          </p>
        </aside>
      </div>
      <div v-if="run && mode==='view'" class="row footer">
        <ElButton :disabled="busy" @click="mode='edit'">{{t("编辑并重审","Edit and review")}}</ElButton>
        <template v-if="run.gate_status==='PENDING_CONFIRM'">
          <ElButton :disabled="busy" @click="mode='reject'">{{t("驳回","Reject")}}</ElButton>
          <ElButton type="primary" :disabled="busy" @click="mode='accept'">{{t("派发任务","Dispatch")}}</ElButton>
        </template>
      </div>
      <div v-else-if="run" class="footer">
        <p v-if="mode==='accept'">{{t("确认后进入开发阶段，一次创建以下数量的任务","Start development and create all tasks")}} · {{tasks.length}}（{{vacancies}} {{t("待分配","unassigned")}}）</p>
        <label v-if="mode==='reject'">{{t("驳回理由","Reason")}}<textarea required maxlength="4000" v-model="feedback"/></label>
        <p v-if="editing">{{t("提交后旧版失效，全部验收条目将重新复核。","Submitting replaces the old plan and reviews all criteria.")}}</p>
        <ElButton :disabled="busy" @click="cancel">{{t("取消","Cancel")}}</ElButton>
        <ElButton type="primary" native-type="submit" :loading="busy" :disabled="mode==='reject'&&!feedback.trim()">
          {{editing?t("提交重审","Review revision"):mode==="accept"?t("确认派发","Confirm dispatch"):t("确认驳回","Confirm rejection")}}
        </ElButton>
      </div>
    </form>
    <div role="alert" v-if="error">{{error}} <button @click="emit('refresh')">{{t("刷新","Refresh")}}</button></div>
  </section>
</template>

<style scoped>
.planning{margin-bottom:22px;overflow-wrap:anywhere}
.row,.refs{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.row h2{margin:0 auto 0 0}
.metrics,.trace,.coverage{background:var(--soft);padding:14px;border-radius:12px;margin:15px 0}
.metrics a,.trace strong,.refs button{color:var(--brand)}
.metrics a:first-of-type{margin-left:auto}
.workspace{display:grid;grid-template-columns: minmax(165px,1fr) minmax(0,2fr) minmax(205px,1.25fr);gap:20px;margin-top:18px}
.workspace:not(:has(aside)){grid-template-columns:minmax(160px,1fr) minmax(0,3fr)}
.tree button{display:grid;text-align:left;justify-content:start;gap:4px;width:100%;margin-bottom:6px;padding:12px}
.tree button[aria-pressed=true],.refs button{color:var(--brand);background:var(--nav)}
.coverage{margin:0;max-height:620px;overflow:auto}
.coverage h3,.body h3,h4{margin:0 0 10px}
h4{margin-top:16px}
.refs{gap:5px;margin:8px 0 18px}
.refs button{padding:3px 6px;border:1px solid var(--line);font-size:13px}
.check,.footer{border-top:1px solid var(--line);margin-top:14px;padding-top:12px}
.check p,.body p{margin:4px 0}
small{color:var(--muted)}
.warn,[role=alert]{color:var(--danger)}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}
label{display:block;margin-top:8px}
label input,label textarea,label select{display:block;width:100%;padding:8px}
.row select{width:auto}
@media(max-width:900px){.workspace,.workspace:not(:has(aside)),.pair{grid-template-columns:1fr}.tree{display:grid;grid-template-columns:1fr 1fr;gap:6px}}
</style>

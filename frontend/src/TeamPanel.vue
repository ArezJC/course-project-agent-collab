<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue"
import { ElButton } from "element-plus"
import { UserFilled, List } from "@element-plus/icons-vue"
import AcceptancePanel from "./AcceptancePanel.vue"
import DeliveryPanel from "./DeliveryPanel.vue"
import * as api from "./api"
import { t,statusLabel } from "./ui"

const props=defineProps<{uid:number,project:api.OverviewData,csrf:string,pendingChange?:boolean}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const base="/api/projects/"+props.project.id,csrf=props.csrf
const leader=props.project.project_role==="LEADER", teacher=props.project.project_role==="TEACHER"
const active=props.project.stage!=="ARCHIVED",development=props.project.stage==="DEVELOPMENT"
const candidates=computed(()=>props.project.members.filter(m=>m.role==="MEMBER"))
const status=ref<api.Transfer|null>(),tasks=ref<api.Work[]>([]),busy=ref(false),error=ref(""),rid=ref("")
const uidToAdd=ref<number>(),target=ref<number>(),reason=ref("")
const selected=ref(""),nextOwner=ref<number|null>(null),handoff=ref("")
let command=api.formCommand()
const messages:Record<string,[string,string]>={
  TASKS_REMAIN:["请先转派未完成的任务。","Reassign unfinished work first."],
  TASK_BLOCKED:["前置未满足，请刷新任务。","Dependencies are not ready."],
  BINDING_CHANGED:["请组长先绑定已授权的仓库。","Ask the leader to bind an authorized repository."],
  REMOTE_UNAVAILABLE:["无法读取默认分支，请检查只读授权。","Check repository access."],
  VERSION_CONFLICT:["版本已更新，请刷新后重试。","Version changed. Refresh first."],
  NOT_FOUND:["请核对选课资格和成员编号。","Check enrollment and the member ID."],
  INVALID_MEMBER:["请选择同组有效成员。","Select an active member of this group."],
  NOT_ASSIGNEE:["负责人已变化，请刷新。","The owner changed. Refresh."],
  TASK_STATE:["任务状态已变化，请刷新。","Task changed. Refresh."]
}
let revision=0
async function load(){
  const current=++revision
  const [pending,work]=await Promise.all([api.request(base+"/transfers",api.transfer),
    development?api.request(base+"/tasks",api.work):Promise.resolve([])])
  if(current!==revision) return
  status.value=pending
  tasks.value=work
  selected.value=""
}
async function perform(fn:()=>Promise<unknown>,write=true){
  if(busy.value) return
  busy.value=true
  error.value=rid.value=""
  try {
    await fn()
    if(write){
      command=api.formCommand()
      target.value=uidToAdd.value=undefined
      reason.value=handoff.value=""
      await load()
      emit("refresh")
    }
  }catch(e){
    if(e instanceof api.ApiError && e.status===401) emit("expired")
    error.value=e instanceof api.ApiError ? e.message : "ERROR"
    rid.value=api.requestId(e)
  }finally{busy.value=false}
}
function changeMember(id:number,etag?:string){
  if(etag && !window.confirm(t("确认将该成员移出项目？","Remove this member from the project?"))) return
  perform(()=>api.request(base+"/members/"+id,api.empty,{csrf,method:etag?"DELETE":"PUT",etag:etag??"*"}))
}
function transfer(){
  if(teacher && !window.confirm(t("确认立即交接组长职责？","Transfer leadership immediately?"))) return
  const body={target_id:target.value,...(teacher?{reason:reason.value}:{})}
  perform(()=>api.request(base+"/transfers",api.result,command(body,csrf)))
}
function accept(id:number){
  perform(()=>api.request(base+"/transfers/"+id+"/accept",api.result,{csrf,key:command({transfer:id},csrf).key}))
}
function start(task:api.Work){
  const body={task_version:task.task_version}
  const key=command({task:task.task_id,...body},csrf).key
  perform(()=>api.request(base+"/tasks/"+task.task_id+"/start",api.started,{body,key,csrf}))
}
function assign(task:api.Work){
  const withdraw=task.status==="PENDING_REVIEW"
  if(withdraw && !window.confirm(t("撤回当前送审并转派？原件将保留。","Withdraw this submission and reassign? Evidence will be retained."))) return
  perform(()=>api.request(base+"/tasks/"+task.task_id+"/assignee",api.empty,{csrf,method:"PUT",
    etag:task.resource_etag,body:{withdraw,assignee_id:nextOwner.value,reason:handoff.value}}))
}
function owner(id:number|null){
  return id ? props.project.members.find(m=>m.id===id)?.display_name ?? t("已离组","Former member") : t("待认领","Unassigned")
}
function canAssign(task:api.Work){
  return ["TODO","IN_PROGRESS","REJECTED","PENDING_REVIEW"].includes(task.status) &&
    (leader || (teacher && (!props.project.members.some(m=>m.role==="LEADER") ||
      (task.assignee_id && !props.project.members.some(m=>m.id===task.assignee_id)))))
}
function refresh(){perform(load,false)}
onMounted(refresh)
watch(()=>props.project,refresh)
</script>

<template>
  <AcceptancePanel v-if="project.actions.includes('VIEW_DELIVERY') && (development || !active || project.stage==='QA_ACCEPTANCE')"
    :project="project" :pending-change="pendingChange" :tasks="tasks" :csrf="csrf" @expired="emit('expired')" @refresh="emit('refresh')"/>
  <section class="card team" :aria-busy="busy">
    <div class="bar">
      <h2><UserFilled/>{{t("团队协作","Team")}}</h2>
      <button :disabled="busy" @click="emit('refresh')">{{t("刷新","Refresh")}}</button>
    </div>
    <p v-if="error" role="alert">{{messages[error]?t(...messages[error]):t("操作未完成，请刷新后重试。","Refresh and retry.")}}<small>{{rid}}</small></p>
    <fieldset :disabled="busy">
      <div class="bar">
        <div class="people">
          <span v-for="m in project.members" :key="m.id" class="pill">
            {{m.display_name}} · #{{m.id}}
            <button v-if="active && leader && m.role==='MEMBER'" @click="changeMember(m.id,m.resource_etag)">
              {{t("移除","Remove")}}
            </button>
          </span>
        </div>
        <form v-if="active && leader" @submit.prevent="changeMember(uidToAdd!)">
          <input type="number" required min="1" :placeholder="t('学生编号','Student ID')" :aria-label="t('学生编号','Student ID')" v-model.number="uidToAdd">
          <ElButton native-type="submit">{{t("添加成员","Add member")}}</ElButton>
        </form>
      </div>
      <p v-if="status" class="bar">
        {{t("等待接受组长移交","Awaiting leadership transfer")}} · {{owner(status.target_id)}}
        <ElButton v-if="active && status.target_id===uid" type="primary" @click="accept(status.id)">
          {{t("接受移交","Accept role")}}
        </ElButton>
      </p>
      <details v-if="active && candidates.length && (teacher || (leader && !status))">
        <summary>{{teacher?t("应急接管","Emergency handover"):t("移交组长","Transfer leadership")}}</summary>
        <p>{{t("交接生效后须重新授权仓库，已保存的快照和任务记录仍可查阅。","Reauthorize the repository after transfer. Snapshots and task history remain available.")}}</p>
        <form @submit.prevent="transfer">
          <select v-model="target" required :aria-label="t('继任者','Successor')">
            <option disabled :value="undefined">{{t("选择继任者","Choose successor")}}</option>
            <option v-for="m in candidates" :value="m.id" :key="m.id">{{m.display_name}}</option>
          </select>
          <input v-if="teacher" required v-model.trim="reason" maxlength="300" :placeholder="t('应急原因','Emergency reason')">
          <ElButton native-type="submit">{{teacher?t("指定继任者","Appoint"):t("发起移交","Request transfer")}}</ElButton>
        </form>
      </details>
      <template v-if="development">
        <h3><List/>{{t("任务看板","Task board")}}</h3>
        <p>{{t("课程开发辅助策略","Course assistance policy")}} ·
          {{project.assistance_policy==="FULL"?t("完整参考","Full reference"):
            project.assistance_policy==="SCAFFOLD_ONLY"?t("仅脚手架","Scaffolds only"):t("已关闭","Off")}}
        </p>
        <article v-for="task in tasks" :key="task.task_id">
          <div class="bar">
            <strong>{{task.task_id}} · {{task.title}}</strong>
            <span class="tag">{{statusLabel(task.status)}}</span>
          </div>
          <p>{{owner(task.assignee_id)}} · {{task.hours}} h · {{task.due_at.slice(0,10)}} UTC · {{task.delivery}}</p>
          <p v-for="d in task.dependencies" :key="d.predecessor">{{d.predecessor}} ·
            {{d.kind==="HARD"?t("硬依赖","Hard"):t("软依赖","Soft")}} {{d.contract_ref}}
            · {{d.blocks_start?t("前置未完成，暂不能开始","Blocked"):d.blocks_submit?t("可并行，暂不能提交","Parallel work allowed, submission blocked"):t("已满足","Ready")}}
          </p>
          <details><summary>{{t("验收检查","Checks")}}</summary>
            <p v-for="c in task.checks" :key="c.check_id">{{c.check_id}} · {{c.check_text}}</p>
          </details>
          <p v-if="task.start_sha">{{t("起始版本","Baseline")}} <code>{{task.start_sha}}</code></p>
          <div class="people">
            <ElButton v-if="!teacher && task.status==='TODO' && (!task.assignee_id || task.assignee_id===uid)"
              type="primary" :disabled="busy || task.start_blocked" @click="start(task)">
              {{task.assignee_id?t("开始任务","Start"):t("认领并开始","Claim and start")}}
            </ElButton>
            <button v-if="canAssign(task)" @click="selected=task.task_id;nextOwner=task.assignee_id;handoff=''">
              {{t("调整负责人","Reassign")}}
            </button>
          </div>
          <form v-if="selected===task.task_id" @submit.prevent="assign(task)">
            <select v-model="nextOwner" :aria-label="t('负责人','Assignee')">
              <option :value="null">{{t("待认领","Unassigned")}}</option>
              <option v-for="m in project.members" :key="m.id" :value="m.id">{{m.display_name}}</option>
            </select>
            <input v-model.trim="handoff" required maxlength="300" :placeholder="t('交接原因','Reason')">
            <ElButton native-type="submit" :disabled="task.assignee_id===nextOwner">{{t("确认调整","Confirm")}}</ElButton>
          </form>
          <DeliveryPanel :project="project" :task="task" :uid="uid" :csrf="csrf"
            @refresh="refresh" @expired="emit('expired')"/>
        </article>
      </template>
    </fieldset>
  </section>
</template>
<style scoped>
.team {overflow-wrap:anywhere}
.bar,.people,form,.pill {display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.bar {justify-content:space-between}
h2 {margin:0}
fieldset {min-width:0;padding:0;border:none}
.pill {background:var(--soft);border-radius:8px;padding:6px 12px}
input {min-width:0;width:160px}
details,form,.people {margin-block:12px}
summary {cursor:pointer;color:var(--brand)}
article {padding:16px 0;border-top:1px solid var(--line)}
code {user-select:all}
</style>

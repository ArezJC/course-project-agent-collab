<script setup lang="ts">
import { ref } from "vue"
import ChangePanel from "./ChangePanel.vue"
import ProgressPanel from "./ProgressPanel.vue"
import { Document, Clock, User, Check, Lock } from "@element-plus/icons-vue"
import { stages, type Detail, type OverviewData } from "./api"
import RequirementQuestions from "./RequirementQuestions.vue"
import TeamPanel from "./TeamPanel.vue"
import RepositoryPanel from "./RepositoryPanel.vue"
import PlanningPanel from "./PlanningPanel.vue"
import SrsReview from "./SrsReview.vue"
import { t, label, language } from "./ui"

const pendingChange=ref(false)
const progress=ref<InstanceType<typeof ProgressPanel>>()
defineExpose({show:(index:number)=>progress.value?.show(index)})
defineProps<{demo:boolean,uid:number,project:OverviewData,csrf:string}>()
defineEmits<{refresh:[],expired:[]}>()
function activity(action:Detail["activity"][number]["action"]){
  if(action==="REPOSITORY_BOUND") return t("已验证只读仓库","Read-only repository verified")
  if(action==="REPOSITORY_REVOKED") return t("已解除仓库绑定","Repository unbound")
  if(action==="SNAPSHOT_VERIFIED") return t("快照已存储并校验","Snapshot saved and verified")
  if(action==="PLAN_CREATED") return t("已生成规划草案","Plan drafted")
  if(action==="PLAN_REVISED") return t("已重新复核规划","Plan reviewed again")
  if(action==="PLAN_REJECTED") return t("已驳回规划","Plan rejected")
  if(action==="PLAN_ACCEPTED") return t("已确认规划并派发任务","Tasks dispatched")
  if(action==="SRS_REJECTED") return t("组长已驳回需求草案","Leader rejected the draft")
  if(action==="SRS_REVISED") return t("组长已提交草案修订","Leader submitted a revision")
  if(action==="SRS_ACCEPTED") return t("需求已锁定，进入架构与规划","Requirements locked. Planning started.")
  if(action==="REQUIREMENT_STARTED") return t("组长已开始需求追问","Leader started requirements questions")
  if(action==="REQUIREMENT_RETRIED") return t("组长已重新发送需求请求","Leader retried the requirements request")
  if(action==="REQUIREMENT_ANSWERED") return t("组长已提交需求补答","Leader submitted an answer")
  return t("项目已创建，进入需求分析","Project created. Requirements stage started.")
}
</script>
<template>
  <div class="title"><h1>{{project.title}}</h1><span class="tag">{{label(project.project_role)}}</span></div>
  <ol class="card steps">
    <li v-for="(stage,index) in stages" :key="stage" :aria-current="project.stage===stage?'step':undefined">
      <strong><Check v-if="index<stages.indexOf(project.stage)"/><template v-else>{{index+1}}</template></strong>
      {{label(stage)}}
    </li>
  </ol>
  <details v-if="project.origin" class="card" open>
    <summary>{{project.origin.kind==="TOPIC"?t("教师命题","Course topic"):t("自拟选题","Proposal")}}
      · v{{project.origin.version}} · {{t("截止","Due")}} {{new Date(project.origin.deadline).toLocaleString(language)}}</summary>
    <p>{{project.origin.requirements}}</p>
    <p v-for="c in project.origin.criteria" :key="c.id"><b>{{c.id}}</b> · {{c.text}}</p>
  </details>
  <ProgressPanel v-if="demo" ref="progress" :project="project" :csrf="csrf"
    :key="[project.id,project.project_role,project.stage].join('-')" @expired="$emit('expired')" @refresh="$emit('refresh')"/>
  <ChangePanel @pending="pendingChange=$event" v-if="demo && project.stage==='DEVELOPMENT' && project.project_role==='LEADER' && project.planning"
    :key="[project.id,project.requirement_version].join('-')" :project="project" :csrf="csrf"
    @refresh="$emit('refresh')" @expired="$emit('expired')"/>
  <TeamPanel :pending-change="pendingChange && project.project_role==='LEADER'" :project="project" :uid="uid" :csrf="csrf" :key="project.id+'-'+project.project_role+'-'+project.stage"
    @refresh="$emit('refresh')" @expired="$emit('expired')"/>
  <PlanningPanel v-if="project.planning" :project="project" :data="project.planning" :csrf="csrf"
    :key="[project.id,project.stage,project.planning.run?.run_id,project.planning.run?.status,project.planning.run?.gate_status].join('-')"
    @refresh="$emit('refresh')" @expired="$emit('expired')"/>
  <RepositoryPanel v-if="project.actions.includes('VIEW_REPOSITORY') && project.stage!=='ARCHIVED' &&
    (!project.planning?.published || project.planning.published.tasks.some(task=>task.type==='SOURCE'))" :key="project.id+'-'+project.project_role" :pid="project.id"
    :csrf="csrf" @expired="$emit('expired')" @refresh="$emit('refresh')"/>
  <div class="columns">
    <section class="card">
      <h2><Document/>{{t("初始需求","Initial requirements")}}</h2>
      <p class="bodytext">{{project.initial_requirement || t("未填写初始需求。","No initial requirements provided.")}}</p>
      <RequirementQuestions v-if="project.project_role==='LEADER' && project.stage==='REQUIREMENT' &&
        project.actions.includes('GENERATE_SRS') && project.requirement_run_id!==undefined"
        :model="project.requirement_model" :key="project.id+'-'+project.requirement_run_id" :pid="project.id" :run="project.run" :csrf="csrf"
        @refresh="$emit('refresh')" @expired="$emit('expired')"/>
      <SrsReview v-if="project.run?.status==='SUCCEEDED' && project.project_role==='LEADER'"
        :key="project.run.run_id+'-'+project.run.gate?.status" :pid="project.id" :run="project.run"
        :csrf="csrf" @refresh="$emit('refresh')" @expired="$emit('expired')"/>
      <div v-else-if="project.document" class="sub">
        <h3><Lock/>{{t("正式需求规格说明书","Confirmed specification")}} v{{project.document.version}}</h3>
        <pre>{{project.document.markdown}}</pre>
        <a :href="'/api/projects/'+project.id+'/documents/'+project.document.id+'/download?format=md'" download>
          {{t("下载 Markdown","Download Markdown")}}
        </a>
      </div>
      <div v-else-if="project.summary" class="sub">
        <h3><Clock/>{{t("需求草案待组长确认","Awaiting leader approval")}} · v{{project.summary.draft_version}}</h3>
      </div>
      <div v-else class="sub"><h3><Lock/>{{t("需求规格说明书","Requirements specification")}}</h3>
        <span>{{t("尚未生成正式版本","No confirmed version yet")}}</span>
      </div>
    </section>
    <div>
      <section class="card">
        <h2><User/>{{t("项目成员","Project members")}}</h2>
        <div class="person" v-for="m in project.members" :key="m.id">
          <b class="avatar">{{m.display_name.slice(0,1)}}</b>{{m.display_name}}<span class="tag">{{label(m.role)}}</span>
        </div>
      </section>
      <section class="card">
        <h2><Clock/>{{t("最近动态","Recent activity")}}</h2>
        <div class="event" v-for="event in project.activity" :key="event.created_at">
          {{activity(event.action)}}
          <time :datetime="event.created_at">{{new Date(event.created_at).toLocaleString(language)}}</time>
        </div>
      </section>
    </div>
  </div>
</template>
<style scoped>
pre {font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}
a {color:var(--brand)}
</style>

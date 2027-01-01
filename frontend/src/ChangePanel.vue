<script setup lang="ts">
import {onMounted,ref} from "vue"
import ScopeEditor from "./ScopeEditor.vue"
import * as api from "./api"
import {t} from "./ui"

const props=defineProps<{project:api.Detail,csrf:string}>()
const emit=defineEmits<{expired:[],refresh:[],pending:[boolean]}>()
const path="/api/projects/"+props.project.id+"/requirement-changes"
const proposal=ref<api.ChangePreview|null>(),busy=ref(false),error=ref("")
const base=ref<api.ChangeBase>()
const field=ref("PROMPT"),replacement=ref(""),reason=ref("")
let command=api.formCommand()
async function run(action:"EDIT"|"PREVIEW"|"ACCEPT"|"CANCEL"|"LOAD"){
  if(busy.value)return
  busy.value=true
  error.value=""
  try{
    const p=proposal.value
    if(action==="EDIT" && field.value==="STRUCTURE"){
      base.value=await api.request(path+"?editing=true",api.changeBase)
      return
    }
    if(action==="PREVIEW"){
      if(field.value==="STRUCTURE" && !base.value)return
      const body=field.value==="STRUCTURE" && base.value?{
        kind:"STRUCTURE",items:base.value.items,plan:base.value.plan,reason:reason.value,
        requirement_version:base.value.requirement_version,plan_version:base.value.plan_version
      }:{kind:field.value==="PROMPT"?"PROMPT":"RULE",item_id:field.value==="PROMPT"?"A2":field.value,
        replacement:replacement.value,reason:reason.value,requirement_version:props.project.requirement_version,
        plan_version:props.project.planning?.version}
      await api.request(path,api.changeReceipt,command(body,props.csrf))
    }else if(action!=="LOAD" && action!=="EDIT" && p){
      const body={decision:action,impact:action==="ACCEPT"?p.impact:[]}
      await api.request(path+"/"+p.change_id+"/decision",api.changeReceipt,command(body,props.csrf))
      command=api.formCommand()
      reason.value=replacement.value=""
      field.value="PROMPT"
      base.value=undefined
      emit("refresh")
    }
    proposal.value=await api.request(path,api.changePreview)
    emit("pending",!!proposal.value)
  }catch(e){
    if(e instanceof api.ApiError && e.status===401)emit("expired")
    error.value=e instanceof api.ApiError && [409,422].includes(e.status)?
      t("请检查映射、依赖、成员容量、日期和版本。","Check coverage, dependencies, capacity, dates and versions.")+" "+e.message+" "+api.requestId(e):
      t("版本冲突时请撤销并重算，其他错误请核对输入。","Cancel and recalculate stale changes, or check inputs.")+" "+api.requestId(e)
  }finally{busy.value=false}
}
onMounted(()=>run("LOAD"))
</script>
<template>
  <section class="card change">
    <h2>{{t("开发期需求变更","Requirements changes")}}</h2>
    <p v-if="error" role="alert">{{error}}</p>
    <fieldset :disabled="busy">
      <template v-if="proposal">
        <p>{{proposal.request.item_id??t("结构变更","Scope change")}} · SRS v{{proposal.request.requirement_version}} · WBS v{{proposal.request.plan_version}}
          · {{proposal.request.reason}}</p>
        <p>{{t("当前","Current")}} · {{proposal.before}}</p>
        <p>{{t("拟改为","Proposed")}} · {{proposal.after}}</p>
        <template v-if="proposal.diff">
          <p v-for="i in proposal.diff.items" :key="i.id">{{i.id}} · {{i.before?.text??"—"}} {{i.before?.related_ids.join(" / ")}} → {{i.after?.text??"—"}} {{i.after?.related_ids.join(" / ")}}</p>
          <p>{{t("新增","Added")}} {{proposal.diff.added.join(", ")||"—"}} · {{t("修改","Changed")}} {{proposal.diff.modified.join(", ")||"—"}} · {{t("移除","Removed")}} {{proposal.diff.removed.join(", ")||"—"}}</p>
          <p v-if="proposal.diff.contract_changed">{{t("架构或契约已变更，全部重验。","Architecture or contract changed. Recheck all.")}}</p>
          <details v-if="proposal.request.plan"><summary>{{t("复核任务、依赖和检查项","Review tasks, dependencies and checks")}}</summary>
            <div v-for="(plan,n) in [proposal.previous_plan,proposal.request.plan]" :key="n">
              <b>{{n?t("变更后","After"):t("变更前","Before")}}</b>
              <p>{{plan?.architecture}} · {{plan?.interface}} · {{plan?.contract_ref}}</p>
              <div v-for="task in plan?.tasks" :key="task.id">
                <b>{{task.id}} {{task.title}}</b> · {{task.type}} · {{task.delivery}} · {{task.hours}} h · {{task.due_at}} · {{project.members.find(m=>m.id===task.assignee_id)?.display_name??"—"}}
                <p v-for="e in task.dependencies" :key="e.task_id">← {{e.task_id}} · {{e.kind}}</p>
                <p v-for="c in task.checks" :key="c.id">{{c.id}} · {{c.item_id}} · {{c.text}} · {{c.contribution}}</p>
              </div>
            </div>
          </details>
        </template>
        <template v-if="proposal.forecast">
          <p>{{t("按周容量均摊估算，剩余工时与预计完成日","Estimated remaining work and finish at weekly capacity")}} · {{proposal.forecast.as_of}} UTC</p>
          <p>{{proposal.forecast.before.hours}} h / {{proposal.forecast.before.finish??"—"}} → {{proposal.forecast.after.hours}} h / {{proposal.forecast.after.finish??"—"}}</p>
          <p v-for="(days,key) in proposal.forecast.after.late_days" :key="key">{{key}} · {{t("预计逾期天数","Days late")}} {{days}}</p>
          <p v-if="proposal.forecast.after.unknown.length">{{t("容量不足或前置未定，暂无法估算","Unknown capacity or predecessor")}} · {{proposal.forecast.after.unknown.join(", ")}}</p>
        </template>
        <p>{{t("影响范围","Affected")}} · {{proposal.impact.join(" / ")}} · {{t("新版涉及工时","Affected hours")}} {{proposal.hours}} h</p>
        <p>{{t("沿用已通过证据","Reuse passed evidence")}} · {{proposal.reuse.join(" / ") || "—"}}</p>
        <p>{{t("待决期间旧版继续生效，暂停发起验收。确认会撤回受影响的待审提交并重开已完成任务。","The current version stays active. Approval withdraws affected reviews and reopens completed work.")}}</p>
        <button @click="run('CANCEL')">{{t("撤销提议","Cancel change")}}</button>
        <button class="primary" @click="run('ACCEPT')">{{t("确认换版与重验范围","Confirm change and scope")}}</button>
      </template>
      <details v-else-if="proposal===null">
        <summary>{{t("提出变更","Propose a change")}}</summary>
        <form @submit.prevent="run('PREVIEW')">
          <label>{{t("变更项","Change")}}
            <select v-model="field" @change="run('EDIT')">
              <option value="STRUCTURE">{{t("增删需求、任务与依赖","Edit requirements and tasks")}}</option>
              <option value="PROMPT">{{t("仅 A2 界面提示，接口不变","A2 UI message only")}}</option>
              <option v-for="id in ['F1','N1','A1','A2']" :key="id" :value="id">{{id}} · {{t("修改规则，全量重验","Rule change, full recheck")}}</option>
            </select>
          </label>
          <ScopeEditor v-if="field==='STRUCTURE' && base" :key="base.plan_version" :base="base" :members="project.members"/>
          <label v-if="field!=='STRUCTURE'">{{t("新内容","Replacement")}}<textarea v-model.trim="replacement" required maxlength="400"/></label>
          <label>{{t("变更理由","Reason")}}<input v-model.trim="reason" required maxlength="300"></label>
          <button :disabled="field==='STRUCTURE' && !base">{{t("生成差异与影响清单","Preview impact")}}</button>
        </form>
      </details>
      <button v-if="error" @click="run('LOAD')">{{t("重新读取","Reload")}}</button>
    </fieldset>
  </section>
</template>
<style scoped>
.change {overflow-wrap:anywhere}
fieldset {min-width:0;border:0;padding:0;margin:0}
form,label {display:grid;gap:8px;margin-block:10px}
input,textarea,select {min-width:0;max-width:100%}
p {white-space:pre-wrap}
</style>

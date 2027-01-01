<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue"
import { ElButton } from "element-plus"
import { Document, Lock } from "@element-plus/icons-vue"
import * as api from "./api"
import { t } from "./ui"

const props=defineProps<{pid:number,run:api.RequirementRun,csrf:string}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const gate=computed(()=>props.run.gate)
const mode=ref<"read"|"edit"|"reject"|"accept">("read")
const fields=ref<Record<string,string>>({})
const note=ref(""),busy=ref(false),error=ref(""),rid=ref("")
const command=api.formCommand(), next=api.latestOnly()
onBeforeUnmount(()=>next())
const pending=computed(()=>gate.value?.status==="PENDING_CONFIRM")
const items=computed(()=>gate.value?.draft.items ?? [])
const changes=computed(()=>Object.fromEntries(items.value
  .filter(i=>fields.value[i.id]?.trim()!==i.text)
  .map(i=>[i.id,fields.value[i.id]?.trim()])))
const valid=computed(()=>{
  if(mode.value==="accept") return pending.value
  if(mode.value==="edit") return !!Object.keys(changes.value).length &&
    Object.values(changes.value).every(x=>x && Array.from(x).length<=12000)
  return !!note.value.trim() && Array.from(note.value.trim()).length<=4000
})
function before(id:string){return gate.value?.review.before.items.find(i=>i.id===id)?.text}
function startEditing(){
  fields.value=Object.fromEntries(items.value.map(i=>[i.id,i.text]))
  mode.value="edit"
}
function itemName(id:string) {
  if(id.startsWith("C"))return t("课程验收标准 · 只读","Course criterion · read only")
  if(id==="F1") return t("核心功能","Function")
  if(id==="N1") return t("冲突规则","Conflict rule")
  if(id==="A1") return t("验收场景","Acceptance scenario")
  return t("冲突分支验收","Conflict outcome")
}
async function send(){
  if(!valid.value || busy.value || error.value==="conflict") return
  const fresh=next(),g=gate.value
  const root="/api/projects/"+props.pid
  busy.value=true
  error.value=rid.value=""
  try{
    if(!g){
      await api.request(root+"/agent-runs",api.receipt,command({
        action:"GENERATE_SRS",context_run_id:props.run.run_id,user_input:note.value.trim()
      },props.csrf))
    }else{
      const url=root+"/gates/"+g.gate_id
      const draft_version=g.draft_version
      if(mode.value==="edit"){
        await api.request(url+"/revisions",api.receipt,command({draft_version,changes:changes.value,model:props.run.model},props.csrf))
      }else{
        const decision=mode.value==="accept"?"ACCEPT":"REJECT"
        const body=decision==="ACCEPT"?{draft_version,decision}:{draft_version,decision,feedback:note.value.trim()}
        const result=await api.request(url+"/decision",api.decided,command(body,props.csrf))
        if(result.gate_id!==g.gate_id || result.draft_version!==draft_version || result.decision!==decision)
          throw new api.ApiError(502,"INVALID_RESPONSE")
      }
    }
    if(fresh()) emit("refresh")
  }catch(e){
    if(!fresh()) return
    if(e instanceof api.ApiError){
      if(e.status===401) return emit("expired")
      if(e.status===403 || e.status===404) return emit("refresh")
      if(e.message==="INPUT_LIMIT" || e.message==="SENSITIVE_INPUT"){
        error.value=e.message
        return
      }
      rid.value=e.requestId
    }
    error.value=e instanceof api.ApiError && e.status===409?"conflict":"retry"
  }finally{
    if(fresh()) busy.value=false
  }
}
</script>

<template>
  <section aria-labelledby="draft-title" class="spec">
    <h2 id="draft-title"><Document/>{{t("需求规格说明书","Specification")}}
      <span v-if="gate" class="tag">{{t("草案","Draft")}} v{{gate.draft_version}}</span>
    </h2>
    <p v-if="run.mode==='REAL'" class="help">{{t("DeepSeek 已复核。请人工核对验收条件，提交修改会再次发送草案与驳回理由。",
      "Reviewed by DeepSeek. Verify the criteria. Editing resends the draft and feedback.")}}</p>
    <p v-else class="help">{{t("本地样例按规则检查条目与引用。请核对实际含义和验收条件。",
      "Local sample checks structure and references only. Verify the meaning and criteria.")}}</p>
    <template v-if="gate">
      <div v-if="gate.feedback || gate.review.feedback" class="notice">
        <strong>{{pending?t("上次驳回理由","Previous feedback"):t("已驳回","Rejected")}}</strong>
        <p>{{gate.feedback || gate.review.feedback}}</p>
      </div>
      <h3>{{gate.draft.title}}</h3>
      <p class="help">{{t("范围","Scope")}} · {{gate.draft.scope}}</p>
      <div v-for="item in items" :key="item.id" class="entry">
        <h3><b>{{item.id}}</b>{{itemName(item.id)}}
          <small v-if="item.related_ids.length">{{t("关联","Refs")}} {{item.related_ids.join(" · ")}}</small>
        </h3>
        <textarea v-if="mode==='edit' && !item.id.startsWith('C')" v-model="fields[item.id]" :aria-label="item.id+' '+itemName(item.id)"
          rows="3" :disabled="busy" required/>
        <p v-else>{{item.text}}</p>
        <details v-if="before(item.id) && before(item.id)!==item.text">
          <summary>{{t("查看修改前内容","Compare with previous text")}}</summary>
          <p>{{before(item.id)}}</p>
        </details>
        <small v-if="!before(item.id)">{{t("本轮新增","Added in this revision")}}</small>
      </div>
      <div class="notice">
        <h3>{{t("架构规划角色复核","Planning review")}} · {{run.mode==="REAL"?"DeepSeek":t("样例","Sample")}}</h3>
        <div v-for="round in gate.review.rounds" :key="round.round">
          <strong>{{round.verdict==="REVISE"?t("建议修订","Revision requested"):t("结构检查通过","Structure verified")}}</strong>
          <small> · {{round.checked_ids.join(" / ")}}</small>
          <p>{{round.summary}}</p>
        </div>
      </div>
      <div v-if="mode==='read'" class="buttons">
        <ElButton @click="startEditing">{{pending?t("编辑草案","Edit draft"):t("按意见修订","Revise draft")}}</ElButton>
        <template v-if="pending">
          <ElButton @click="mode='reject'">{{t("驳回","Reject")}}</ElButton>
          <ElButton type="primary" @click="mode='accept'"><Lock/>{{t("锁定需求","Lock specification")}}</ElButton>
        </template>
      </div>
    </template>
    <form v-if="mode!=='read' || !gate" @submit.prevent="send">
      <template v-if="mode==='reject' || !gate">
        <label for="srs-note">{{gate?t("驳回理由（必填）","Reason for rejection (required)"):
          t("补充冲突方的验收条件，以生成样例草案","Add the conflict outcome to generate a sample draft")}}</label>
        <textarea id="srs-note" rows="3" required v-model="note" :disabled="busy"/>
        <small>{{Array.from(note.trim()).length}} / 4000</small>
      </template>
      <p v-else-if="mode==='accept'" class="notice">
        {{t("确认后将冻结本版正文，项目进入架构与规划阶段。当前草案不能再修改，不会自动派发任务。",
        "Confirming freezes this version and starts planning. No tasks will be created.")}}
      </p>
      <p v-else class="help">{{t("至少修改一项，每项 1～12000 字。提交后原版本失效，新版本须重新复核。",
        "Change at least one item (1–12000 characters each). Submitting replaces this draft and starts a new review.")}}</p>
      <div v-if="error" role="alert">
        {{error==="SENSITIVE_INPUT"?t("检测到疑似凭据，请去除后再提交。","Remove possible credentials before submitting."):
          error==="INPUT_LIMIT"?t("请缩短内容后再次提交。补答和驳回理由各限 1800 字节，修订合计限 4500 字节。",
            "Shorten the content. Answers and feedback allow 1800 bytes each, edits 4500 bytes total."):
          error==="conflict"?t("草案已变化或复核不完整，请刷新。","Draft changed or incomplete. Refresh."):
          t("未能确认结果，请重试。","Result not confirmed. Please retry.")}}
        <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
      </div>
      <div class="buttons">
        <ElButton v-if="gate" :disabled="busy" @click="mode='read';error=note=''">{{t("取消","Cancel")}}</ElButton>
        <ElButton v-if="error==='conflict'" @click="emit('refresh')">{{t("加载最新版本","Refresh")}}</ElButton>
        <ElButton v-else type="primary" :disabled="!valid || busy" :loading="busy" native-type="submit">
          {{mode==="accept"?t("确认锁定","Confirm lock"):mode==="reject"?t("确认驳回","Confirm rejection"):
            gate?t("提交并重新复核","Submit for review"):t("生成样例草案","Generate draft")}}
        </ElButton>
      </div>
    </form>
  </section>
</template>

<style scoped>
.spec {border-top:1px solid var(--line);padding-top:20px}
.spec h2,.spec h3,.buttons {flex-wrap:wrap}
.spec p {white-space:pre-wrap;margin:8px 0}
.spec small,.help {color:var(--muted);font-weight:400}
.entry {margin:18px 0;border-top:1px solid var(--line);padding-top:16px}
.entry b,summary,.notice strong {color:var(--brand)}
summary {cursor:pointer}
.notice {padding:16px;border-radius:8px;background:var(--soft);margin:16px 0}
.notice div {margin-top:12px}
.buttons {display:flex;gap:10px;justify-content:flex-end;margin-top:16px}
.buttons .el-button {margin:0}
textarea {margin-top:8px}
</style>

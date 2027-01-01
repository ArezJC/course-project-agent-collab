<script setup lang="ts">
import { computed,ref,onActivated } from "vue"
import { Cpu,Refresh } from "@element-plus/icons-vue"
import { request,ApiError } from "../api"
import { t } from "../ui"
import { agent,agents,version,values,command,roles,limits,page,query,type Agent,type Version,type Params,type RoleCode } from "./contracts"
import { useTask,roleName,when } from "./shared"
import Feedback from "./Feedback.vue"

const {run,state,csrf}=useTask(),post=command()
const all=ref<Agent[]>([]),current=ref<Agent>(),draft=ref<Params>(),reason=ref("")
const past=ref<Version[]>([]),cursor=ref<number|null>(null),source=ref<number>()
const names=computed(()=>({max_input_tokens:t("输入上限","Input limit"),max_output_tokens:t("输出上限","Output limit"),
  timeout_ms:t("超时","Timeout"),instruction_version:t("职责说明","Instructions"),model_id:t("模型","Model")}))
const fields=["instruction_version","model_id",...limits] as const
const changed=computed(()=>fields.some(k=>draft.value?.[k]!==current.value?.[k]))
function use(v:Version){
  draft.value=values(v)
  source.value=v.version
  reason.value=""
}
async function history(role:RoleCode,more=false){
  const data=await request(query("agents/"+role+"/versions",{cursor:more?cursor.value:null,limit:8}),page(version))
  if(data.items.some(v=>v.role_code!==role))throw new ApiError(502,"INVALID_RESPONSE")
  past.value=more?[...past.value,...data.items]:data.items
  cursor.value=data.next_cursor
}
async function load(role?:RoleCode){
  const data=await request(query("agents"),agents)
  all.value=data.items.sort((a,b)=>roles.indexOf(a.role_code)-roles.indexOf(b.role_code))
  const code=role??"req_analyst"
  const head=await request(query("agents/"+code),agent)
  if(head.role_code!==code)throw new ApiError(502,"INVALID_RESPONSE")
  await history(code)
  if(past.value[0]?.version!==head.version)throw new ApiError(412,"VERSION_CONFLICT")
  current.value=head
  use(head)
}
function refresh(role=current.value?.role_code){
  if((changed.value || reason.value) && !state.conflict && !confirm(t("放弃未发布的修改？","Discard unpublished changes?")))return
  run(()=>load(role))
}
function publish(){
  const value=draft.value,head=current.value
  if(!value || !head || state.conflict || !reason.value || !changed.value)return
  if(!confirm(t("确认发布新版本？仅影响新受理的运行。","Publish a new version for future runs only?")))return
  run(async()=>{
    const path="agents/"+head.role_code+"/versions"
    const saved=await request(query(path),agent,post(path,{...value,reason:reason.value},csrf,head.resource_etag))
    if(saved.role_code!==head.role_code || saved.version!==head.version+1)throw new ApiError(502,"INVALID_RESPONSE")
    state.saved=true
    current.value=saved
    use(saved)
    await load(head.role_code)
  })
}
onActivated(()=>{if(!changed.value && !reason.value)run(()=>load(current.value?.role_code))})
</script>
<template>
  <fieldset class="stack" :disabled="state.busy">
    <div class="bar"><h2><Cpu/>{{t("智能体配置","Agent configuration")}}</h2>
      <button class="outline" @click="refresh()"><Refresh/>{{t("刷新","Refresh")}}</button></div>
    <Feedback :state="state" @refresh="refresh()"/>
    <div class="role-list">
      <button v-for="item in all" :key="item.role_code" class="choice" :aria-pressed="current?.role_code===item.role_code"
        @click="refresh(item.role_code)">{{roleName(item.role_code)}}<span class="pill">v{{item.version}}</span></button>
    </div>
    <div v-if="current && draft" class="split">
      <form class="box stack" @submit.prevent="publish">
        <div class="bar"><h3>{{roleName(current.role_code)}} <span class="pill ok">{{t("生效中","Active")}} v{{current.version}}</span></h3>
          <small>{{when(current.published_at)}}</small></div>
        <div class="compare">
          <label>{{names.instruction_version}}<select v-model="draft.instruction_version">
            <option v-for="v in current.allowed.instruction_versions" :key="v">{{v}}</option></select></label>
          <label>{{names.model_id}}<select v-model="draft.model_id"><option v-for="m in current.allowed.model_ids" :key="m">{{m}}</option></select></label>
        </div>
        <div class="filters">
          <label v-for="k in limits" :key="k">{{names[k]}} · {{k==="timeout_ms"?"ms":"Token"}}
            <input type="number" required step="1" :min="current.allowed[k][0]" :max="current.allowed[k][1]" v-model.number="draft[k]">
            <small>{{current.allowed[k].join(" – ")}}</small>
          </label>
        </div>
        <div class="inset stack" v-if="changed || source!==current.version">
          <h3>{{t("发布前对比","Review changes")}} · v{{current.version}} → v{{current.version+1}}</h3>
          <small v-if="source!==current.version">{{t("参数取自历史版本","Based on version")}} v{{source}}</small>
          <div v-for="k in fields" :key="k" class="bar" :class="{warn:current[k]!==draft[k]}">
            <span>{{names[k]}}</span><b>{{current[k]}} → {{draft[k]}}</b>
          </div>
        </div>
        <label>{{t("发布原因","Publication reason")}}<textarea required maxlength="300" v-model.trim="reason"/></label>
        <small>{{t("仅影响新运行。恢复旧参数也会发布新版本，课程策略和外发许可保持不变。","Only new runs are affected. Restoring settings creates a version and preserves course policies and sharing permissions.")}}</small>
        <div class="group"><button class="solid" :disabled="state.conflict || !changed || !reason">{{t("确认发布","Publish")}}</button>
          <button type="button" @click="use(current)">{{t("重置","Reset")}}</button></div>
      </form>
      <section class="box stack">
        <h3>{{t("版本历史","Version history")}}</h3>
        <div class="revision" v-for="v in past" :key="v.version">
          <div class="bar"><b>v{{v.version}}</b><span v-if="v.version===current.version" class="pill ok">{{t("当前","Current")}}</span>
            <button v-else @click="use(v)">{{t("载入旧值","Load settings")}}</button></div>
          <p>{{v.instruction_version}} · {{v.model_id}}</p>
          <small>{{t("输入 / 输出","In / out")}} {{v.max_input_tokens}} / {{v.max_output_tokens}} · {{v.timeout_ms}} ms</small>
          <small>{{when(v.published_at)}} · {{v.published_by?"#"+v.published_by:t("初始配置","Initial")}}</small>
        </div>
        <button v-if="cursor" @click="run(()=>history(current!.role_code,true))">{{t("更多版本","More versions")}}</button>
      </section>
    </div>
  </fieldset>
</template>
<style scoped>
.role-list {display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}
.admin .choice {background:var(--surface);flex-wrap:wrap}
.revision {padding-top:12px;border-top:1px solid var(--line)}
@media(max-width:970px){.role-list{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.role-list{grid-template-columns:1fr}}
</style>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue"
import { ElButton } from "element-plus"
import { FolderChecked } from "@element-plus/icons-vue"
import * as api from "./api"
import { t } from "./ui"

const props=defineProps<{pid:number,csrf:string}>()
const emit=defineEmits<{expired:[],refresh:[]}>()
const base=`/api/projects/${props.pid}`, url=base+"/repository"
const view=ref<api.Repository>(), heads=ref<api.Refs>(), branch=ref("")
const busy=ref(false), error=ref(""), rid=ref(""), removing=ref(false)
const pending=computed(()=>view.value?.jobs.some(j=>["RUNNING","QUEUED"].includes(j.status)))
let timer:number|undefined, disposed=false, command=api.formCommand()
const reasons:Record<string,[string,string]>={
  HEAD_MOVED:["分支已移动，请重新读取并确认。","Branch moved. Reload and confirm."],
  REMOTE_UNAVAILABLE:["请检查仓库、只读授权和网络。","Check repository access and connectivity."],
  UNSAFE_TREE:["有不支持的文件或疑似凭据，请检查后重试。","Check unsupported files and potential credentials."],
  TIMEOUT:["取件超时，请重新确认。","Timed out. Confirm again."],
  STORAGE_FAILED:["存储校验失败，请稍后重试。","Storage check failed. Try later."],
  ACCESS_REVOKED:["权限已变更。","Access changed."],
  BINDING_CHANGED:["绑定或项目版本已变化，请刷新。","Binding or project changed. Refresh."],
  VERSION_CONFLICT:["版本已变化，请刷新。","Version changed. Refresh."],
  CAPTURE_IN_PROGRESS:["已有取件作业，请刷新。","Capture in progress. Refresh."]
}
async function load(){
  const data=await api.request(url,api.repository)
  if(heads.value?.version!==data.binding?.version) heads.value=undefined
  const wasPending=pending.value
  view.value=data
  if(wasPending && !pending.value) emit("refresh")
}
async function perform(fn:()=>Promise<void>){
  if(busy.value || disposed) return
  clearTimeout(timer)
  busy.value=true
  error.value=rid.value=""
  removing.value=false
  try { await fn() }
  catch(e){
    if(e instanceof api.ApiError && e.status===401) emit("expired")
    heads.value=undefined
    error.value=e instanceof api.ApiError ? e.message : "UNAVAILABLE"
    rid.value=api.requestId(e)
  } finally {
    busy.value=false
    if(!disposed && pending.value && !error.value) timer=window.setTimeout(()=>perform(load),1800)
  }
}
async function bind(){
  const target={platform:view.value?.target_platform ?? "GITHUB",repository:view.value?.target}
  const etag=view.value?.binding?.resource_etag ?? "*"
  const csrf=props.csrf
  const grant=await api.request(url+"/authorizations",api.grant,{body:target,csrf})
  if(disposed) return
  await api.request(url,api.empty,{body:{...target,...grant},csrf,method:"PUT",etag})
  await load()
  emit("refresh")
}
async function unbind(){
  await api.request(url,api.empty,{method:"DELETE",csrf:props.csrf,etag:view.value?.binding?.resource_etag})
  await load()
  emit("refresh")
}
async function readRefs(){
  const data=await api.request(url+"/refs",api.refs)
  if(data.version!==view.value?.binding?.version) throw new api.ApiError(409,"BINDING_CHANGED")
  heads.value=data
  branch.value=data.default_branch
}
async function capture(){
  if(!heads.value) return
  const body={binding_version:heads.value.version,branch:branch.value,sha:heads.value.heads[branch.value]}
  await api.request(url+"/captures",api.queued,command(body,props.csrf))
  command=api.formCommand()
  heads.value=undefined
  await load()
}
onMounted(()=>perform(load))
onBeforeUnmount(()=>{disposed=true;clearTimeout(timer)})
</script>

<template>
  <section class="card repository" :aria-busy="busy">
    <div class="title">
      <h2><FolderChecked/>{{t("仓库与验证快照","Repository and snapshots")}}</h2>
      <button :disabled="busy" @click="perform(load)">{{t("刷新","Refresh")}}</button>
    </div>
    <p v-if="error" role="alert">
      {{reasons[error] ? t(...reasons[error]) : t("操作未完成，请刷新重试。","Refresh and retry.")}}
      <small>{{rid}}</small>
    </p>
    <template v-if="view">
      <p v-if="view.binding"><span class="tag">{{t("只读","Read only")}}</span>
        {{view.binding.platform==="GITEE"?"Gitee":"GitHub"}} · {{view.binding.repository}} · v{{view.binding.version}} · {{view.binding.default_branch}}</p>
      <p v-else>{{t("尚未绑定","Unbound")}} {{view.target_platform}} {{view.target}}</p>
      <p v-if="view.binding?.pushes">
        {{t("推送人已核验","Verified pushes")}} {{view.binding.pushes.verified}} ·
        {{t("身份未知","Unverified")}} {{view.binding.pushes.unknown}}
        <small>{{t("仅记录活动，不计分。","Activity only. No grading.")}}</small>
      </p>
      <template v-if="view.target">
        <div class="actions">
          <ElButton v-if="!view.binding" type="primary" :loading="busy" @click="perform(bind)">
            {{t("验证并绑定","Verify and bind")}}
          </ElButton>
          <template v-else-if="removing">
            {{t("停止新取件，保留已有快照。","Stop new captures and retain snapshots.")}}
            <ElButton @click="perform(unbind)">{{t("确认解绑","Confirm unbind")}}</ElButton>
            <button @click="removing=false">{{t("取消","Cancel")}}</button>
          </template>
          <template v-else>
            <ElButton :disabled="busy || pending" @click="perform(readRefs)">{{t("读取分支","Load branches")}}</ElButton>
            <button :disabled="busy" @click="removing=true">{{t("解除绑定","Unbind")}}</button>
          </template>
        </div>
        <div v-if="heads && !removing" class="sub">
          <label>{{t("选择分支","Branch")}}
            <select v-model="branch" :disabled="busy">
              <option v-for="name in Object.keys(heads.heads)" :key="name">{{name}}</option>
            </select>
          </label>
          <p>SHA <code>{{heads.heads[branch]}}</code></p>
          <ElButton type="primary" :loading="busy" :disabled="pending" @click="perform(capture)">
            {{t("确认此版本并取件","Capture this version")}}
          </ElButton>
        </div>
      </template>
      <p>{{t("仅验证快照，不送审或改变任务进度。","Verification only. No submission or task changes.")}}</p>
      <div v-for="job in view.jobs" :key="job.job_id" class="sub" aria-live="polite">
        <strong>#{{job.job_id}} · v{{job.binding_version}} · {{job.branch}}</strong>
        <span class="tag">{{job.status==="SUCCEEDED" ? t("已校验","Verified") :
          job.error_code ? t("未完成","Incomplete") : t("取件中","Capturing")}}</span>
        <p>SHA <code>{{job.sha}}</code></p>
        <template v-if="job.sha256">
          <p>SHA-256 <code>{{job.sha256}}</code></p>
          <a :href="base+'/snapshots/'+job.job_id+'/download'" download>
            {{t("下载快照","Download ZIP")}} · {{job.size_bytes}} B
          </a>
        </template>
        <p v-if="job.error_code">{{reasons[job.error_code] ? t(...reasons[job.error_code]) : job.error_code}}</p>
      </div>
    </template>
  </section>
</template>

<style scoped>
.repository {overflow-wrap:anywhere}
.title,.actions {flex-wrap:wrap;gap:10px}
.title h2 {margin:0}
.tag {margin-inline:6px}
select {max-width:100%}
code {user-select:all}
a {color:var(--brand)}
</style>

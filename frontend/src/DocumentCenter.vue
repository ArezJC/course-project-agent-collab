<script setup lang="ts">
import { computed,ref,onMounted,onBeforeUnmount } from "vue"
import { Download } from "@element-plus/icons-vue"
import * as api from "./api"
import { t,language } from "./ui"

const props=defineProps<{pid:number,initial?:number}>()
const emit=defineEmits<{expired:[],denied:[]}>()
const path="/api/projects/"+props.pid
const docs=ref<api.Publication[]>([]),doc=ref<api.Publication & {markdown:string}>()
const kind=ref(""),scope=ref(""),error=ref(""),rid=ref(""),busy=ref(false)
const next=api.latestOnly()
const filtered=computed(()=>docs.value.filter(d=>(!kind.value || d.kind===kind.value) &&
  (!scope.value || (scope.value==="current")===d.is_current)))
function name(k:api.Publication["kind"]){
  return {SRS:t("需求规格","Requirements"),ARCHITECTURE:t("架构设计","Architecture"),WBS:"WBS",
    REVIEW:t("审查报告","Review"),ACCEPTANCE:t("验收报告","Acceptance"),WEEKLY:t("项目周报","Weekly brief")}[k]
}
function fail(e:unknown){
  if(e instanceof api.ApiError){
    if(e.status===401) emit("expired")
    if([403,404].includes(e.status)){
      docs.value=[]
      doc.value=undefined
      emit("denied")
    }
  }
  error.value=e instanceof api.ApiError && e.status===409?"evidence":"failed"
  rid.value=api.requestId(e)
}
async function select(item?:api.Publication){
  const fresh=next()
  error.value=""
  doc.value=undefined
  busy.value=!!item
  if(!item) return
  try{
    const value=await api.request(path+"/documents/"+item.id,api.selectedDocument(item))
    if(fresh()) doc.value=value
  }catch(e){if(fresh()) fail(e)}
  finally{if(fresh()) busy.value=false}
}
async function load(){
  const fresh=next()
  busy.value=true
  try{
    const result=await api.request(path+"/documents",api.publications)
    if(!fresh()) return
    docs.value=result
    const item=props.initial?result.find(d=>d.id===props.initial):result[0]
    if(props.initial && !item) throw new api.ApiError(404,"NOT_FOUND")
    await select(item)
  }catch(e){if(fresh()) fail(e)}
  finally{if(fresh()) busy.value=false}
}
async function download(item:api.Publication,original=false,format:"md"|"docx"="md"){
  const fresh=next()
  error.value=""
  busy.value=true
  try{
    const url=original?"/artifacts/"+item.submission_id:"/documents/"+item.id+"/download?format="+format
    const response=await fetch(path+url,{credentials:"same-origin",redirect:"error",signal:AbortSignal.timeout(35000)})
    if(!response.ok) throw new api.ApiError(response.status,"DOWNLOAD",response.headers.get("X-Request-ID")??"")
    const file=await response.blob()
    if(!fresh()) return
    const link=document.createElement("a")
    link.href=URL.createObjectURL(file)
    link.download=response.headers.get("Content-Disposition")?.match(/filename="([\w.-]+)"/)?.[1]??"document."+format
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),1000)
  }catch(e){if(fresh()) fail(e)}
  finally{if(fresh()) busy.value=false}
}
onMounted(load)
onBeforeUnmount(()=>next())
</script>
<template>
  <div class="filters">
    <select v-model="kind" :aria-label="t('文档类型','Type')" @change="select(filtered[0])">
      <option value="">{{t("全部文档","All documents")}}</option>
      <option v-for="k in api.kinds" :value="k" :key="k">{{name(k)}}</option>
    </select>
    <select v-model="scope" :aria-label="t('版本范围','Versions')" @change="select(filtered[0])">
      <option value="">{{t("所有版本","All versions")}}</option>
      <option value="current">{{t("当前版","Current")}}</option>
      <option value="past">{{t("历史版","History")}}</option>
    </select>
    <small v-if="busy" role="status">{{t("读取中…","Loading…")}}</small>
  </div>
  <p v-if="error" role="alert">
    {{error==="evidence"?t("证据不可核验，请核对原件。","Evidence could not be verified."):
      t("读取失败，请稍后重试。","Unable to read. Try again.")}} <small>{{rid}}</small>
    <button v-if="!doc" @click="load">{{t("重试","Retry")}}</button>
  </p>
  <p v-else-if="!busy && !filtered.length">{{t("暂无匹配的正式文档","No matching publications")}}</p>
  <div class="reader">
    <div class="files">
      <button v-for="d in filtered" :key="d.id" :class="{active:doc?.id===d.id}" @click="select(d)">
        {{d.task_id}} {{name(d.kind)}} · v{{d.version}}
        <small>{{d.is_current?t("当前版","Current"):t("历史版","History")}} · {{new Date(d.created_at).toLocaleDateString(language)}}</small>
      </button>
    </div>
    <article v-if="doc">
      <h3>{{doc.task_id}} {{name(doc.kind)}} · v{{doc.version}}</h3>
      <div class="filters">
        <button class="active" :disabled="busy" @click="download(doc)"><Download/>{{t("下载 Markdown","Download Markdown")}}</button>
        <button v-if="doc.word_available" :disabled="busy" @click="download(doc,false,'docx')">
          <Download/>{{t("下载 Word","Download Word")}}
        </button>
        <button v-if="doc.submission_id" :disabled="busy" @click="download(doc,true)">
          <Download/>{{t("原始证据","Evidence")}} #{{doc.submission_id}}
        </button>
      </div>
      <pre>{{doc.markdown}}</pre>
      <p class="meta">{{new Date(doc.created_at).toLocaleString(language)}} · {{t("来源","Source")}} {{doc.source_ref}}
        · SRS v{{doc.requirement_version}} <template v-if="doc.plan_version"> · WBS v{{doc.plan_version}}</template>
        · {{doc.issuer_id?t("签发人","Issued by")+" #"+doc.issuer_id:t("本地审查规则","Local review rules")}}</p>
    </article>
  </div>
</template>
<style scoped>
.filters{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:12px 0}
.reader{display:grid;grid-template-columns:minmax(170px,26%) minmax(0,1fr);gap:20px}
.files{display:flex;flex-direction:column;gap:4px;max-height:32rem;overflow:auto}
.files button{display:grid;justify-content:start;gap:4px;text-align:left;padding:10px}
small,.meta{font-size:14px;color:var(--muted);font-weight:400}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;background:var(--soft);border:1px solid var(--line);
  padding:16px;border-radius:8px;max-height:32rem;overflow:auto}
@media(max-width:760px){.reader{grid-template-columns:minmax(0,1fr)}.files{max-height:12rem}}
</style>

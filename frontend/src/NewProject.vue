<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from "vue"
import { ElButton } from "element-plus"
import { ApiError, createCommand, request, requestId, result, list, type Course } from "./api"
import { t } from "./ui"

const props=defineProps<{courses:Course[],selected:number,csrf:string}>()
const emit=defineEmits<{created:[pid:number,cid:number],cancel:[],expired:[],denied:[id:string]}>()
const course=ref(props.selected),title=ref(""),requirements=ref("")
const command=createCommand(),busy=ref(false),error=ref(""),rid=ref("")
let uncertainBody=""
const dirty=computed(()=>!!(title.value||requirements.value))
const size=computed(()=>Array.from(requirements.value).length)
const valid=computed(()=>!!title.value.trim() && Array.from(title.value.trim()).length<=160 && size.value<=12000)
const matches=ref<number[]>([])
function leave(){
  return !busy.value && (!dirty.value || confirm(t("放弃未保存的项目内容？","Discard unsaved changes?")))
}
defineExpose({leave})
function warn(e:BeforeUnloadEvent) { if(dirty.value) e.preventDefault() }
onMounted(()=>window.addEventListener("beforeunload",warn))
onUnmounted(()=>window.removeEventListener("beforeunload",warn))

async function save(){
  if(busy.value || !valid.value) return
  const body={course_id:course.value,title:title.value.trim(),initial_requirement:requirements.value}
  if(uncertainBody && uncertainBody!==JSON.stringify(body) &&
    !confirm(t("上一次创建结果未知。确定以修改后的内容另行立项？","Previous result unknown. Create a separate project with these changes?"))) return
  busy.value=true
  error.value=""
  matches.value=[]
  const data=command(body,props.csrf)
  try{
    const saved=await request("/api/projects",result,data)
    emit("created",saved.id,course.value)
  }catch(e){
    if(e instanceof ApiError && e.status===401) return emit("expired")
    rid.value=requestId(e)
    if(e instanceof ApiError && [403,404].includes(e.status)) return emit("denied",rid.value)
    if(e instanceof ApiError && e.status<500) {
      error.value=e.status===409?"conflict":"invalid"
    } else {
      uncertainBody=JSON.stringify(body)
      error.value="unknown"
      try {
        const rows=await request("/api/projects?course_id="+course.value,list)
        matches.value=rows.filter(p=>p.title===data.body.title).map(p=>p.id)
      } catch(check) {
        if(check instanceof ApiError && check.status===401) emit("expired")
        else {
          error.value="offline"
          rid.value=requestId(check) || rid.value
        }
      }
    }
  }finally{busy.value=false}
}
</script>
<template>
  <div class="title"><h1>{{t("创建项目","Create project")}}</h1></div>
  <div class="columns">
    <form class="card create" @submit.prevent="save">
      <label for="course">{{t("所属课程","Course")}}</label>
      <select id="course" v-model="course" :disabled="busy">
        <option v-for="c in courses.filter(c=>c.can_create)" :key="c.id" :value="c.id">{{c.name}} · {{c.term}}</option>
      </select>
      <label for="title">{{t("项目名称","Project name")}}</label>
      <input id="title" required v-model="title" :disabled="busy" :placeholder="t('输入 1–160 个字符','1–160 characters')">
      <label for="requirement">{{t("初始需求（选填）","Initial requirements (optional)")}}</label>
      <textarea id="requirement" v-model="requirements" :disabled="busy" rows="7" :placeholder="t('描述使用者、目标和需要解决的问题','Describe the users, goals and problem')"></textarea>
      <small>{{size}} / 12000</small>
      <p v-if="dirty&&!valid" role="alert">{{t("项目名需为 1–160 个字符，需求最多 12000 个字符。","Use 1–160 characters for the name and up to 12000 for requirements.")}}</p>
      <div v-if="error" role="alert">
        {{error==="conflict"?t("请求内容冲突，请返回大厅核对。","Request conflict. Check your projects."):
          error==="invalid"?t("请检查输入内容。","Check the form."):
          error==="offline"?t("无法核对创建结果，请保持内容不变后重试。","Unable to verify. Retry without changing the form."):
          t("创建结果待确认，已核对同名项目。可保持原内容重试。","Creation unconfirmed. Checked matching projects. Retry unchanged.")}}
        <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
        <button type="button" v-for="pid in matches" :key="pid" @click="leave() && $emit('created',pid,course)">{{t("查看同名项目","View matching project")}} #{{pid}}</button>
      </div>
      <div class="actions">
        <ElButton :disabled="busy" @click="$emit('cancel')">{{t("取消","Cancel")}}</ElButton>
        <ElButton native-type="submit" type="primary" :disabled="!valid" :loading="busy">{{t("创建项目","Create project")}}</ElButton>
      </div>
    </form>
    <aside class="card note">
      <div class="campus" aria-hidden="true"></div>
      <h2>{{t("创建后","After creation")}}</h2>
      <p>{{t("你将成为项目组长。","You become the project leader.")}}</p>
      <p>{{t("项目将进入需求分析阶段。","The project starts in the requirements stage.")}}</p>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, nextTick, defineAsyncComponent } from "vue"
import { Sunny, Moon, HomeFilled, School, SwitchButton, Monitor, FolderOpened, DataAnalysis, ArrowRight } from "@element-plus/icons-vue"
import * as api from "./api"
import { language, theme, t, label } from "./ui"
import { destination, type Tab } from "./admin/contracts"
import Login from "./Login.vue"
import Lobby from "./Lobby.vue"
import NewProject from "./NewProject.vue"
import Overview from "./Overview.vue"

const AdminWorkspace=defineAsyncComponent(()=>import("./admin/Workspace.vue"))
const tab=ref<Tab>("users"),sessionGeneration=ref(0)
const overview=ref<InstanceType<typeof Overview>>()
const user=ref<api.Session>(),demo=ref(false),loading=ref(true),error=ref("")
const courses=ref<api.Course[]>([]),projects=ref<api.Project[]>([])
const detail=ref<Awaited<ReturnType<typeof api.projectDetail>>>()
const selected=ref(0),create=ref(false),form=ref<InstanceType<typeof NewProject>>()
const course=computed(()=>courses.value.find(c=>c.id===selected.value))
const next=api.latestOnly()
const rid=ref("")
const signingOut=ref(false)
// 只广播会话发生变化，不在标签页间传输账号、令牌或项目内容。
const sessionChanges=new BroadcastChannel("cpac-session")
sessionChanges.onmessage=()=>{
  path(0)
  restore()
}
const page=computed(()=>create.value?t("课程选题","Course topics"):detail.value?t("项目概览","Overview"):"")
const home=computed(()=>user.value?.user.role==="ADMIN"?t("平台管理","Administration"):t("课程与项目","Courses & projects"))

function clear(){
  next()
  user.value=undefined
  tab.value="users"
  courses.value=[]
  selected.value=0
  projects.value=[]
  detail.value=undefined
  create.value=false
  error.value=""
  rid.value=""
  signingOut.value=false
  loading.value=false
}
function route(){
  const m=location.hash.match(/^#project\/(\d+)$/)
  return m?Number(m[1]):0
}
function path(pid:number){
  history.replaceState(null,"",pid?"#project/"+pid:location.pathname)
}
async function open(pid=0,cid=selected.value,revalidate=false){
  if(signingOut.value || !user.value) return
  const target=destination(user.value.user.role,location.hash)
  if(target.tab){
    next()
    tab.value=target.tab
    history.replaceState(null,"","#admin/"+target.tab)
    loading.value=false
    error.value=""
    return
  }
  if(target.denied){
    next()
    detail.value=undefined
    create.value=false
    path(0)
    loading.value=false
    denied("")
    return
  }
  const fresh=next()
  // 恢复焦点时保留同一问题下尚未发送的回答。版本或身份变化后重新挂载。
  const keep=revalidate && detail.value?.id===pid
  loading.value=!keep
  create.value=false
  error.value=""
  projects.value=[]
  if(!keep) detail.value=undefined
  path(pid)
  try {
    const options=await api.request("/api/courses",api.courses)
    if(!fresh()) return
    courses.value=options
    selected.value=options.find(c=>c.id===cid)?.id ?? options[0]?.id ?? 0
    if(pid){
      const data=await api.projectDetail(pid)
      if(!fresh()) return
      selected.value=data.course_id
      detail.value=data
    }else if(selected.value){
      const rows=await api.request("/api/projects?course_id="+selected.value,api.list)
      if(fresh()) projects.value=rows
    }
  } catch(e) {
    if(!fresh()) return
    if(e instanceof api.ApiError && e.status===401) return clear()
    rid.value=api.requestId(e)
    if(e instanceof api.ApiError && [403,404].includes(e.status)){
      detail.value=undefined
      path(0)
      error.value="denied"
    } else if(!keep) error.value="network"
  } finally {
    if(fresh()) loading.value=false
  }
}
function signed(session:api.Session,notify=false){
  if(notify) sessionChanges.postMessage("changed")
  sessionGeneration.value++
  user.value=session
  open(route())
}
async function restore(){
  clear()
  const fresh=next()
  loading.value=true
  try {
    const config=await api.request("/api/auth/config",api.config)
    if(!fresh()) return
    demo.value=config.demo
    const session=await api.request("/api/auth/me",api.session)
    if(fresh()) signed(session)
  }catch(e){
    if(!fresh()) return
    clear()
    rid.value=api.requestId(e)
    if(!(e instanceof api.ApiError && e.status===401)) error.value="network"
  }
}
function back(){
  if(user.value?.user.role==="ADMIN") path(0)
  if(!form.value || form.value.leave()) open()
}
async function logout(){
  if(signingOut.value || !user.value || (form.value && !form.value.leave())) return
  signingOut.value=true
  const fresh=next()
  const csrf=user.value.csrf_token
  try{
    await api.request("/api/auth/logout",api.empty,{csrf})
  }catch(e){
    if(!fresh()) return
    if(e instanceof api.ApiError && e.message==="CSRF_FAILED"){
      path(0)
      return restore()
    }
    if(!(e instanceof api.ApiError && e.status===401)){
      signingOut.value=false
      loading.value=false
      rid.value=api.requestId(e)
      error.value="logout"
      return
    }
  }
  if(fresh()){
    path(0)
    clear()
    sessionChanges.postMessage("changed")
  }
}
function denied(id:string){ create.value=false; rid.value=id; error.value="denied" }
function navigate(){
  if(!user.value) return
  if(form.value && !form.value.leave()){path(0);return}
  open(route())
}
// 另一标签页可能更换了同源 Cookie。恢复焦点时先核对会话，再保留当前表单。
async function verifySession(){
  if(signingOut.value) return
  // 被切走时仍在加载的请求不能继续向恢复后的页面写入。
  if(loading.value) return restore()
  const previous=user.value
  if(!previous) return
  try {
    const current=await api.request("/api/auth/me",api.session)
    if(previous!==user.value || signingOut.value) return
    if(current.csrf_token===previous.csrf_token && current.user.role===previous.user.role &&
       current.user.can_create_course===previous.user.can_create_course){
      if(detail.value) await open(detail.value.id,selected.value,true)
      return
    }
    clear()
    path(0)
    signed(current)
  } catch(e) {
    if(previous===user.value && e instanceof api.ApiError && e.status===401) clear()
    // 离线时保留草稿，写操作仍由服务端复核权限。
  }
}
onMounted(()=>{
  restore()
  window.addEventListener("hashchange",navigate)
  window.addEventListener("focus",verifySession)
  window.addEventListener("pageshow",verifySession)
})
onBeforeUnmount(()=>{
  sessionChanges.close()
  window.removeEventListener("hashchange",navigate)
  window.removeEventListener("focus",verifySession)
  window.removeEventListener("pageshow",verifySession)
})
async function start(){
  create.value=true
  await nextTick()
  document.getElementById("title")?.focus()
}
</script>
<template>
  <a class="skip" v-if="user" href="#content" @click.prevent="($refs.main as HTMLElement).focus()">{{t("跳至正文","Skip to content")}}</a>
  <header :class="{floating:!user}">
    <nav v-if="user">
      <button @click="back"><HomeFilled/>{{home}}</button>
      <template v-if="page"><ArrowRight/>{{page}}</template>
    </nav>
    <button class="square" :title="t('切换主题','Toggle theme')" @click="theme=theme==='light'?'dark':'light'">
      <Sunny v-if="theme==='light'"/><Moon v-else/>
    </button>
    <select v-model="language" :aria-label="t('语言','Language')"><option value="zh-CN">简体中文</option><option value="en">English</option></select>
    <button class="mobile" v-if="user" :title="t('退出登录','Sign out')" @click="logout"><SwitchButton/></button>
  </header>
  <template v-if="!user">
    <div v-if="error" class="empty" role="alert">
      <button @click="restore">{{t("连接失败，重试","Connection failed. Retry")}}</button>
      <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
    </div>
    <Login v-else-if="!loading" :demo="demo" @signed="signed($event,true)"/>
    <div v-else class="empty" role="status">{{t("加载中…","Loading…")}}</div>
  </template>
  <template v-else>
    <aside class="sidebar">
      <div class="brand"><i/><span>{{t("课研协作","Course Studio")}}</span></div>
      <button @click="back" :title="home" :class="{active:!detail}"><School/><span>{{home}}</span></button>
      <button v-if="detail" class="active" :title="page" @click="open(detail.id)"><Monitor/><span>{{page}}</span></button>
      <template v-if="detail && user.demo">
        <button :title="t('督导与统计','Progress')" @click="overview?.show(0)"><DataAnalysis/><span>{{t("督导与统计","Progress")}}</span></button>
        <button :title="t('文档中心','Documents')" @click="overview?.show(3)"><FolderOpened/><span>{{t("文档中心","Documents")}}</span></button>
      </template>
      <div class="profile">
        <b class="avatar">{{user.user.display_name.slice(0,1)}}</b>
        <div>{{user.user.display_name}}<small>{{label(detail?.project_role ?? user.user.role)}}</small></div>
      </div>
      <button @click="logout" :title="t('退出登录','Sign out')"><SwitchButton/><span>{{t("退出登录","Sign out")}}</span></button>
    </aside>
    <main class="workspace" ref="main" id="content" tabindex="-1">
      <div class="compact-identity">
        <b>{{user.user.display_name}}</b>
        <span>{{label(detail?.project_role ?? user.user.role)}}</span>
        <span v-if="detail && course">{{course.name}} · {{course.term}}</span>
      </div>
      <p v-if="error==='logout'" role="alert">{{t("退出未确认，请重试。","Sign-out not confirmed. Retry.")}}
        <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
      </p>
      <p v-if="loading" role="status">{{t("加载中…","Loading…")}}</p>
      <div v-else-if="error && error!=='logout'" class="card" role="alert">
        {{error==="denied"?t("资源不可用或权限已变化。","Unavailable or access changed."):t("无法读取数据。","Unable to load.")}}
        <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
        <button @click="open(route())">{{error==="denied"?home:t("重试","Retry")}}</button>
      </div>
      <AdminWorkspace v-else-if="user.user.role==='ADMIN'" :key="sessionGeneration" :tab="tab" :csrf="user.csrf_token"
        @expired="clear"/>
      <NewProject v-else-if="create" ref="form" :course="course!" :teacher="user.user.role==='TEACHER'" :csrf="user.csrf_token"
        @cancel="back" @created="open" @expired="clear" @denied="denied"/>
      <Overview ref="overview" v-else-if="detail" :demo="user.demo" :uid="user.user.id" :project="detail" :csrf="user.csrf_token"
        @refresh="open(detail.id,selected,true)" @expired="clear"/>
      <Lobby v-else :session="user" @expired="clear" :courses="courses" :course="course" :projects="projects" :role="user.user.role"
        @select="open(0,$event)" @open="open" @create="start"/>
    </main>
  </template>
</template>

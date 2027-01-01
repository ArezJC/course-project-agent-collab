<script setup lang="ts">
import { computed,ref,reactive,onActivated,nextTick } from "vue"
import { Plus,Search,User,Refresh,Key,UserFilled } from "@element-plus/icons-vue"
import { t } from "../ui"
import { request,ApiError } from "../api"
import { command,page,person,query,type Person,type Filter,type OrgKind } from "./contracts"
import { useTask,emptyTree,fetchTree } from "./shared"
import Feedback from "./Feedback.vue"

const props=defineProps<{access?:boolean}>()
const {state,run,csrf}=useTask()
let post=command()
const tree=ref(emptyTree()),rows=ref<Person[]>([]),cursor=ref<number|null>(null)
const filter=reactive({username:"",display_name:"",role:"",active:"",org:""})
let applied:Filter={}
const selected=ref<Person>(),creating=ref(false),editor=ref<HTMLElement>()
const form=reactive({username:"",display_name:"",role:"STUDENT" as Person["role"],org:0,can_create_course:false,reason:""})
const kind=computed<OrgKind>(()=>form.role==="TEACHER"?"colleges":"classes")
const options=computed(()=>tree.value[kind.value].filter(o=>o.active))
const role=(r:string)=>r==="TEACHER"?t("教师","Teacher"):t("学生","Student")
function orgTitle(k:OrgKind,id:number|null):string{
  const item=tree.value[k].find(o=>o.id===id)
  if(!item)return id?"#"+id:t("未分配","Unassigned")
  const prefix=item.major_id?orgTitle("majors",item.major_id)+" / ":item.college_id?orgTitle("colleges",item.college_id)+" / ":""
  return prefix+item.name+" · "+item.code
}
const belonging=(p:Person)=>p.role==="TEACHER"?orgTitle("colleges",p.college_id):orgTitle("classes",p.class_id)
const grant=(enabled:boolean)=>enabled?t("可建课","Can create courses"):t("无建课权","Cannot create courses")
const changed=computed(()=>!selected.value || form.role!==selected.value.role ||
  form.org!==(selected.value.college_id??selected.value.class_id??0) ||
  (props.access?form.can_create_course!==selected.value.can_create_course:form.display_name!==selected.value.display_name))
async function list(more=false){
  const data=await request(query("users",{...applied,limit:20,cursor:more?cursor.value:null}),page(person))
  rows.value=more?[...rows.value,...data.items]:data.items
  cursor.value=data.next_cursor
}
function close(){selected.value=undefined;creating.value=false}
function set(person?:Person){
  creating.value=!person
  selected.value=person
  Object.assign(form,{username:person?.username??"",display_name:person?.display_name??"",
    role:person?.role??"STUDENT",org:person?.college_id??person?.class_id??0,
    can_create_course:person?.can_create_course??false,reason:""})
}
async function open(id:number){
  const data=await request(query("users/"+id+(props.access?"/access":"")),person)
  if(data.id!==id)throw new ApiError(502,"INVALID_RESPONSE")
  set(data)
}
function edit(id?:number){
  run(async()=>{
    if(id)await open(id)
    else set()
    await nextTick()
    editor.value?.focus()
  })
}
function search(reset=false){
  if(reset)Object.assign(filter,{username:"",display_name:"",role:"",active:"",org:""})
  const [field,id]=filter.org.split("/")
  const {org,...fields}=filter
  applied={...fields,...(field?{[field]:id}:{})}
  close()
  rows.value=[]
  cursor.value=null
  run(()=>list())
}
function refresh(){
  const uid=selected.value?.id
  close()
  run(async()=>{tree.value=await fetchTree();await list();if(uid)await open(uid)})
}
function save(active?:boolean){
  if(state.busy || state.conflict)return
  const old=selected.value
  if(active===false && !confirm(t("禁用将撤销全部会话并阻止在途结果交付。确认禁用 ","Disabling revokes all sessions and stops pending delivery. Disable ")+form.username+"?"))return
  if(props.access && !confirm(t("确认应用上述权限变更？身份或建课权变化后须重新登录。","Apply the changes? Changes to role or course creation require signing in again.")))return
  const assignment=form.role==="TEACHER"?{college_id:form.org}:{class_id:form.org}
  const path=old?"users/"+old.id+(props.access?"/access":""):"users"
  run(async()=>{
    const write=!old?post(path,{username:form.username,display_name:form.display_name,role:form.role,...assignment},csrf):
      props.access?{method:"PUT" as const,csrf,etag:old.resource_etag,body:{role:form.role,can_create_course:form.can_create_course,reason:form.reason,...assignment}}:
      {method:"PATCH" as const,csrf,etag:old.resource_etag,body:active===undefined?{display_name:form.display_name,...assignment}:{active}}
    const result=await request(query(path),person,write)
    if(old && result.id!==old.id)throw new ApiError(502,"INVALID_RESPONSE")
    post=command()
    state.saved=true
    close()
    await open(result.id)
    await list()
  })
}
onActivated(()=>run(async()=>{tree.value=await fetchTree();await list()}))
</script>
<template>
  <fieldset class="stack" :disabled="state.busy">
    <div class="bar">
      <h2><Key v-if="access"/><User v-else/>{{access?t("角色与权限","Roles & permissions"):t("师生账号","Staff & students")}}</h2>
      <div class="group"><button class="outline" @click="refresh"><Refresh/>{{t("刷新","Refresh")}}</button>
        <button v-if="!access" class="solid" @click="edit()"><Plus/>{{t("新增账号","New account")}}</button></div>
    </div>
    <form class="box filters" @submit.prevent="search()">
      <label>{{t("登录名","Username")}}<input v-model.trim="filter.username" type="search"></label>
      <label>{{t("姓名","Name")}}<input v-model.trim="filter.display_name" type="search"></label>
      <label>{{t("角色","Role")}}<select v-model="filter.role" @change="filter.org=''">
        <option value="">{{t("全部角色","All roles")}}</option>
        <option v-for="r in ['TEACHER','STUDENT']" :key="r" :value="r">{{role(r)}}</option>
      </select></label>
      <label>{{t("归属","Affiliation")}}<select v-model="filter.org">
        <option value="">{{t("全部归属","All")}}</option>
        <optgroup v-if="filter.role!=='STUDENT'" :label="t('学院','Colleges')">
          <option v-for="o in tree.colleges" :key="o.id" :value="'college_id/'+o.id">{{orgTitle("colleges",o.id)}}</option>
        </optgroup>
        <optgroup v-if="filter.role!=='TEACHER'" :label="t('班级','Classes')">
          <option v-for="o in tree.classes" :key="o.id" :value="'class_id/'+o.id">{{orgTitle("classes",o.id)}}</option>
        </optgroup>
      </select></label>
      <label>{{t("状态","Status")}}<select v-model="filter.active">
        <option value="">{{t("全部状态","Any")}}</option><option value="true">{{t("启用","Active")}}</option><option value="false">{{t("禁用","Disabled")}}</option>
      </select></label>
      <div class="group"><button class="solid"><Search/>{{t("查询","Find")}}</button><button type="button" @click="search(true)">{{t("重置","Reset")}}</button></div>
    </form>
    <Feedback :state="state" @refresh="refresh"/>
    <div :class="selected || creating?'split':''">
      <section class="box stack">
        <div class="bar"><h3>{{t("账号列表","Accounts")}} <span class="pill">{{rows.length}}{{cursor?"+":""}}</span></h3>
          <small>{{t("仅显示正式师生账号","Staff and student accounts only")}}</small></div>
        <table v-if="rows.length"><thead><tr><th>{{t("姓名 / 登录名","Name / username")}}</th><th>{{t("角色","Role")}}</th>
          <th>{{t("归属","Affiliation")}}</th><th>{{access?t("建课权","Create courses"):t("凭据","Credentials")}}</th>
          <th>{{t("状态","Status")}}</th><th>{{t("操作","Action")}}</th></tr></thead>
          <tbody><tr v-for="p in rows" :key="p.id" :data-selected="p.id===selected?.id">
            <td :data-label="t('账号','Account')"><div><b>{{p.display_name}}</b><small>{{p.username}}</small></div></td>
            <td :data-label="t('角色','Role')">{{role(p.role)}}</td>
            <td :data-label="t('归属','Affiliation')">{{belonging(p)}}</td>
            <td :data-label="access?t('建课权','Create'):t('凭据','Credentials')">{{access?(p.can_create_course?t("允许","Yes"):t("无","No")):p.credential_ready?t("就绪","Ready"):t("未初始化","Not set")}}</td>
            <td :data-label="t('状态','Status')"><span><span class="pill" :class="{ok:p.active}">{{p.active?t("启用","Active"):t("禁用","Disabled")}}</span></span></td>
            <td :data-label="t('操作','Action')"><button @click="edit(p.id)">{{access?t("授权","Manage"):t("编辑","Edit")}}</button></td>
          </tr></tbody>
        </table>
        <div v-else-if="!state.busy && !state.error" class="blank"><UserFilled/>
          <b>{{t("暂无匹配的师生账号","No matching accounts")}}</b>
          <span>{{t("调整筛选条件，或先在基础资料中建立学院与班级。","Adjust filters or add colleges and classes in Directory.")}}</span>
          <a href="#admin/directory">{{t("管理基础资料","Open directory")}}</a>
        </div>
        <button v-if="cursor" @click="run(()=>list(true))">{{t("加载更多","Load more")}}</button>
      </section>
      <form v-if="selected || creating" class="box stack" @submit.prevent="save()" ref="editor" tabindex="-1">
        <div class="bar"><h3>{{creating?t("新增账号","New account"):access?t("变更预览","Access preview"):t("编辑账号","Edit account")}}</h3>
          <button type="button" @click="close">{{t("关闭","Close")}}</button></div>
        <div v-if="selected" class="inset"><b>{{selected.display_name}}</b> · {{selected.username}}<small>#{{selected.id}} · v{{selected.version}}</small>
          <p v-if="access">{{role(selected.role)}} · {{belonging(selected)}} · {{grant(selected.can_create_course)}}</p></div>
        <label v-if="creating">{{t("登录名","Username")}}<input required maxlength="80" pattern="[a-zA-Z0-9_.@\-]+" autocomplete="off" v-model.trim="form.username"></label>
        <label v-if="!access">{{t("姓名","Name")}}<input required maxlength="80" v-model.trim="form.display_name"></label>
        <label v-if="access || creating">{{t("平台角色","Platform role")}}<select v-model="form.role" @change="form.org=0;form.can_create_course=false">
          <option value="STUDENT">{{role("STUDENT")}}</option><option value="TEACHER">{{role("TEACHER")}}</option>
        </select></label>
        <label>{{kind==="colleges"?t("所属学院","College"):t("所属班级","Class")}}<select v-model="form.org" required>
          <option disabled :value="0">{{t("请选择","Select")}}</option>
          <option v-for="o in options" :key="o.id" :value="o.id">{{orgTitle(kind,o.id)}}</option>
        </select></label>
        <a v-if="!options.length" href="#admin/directory">{{t("请先添加有效归属","Add an active affiliation first")}}</a>
        <template v-if="access">
          <label v-if="form.role==='TEACHER'" class="check"><input type="checkbox" v-model="form.can_create_course">{{t("允许创建课程","Allow course creation")}}</label>
          <div class="inset"><small>{{t("变更后","After change")}}</small>{{role(form.role)}} · {{orgTitle(kind,form.org)}} · {{grant(form.can_create_course)}}</div>
          <label>{{t("变更原因","Reason")}}<textarea required maxlength="300" v-model.trim="form.reason"/></label>
          <small>{{t("收回建课权不影响已有任课关系。","Revocation preserves existing teaching assignments.")}}</small>
        </template>
        <small v-if="creating || (!access && !selected?.credential_ready)" class="warn">{{t("账号初始禁用，须由部署负责人在本机初始化凭据后再启用。","Accounts start disabled. Initialize credentials locally before enabling.")}}</small>
        <button class="solid" :disabled="state.conflict || !changed || !options.some(o=>o.id===form.org) || !form.display_name || (access && !form.reason)">
          {{access?t("确认变更","Apply changes"):t("保存账号","Save account")}}</button>
        <button type="button" v-if="selected && !access" class="outline" :class="{danger:selected.active}"
          :disabled="!selected.credential_ready || state.conflict || changed" @click="save(!selected.active)">
          {{selected.active?t("禁用账号","Disable account"):t("启用账号","Enable account")}}</button>
      </form>
    </div>
  </fieldset>
</template>

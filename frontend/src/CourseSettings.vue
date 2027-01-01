<script setup lang="ts">
import { onMounted, ref } from "vue"
import { ElButton } from "element-plus"
import * as api from "./api"
import { t } from "./ui"

const props=defineProps<{session:api.Session,cid:number}>()
const emit=defineEmits<{expired:[],created:[id:number]}>()
const teacher=props.session.user.role==="TEACHER", csrf=props.session.csrf_token
const base="/api/courses/"+props.cid, me="/api/me/profile"
const policy=ref<api.Policy>(),profile=ref<api.Profile>(),people=ref<api.Enrollment[]>([])
const name=ref(""),term=ref(""),skills=ref(""),student=ref<number>(),busy=ref(false)
const error=ref(""),saved=ref(false)
const command=api.formCommand()
async function load(){
  if(!teacher){
    profile.value=await api.request(me,api.profile)
    skills.value=profile.value.skills.join(", ")
  }else if(props.cid){
    policy.value=await api.request(base+"/policy",api.policy)
    people.value=await api.request(base+"/enrollments",api.roster)
  }
}
async function perform(fn:()=>Promise<void>,write=true){
  if(busy.value) return
  busy.value=true
  error.value=""
  saved.value=false
  try {
    await fn()
    if(write){await load();saved.value=true}
  }catch(e){
    if(e instanceof api.ApiError && e.status===401) emit("expired")
    error.value=(e instanceof api.ApiError && e.status===412 ?
      t("资料版本已更新，请刷新后再修改。","Version changed. Refresh first.") :
      t("请检查权限、编号及填写内容。","Check access, ID and input.")) + " " + api.requestId(e)
  }finally{busy.value=false}
}
function put(url:string,etag:string,body:object){
  return api.request(url,api.empty,{csrf,body,method:"PUT",etag}).then(()=>{})
}
async function create(){
  const course=await api.request("/api/courses",api.result,command({name:name.value,term:term.value},csrf))
  emit("created",course.id)
}
async function enroll(uid:number,active:boolean,can_create:boolean,etag="*"){
  await put(base+"/enrollments/"+uid,etag,{active,can_create})
  student.value=undefined
}
function confirmRemoval(){return window.confirm(t("撤销选课会移除该生在本课程的所有小组身份，确认继续？","Remove this student from all groups in this course?"))}
onMounted(()=>perform(load,false))
</script>

<template>
  <details class="card controls">
    <summary>{{teacher?t("课程管理 · 名单与辅助策略","Course management · Roster and policy"):t("我的技能与周容量","Skills and weekly capacity")}}</summary>
    <p v-if="error" role="alert">{{error}} <button @click="perform(load,false)">{{t("刷新","Refresh")}}</button></p>
    <p v-if="saved" role="status">{{t("已保存","Saved")}}</p>
    <fieldset :disabled="busy">
      <form v-if="profile" @submit.prevent="perform(()=>put(me,profile!.resource_etag,{
          weekly_hours:profile!.weekly_hours,skills:skills.split(/[,，]/).map(x=>x.trim()).filter(Boolean)}))">
        <label>{{t("技能，用逗号分隔","Skills, comma separated")}}<input v-model="skills" placeholder="SQL, Python, Vue, QA"></label>
        <label>{{t("每周可用小时","Hours per week")}}<input type="number" required min="0" max="168" v-model.number="profile.weekly_hours"></label>
        <ElButton native-type="submit" type="primary">{{t("保存画像","Save profile")}}</ElButton>
      </form>
      <template v-if="teacher">
        <form v-if="session.user.can_create_course" @submit.prevent="perform(create,false)">
          <label>{{t("课程名称","Course name")}}<input required maxlength="160" v-model.trim="name"></label>
          <label>{{t("学期","Term")}}<input required maxlength="40" v-model.trim="term"></label>
          <ElButton native-type="submit">{{t("创建课程","Create course")}}</ElButton>
        </form>
        <template v-if="policy">
          <form @submit.prevent="perform(()=>put(base+'/policy',policy!.resource_etag,{mode:policy!.mode}))">
            <label>{{t("开发辅助","Development assistance")}}
              <select v-model="policy.mode">
                <option value="OFF">{{t("关闭","Off")}}</option>
                <option value="SCAFFOLD_ONLY">{{t("仅脚手架","Scaffolds only")}}</option>
                <option value="FULL">{{t("完整参考","Full reference")}}</option>
              </select>
            </label>
            <ElButton native-type="submit" type="primary">{{t("保存策略","Save policy")}}</ElButton>
          </form>
          <form @submit.prevent="perform(()=>enroll(student!,true,false))">
            <label>{{t("学生编号","Student ID")}}<input required min="1" type="number" v-model.number="student"></label>
            <ElButton native-type="submit">{{t("加入课程","Enroll")}}</ElButton>
          </form>
          <div v-for="m in people" :key="m.user_id" class="entry">
            <strong>#{{m.user_id}} {{m.display_name}}</strong>
            <button v-if="m.active" @click="perform(()=>enroll(m.user_id,true,!m.can_create,m.resource_etag))">
              {{m.can_create?t("取消立项许可","Disable creation"):t("允许立项","Allow creation")}}
            </button>
            <button @click="(!m.active || confirmRemoval()) && perform(()=>enroll(m.user_id,!m.active,false,m.resource_etag))">
              {{m.active?t("撤销资格","Revoke enrollment"):t("恢复选课","Re-enroll")}}
            </button>
          </div>
        </template>
      </template>
    </fieldset>
  </details>
</template>
<style scoped>
summary{cursor:pointer;font-weight:600}
fieldset{border:0;padding:0;min-width:0}
form,.entry{display:flex;align-items:end;gap:12px;flex-wrap:wrap;margin-top:16px}
.entry{border-top:1px solid var(--line);align-items:center;padding-top:8px}
.entry strong{margin-right:auto}
label{display:grid;gap:6px;max-width:100%}
input{max-width:100%;min-width:0}
</style>

<script setup lang="ts">
import { computed, provide, ref, onMounted, onBeforeUnmount } from "vue"
import { User, Key, School, Cpu, DataLine, Tickets, Lock } from "@element-plus/icons-vue"
import { t } from "../ui"
import { session,request,ApiError } from "../api"
import { tabs,type Tab } from "./contracts"
import { context } from "./shared"
import Accounts from "./Accounts.vue"
import Directory from "./Directory.vue"
import Agents from "./Agents.vue"
import Monitor from "./Monitor.vue"
import Logs from "./Logs.vue"
import "./admin.css"

const props=defineProps<{tab:Tab,csrf:string}>()
const emit=defineEmits<{expired:[]}>()
const expired=()=>emit("expired")
provide(context,{csrf:props.csrf,expired})
const labels=computed(()=>[t("师生账号","Accounts"),t("角色与权限","Permissions"),t("基础资料","Directory"),
  t("智能体配置","Agents"),t("监控与用量","Monitoring"),t("日志与审计","Logs & audit")])
const icons=[User,Key,School,Cpu,DataLine,Tickets]
const panels={users:Accounts,access:Accounts,directory:Directory,agents:Agents,monitor:Monitor,logs:Logs}
const nav=ref<HTMLElement>()
function keyboard(event:KeyboardEvent){
  const i=tabs.indexOf(props.tab)
  const n=({ArrowRight:(i+1)%6,ArrowLeft:(i+5)%6,Home:0,End:5} as Record<string,number>)[event.key]
  if(typeof n!=="number")return
  event.preventDefault()
  nav.value?.querySelectorAll("a")[n].focus()
  location.hash="admin/"+tabs[n]
}
let timer:number,live=true
onMounted(()=>{
  timer=window.setInterval(async()=>{
    try{
      const s=await request("/api/auth/me",session)
      if(live && (s.user.role!=="ADMIN" || s.csrf_token!==props.csrf))expired()
    }catch(e){if(live && e instanceof ApiError && [401,403].includes(e.status))expired()}
  },30000)
})
onBeforeUnmount(()=>{live=false;clearInterval(timer)})
</script>
<template>
  <div class="admin">
    <div class="bar mast"><h1>{{t("系统管理","System administration")}}</h1>
      <span class="scope"><Lock/>{{t("管理员工作区","Admin workspace")}}</span></div>
    <div class="tabs" ref="nav" role="tablist" :aria-label="t('系统管理','Administration')" @keydown="keyboard">
      <a v-for="(key,i) in tabs" :key="key" :href="'#admin/'+key" role="tab" :id="'tab-'+key"
        aria-controls="admin-panel" :aria-selected="tab===key" :tabindex="tab===key?0:-1">
        <component :is="icons[i]"/>{{labels[i]}}
      </a>
    </div>
    <div role="tabpanel" id="admin-panel" :aria-labelledby="'tab-'+tab">
      <KeepAlive><component :is="panels[tab]" :key="tab" v-bind="tab==='access'?{access:true}:{}"/></KeepAlive>
    </div>
  </div>
</template>

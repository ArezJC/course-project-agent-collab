<script setup lang="ts">
import { ref,reactive,computed,onActivated } from "vue"
import { Tickets,Search } from "@element-plus/icons-vue"
import { request } from "../api"
import { t } from "../ui"
import { audit,fault,query,page,timeFilter,type Audit,type Fault,type Filter } from "./contracts"
import { useTask,when } from "./shared"
import Feedback from "./Feedback.vue"
import TimeRange from "./TimeRange.vue"

const {state,run}=useTask(),isAudit=ref(true)
const initial=()=>({request_id:"",from:"",to:"",action:"",result:"",actor_id:"",component:"",level:"",error_code:""})
const filter=reactive(initial())
const rows=ref<(Audit|Fault)[]>([]),cursor=ref<number|null>(null)
const results=computed(()=>({SUCCESS:t("成功","Success"),DENIED:t("拒绝","Denied"),FAILED:t("失败","Failed")}))
const modes=computed(()=>[t("操作审计","Operation audit"),t("系统故障","System faults")])
let applied:Filter={}
function load(more=false){
  run(async()=>{
    if(!more){
      rows.value=[]
      cursor.value=null
      const {request_id,from,to,actor_id,action,result,level,component,error_code}=filter
      applied={request_id,...timeFilter(from,to),...(isAudit.value?{actor_id,action,result}:{level,component,error_code})}
    }
    const params={...applied,cursor:cursor.value,limit:20}
    const result=isAudit.value?await request(query("audit-events",params),page(audit)):
      await request(query("logs",params),page(fault))
    rows.value=[...rows.value,...result.items]
    cursor.value=result.next_cursor
  })
}
function switchList(next:boolean,rid=""){
  isAudit.value=next
  Object.assign(filter,initial(),{request_id:rid})
  load()
}
onActivated(()=>load())
</script>
<template>
  <fieldset class="stack" :disabled="state.busy">
    <div class="bar"><h2><Tickets/>{{t("日志与审计","Logs & audit")}}</h2>
      <div class="group"><button v-for="(m,i) in modes" :key="i" :aria-pressed="isAudit===(i===0)"
        :class="isAudit===(i===0)?'solid':'outline'" @click="switchList(i===0,filter.request_id)">{{m}}</button></div>
    </div>
    <form class="box filters times" @submit.prevent="load()">
      <TimeRange v-model:from="filter.from" v-model:to="filter.to"/>
      <label>{{t("请求编号","Request ID")}}<input type="search" maxlength="32" v-model.trim="filter.request_id"></label>
      <template v-if="isAudit">
        <label>{{t("操作人编号","Actor ID")}}<input type="number" min="1" step="1" v-model="filter.actor_id"></label>
        <label>{{t("动作","Action")}}<input type="search" placeholder="CREATE_USERS" v-model.trim="filter.action"></label>
        <label>{{t("结果","Result")}}<select v-model="filter.result"><option value="">{{t("全部","All")}}</option>
          <option v-for="(v,k) in results" :key="k" :value="k">{{v}}</option></select></label>
      </template>
      <template v-else>
        <label>{{t("组件","Component")}}<input type="search" v-model.trim="filter.component" placeholder="HTTP"></label>
        <label>{{t("级别","Level")}}<input type="search" v-model.trim="filter.level" placeholder="ERROR"></label>
        <label>{{t("错误码","Error code")}}<input type="search" v-model.trim="filter.error_code"></label>
      </template>
      <div class="group"><button class="solid"><Search/>{{t("查询","Find")}}</button>
        <button type="button" @click="switchList(isAudit)">{{t("重置","Reset")}}</button></div>
    </form>
    <Feedback :state="state" @refresh="load()"/>
    <section class="box stack">
      <div class="bar"><h3>{{modes[isAudit?0:1]}}</h3><small>{{t("仅显示脱敏摘要","Redacted summaries only")}}</small></div>
      <table v-if="rows.length"><thead><tr><th>{{t("时间 / 请求编号","Time / request ID")}}</th>
        <th>{{isAudit?t("操作人 / 动作","Actor / action"):t("组件","Component")}}</th>
        <th v-if="isAudit">{{t("目标 / 版本","Target / version")}}</th>
        <th>{{isAudit?t("结果 / 原因码","Result / reason"):t("级别 / 错误码","Level / code")}}</th><th>{{t("关联查询","Related")}}</th>
      </tr></thead><tbody>
        <tr v-for="row in rows" :key="row.id">
          <td :data-label="t('时间 / 编号','Time / ID')"><div>{{when(row.occurred_at)}}<small class="rid">{{row.request_id}}</small></div></td>
          <template v-if="'action' in row">
            <td :data-label="t('操作人 / 动作','Actor / action')"><div>{{row.actor_id?"#"+row.actor_id:"—"}}<small>{{row.action}}</small></div></td>
            <td :data-label="t('目标 / 版本','Target / version')"><div>{{row.target_type}} · {{row.target_id??"—"}}<small>{{row.before_version??"—"}} → {{row.after_version??"—"}}</small></div></td>
            <td :data-label="t('结果 / 原因码','Result / code')"><div><b :class="row.result==='SUCCESS'?'ok':'danger'">{{results[row.result]}}</b><small>{{row.reason_code}}</small></div></td>
          </template>
          <template v-else>
            <td :data-label="t('组件','Component')">{{row.component}}</td>
            <td :data-label="t('级别 / 错误码','Level / code')"><div class="danger">{{row.level}}<small>{{row.error_code}}</small></div></td>
          </template>
          <td :data-label="t('关联查询','Related')"><button @click="switchList(!isAudit,row.request_id)">{{isAudit?t("查故障","Find faults"):t("查审计","Find audit")}}</button></td>
        </tr>
      </tbody></table>
      <p class="blank" v-else-if="!state.error && !state.busy">{{t("没有匹配的记录。","No matching records.")}}</p>
      <button v-if="cursor" @click="load(true)">{{t("加载更多","Load more")}}</button>
    </section>
  </fieldset>
</template>
<style scoped>
.rid {user-select:all;font:13px/1.65 monospace}
</style>

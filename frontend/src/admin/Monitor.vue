<script setup lang="ts">
import { onActivated,ref,computed } from "vue"
import { DataLine,Refresh } from "@element-plus/icons-vue"
import { request,type Usage } from "../api"
import { t } from "../ui"
import { roles,query,health,platformUsage,timeFilter,type Health } from "./contracts"
import { useTask,roleName,when } from "./shared"
import Feedback from "./Feedback.vue"
import TimeRange from "./TimeRange.vue"
const {state,run}=useTask()
const from=ref(""),to=ref(""),role=ref(""),model=ref("")
const status=ref<Health>(),usage=ref<Usage>()
const labels=computed(()=>({HEALTHY:t("正常","Healthy"),UNKNOWN:t("未知","Unknown"),STALE:t("心跳超时","Stale")}))
const metrics=computed(()=>({queued:t("排队","Queued"),running:t("运行中","Running"),
  failed:t("失败","Failed"),timed_out:t("其中超时","Timed out")}))
const titles=computed(()=>[t("智能体","Agent"),t("尝试","Attempts"),t("未知次数","Unknown"),
  t("已知输入","Input"),t("已知输出","Output"),t("预留","Reserved"),t("未定价次数","Unpriced"),t("已知估费","Est. cost")+" (CNY)"])
function load(){
  run(async()=>{
    status.value=usage.value=undefined
    const window=timeFilter(from.value,to.value)
    const [h,u]=await Promise.all([request(query("health",window),health),
      request(query("usage",{...window,role_code:role.value,model_id:model.value}),platformUsage)])
    status.value=h
    usage.value=u
  })
}
onActivated(load)
</script>
<template>
  <fieldset class="stack" :disabled="state.busy">
    <div class="bar"><h2><DataLine/>{{t("监控与用量","Monitoring & usage")}}</h2>
      <small v-if="status">{{t("采样时间","Sampled")}} {{when(status.sampled_at)}}</small></div>
    <form class="box filters times" @submit.prevent="load">
      <TimeRange v-model:from="from" v-model:to="to"/>
      <label>{{t("用量角色","Usage by agent")}}<select v-model="role"><option value="">{{t("全部角色","All agents")}}</option>
        <option v-for="r in roles" :key="r" :value="r">{{roleName(r)}}</option></select></label>
      <label>{{t("用量模型","Usage by model")}}<select v-model="model"><option value="">{{t("全部模型","All models")}}</option>
        <option>deepseek-flash</option></select></label>
      <button class="solid"><Refresh/>{{t("查询并刷新","Refresh")}}</button>
    </form>
    <Feedback :state="state" @refresh="load"/>
    <section class="box stack" v-if="status">
      <div class="bar"><h3>{{t("服务状态","Service")}} <span class="pill" :class="status.service==='HEALTHY'?'ok':'warn'">{{labels[status.service]}}</span></h3>
        <small>{{t("工作进程","Worker")}} · {{labels[status.worker]}} · {{status.heartbeat_at?when(status.heartbeat_at):t("未采集心跳","No heartbeat")}}</small></div>
      <div class="metrics"><div class="metric" v-for="(title,k) in metrics" :key="k"><small>{{title}}</small><b>{{status[k]}}</b></div></div>
      <small>{{t("排队、运行中按采样时刻统计。失败和超时按所选时间段内受理的运行统计。","Queue and running counts are current. Failures and timeouts cover runs accepted in the time window.")}}</small>
    </section>
    <section v-if="usage" class="box stack">
      <div class="bar"><h3>{{t("平台模型用量","Platform usage")}}</h3><small>Token · {{t("截至","Through")}} {{when(usage.to)}}</small></div>
      <table v-if="usage.roles.length">
        <thead><tr><th v-for="title in titles" :key="title">{{title}}</th></tr></thead>
        <tbody><tr v-for="r in usage.roles" :key="r.role">
          <td v-for="(value,i) in [roleName(r.role),r.attempts,r.unknown,r.input_tokens,r.output_tokens,r.reserved,r.unpriced,r.estimated_cny]"
            :data-label="titles[i]" :key="i">{{value??t("未知","Unknown")}}</td>
        </tr></tbody>
      </table>
      <p class="blank" v-else>{{t("所选范围内没有模型调用记录。","No model attempts in this range.")}}</p>
      <small>{{t("已知估费按调用时记录的单价计算，未知用量不计作零。","Estimates use recorded rates. Unknown usage is excluded, not counted as zero.")}}</small>
    </section>
  </fieldset>
</template>
<style scoped>
@media(min-width:1024px){
  .admin .times {grid-template-columns:repeat(2,minmax(216px,1.25fr)) repeat(2,minmax(140px,1fr)) auto}
  .admin .times button {padding-inline:12px;height:40px}
}
</style>

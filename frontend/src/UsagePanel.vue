<script setup lang="ts">
import { ref,onMounted } from "vue"
import * as api from "./api"
import { t,language } from "./ui"

const props=defineProps<{pid?:number}>()
const emit=defineEmits<{expired:[]}>()
const usage=ref<api.Usage>(),roles=ref<Record<string,string>>(),error=ref(false),busy=ref(false)
async function load(){
  error.value=false
  busy.value=true
  usage.value=roles.value=undefined
  try{
    const [data,agents]=await Promise.all([
      api.request(props.pid?"/api/projects/"+props.pid+"/usage":"/api/admin/usage",api.usage),
      api.request("/api/agents",api.versions)])
    usage.value=data
    roles.value=agents.versions
  }catch(e){
    if(e instanceof api.ApiError && e.status===401) emit("expired")
    error.value=true
  }finally{ busy.value=false }
}
onMounted(load)
</script>
<template>
  <section>
    <h3>{{pid?t("项目模型用量","Project usage"):t("平台模型用量","Platform usage")}}
      <button :disabled="busy" @click="load">{{t("刷新","Refresh")}}</button>
    </h3>
    <p v-if="error" role="alert">{{t("用量暂不可用","Usage unavailable")}}</p>
    <template v-if="usage">
      <small>{{t("累计至","Through")}} {{new Date(usage.to).toLocaleString(language)}}</small>
      <p v-if="!usage.roles.length">{{t("暂无模型请求记录","No model attempts recorded")}}</p>
      <p v-for="r in usage.roles" :key="r.role">
        <b>{{r.role}}</b> · {{t("尝试","Attempts")}} {{r.attempts}} · {{t("未知","Unknown")}} {{r.unknown}}
        · {{t("已知输入 / 输出","Known input / output")}} {{r.input_tokens??"—"}} / {{r.output_tokens??"—"}} Token
        · {{t("预留","Reserved")}} {{r.reserved}} · {{t("已知估费","Known estimate")}} {{r.estimated_cny??"—"}} CNY
        · {{t("未定价","Unpriced")}} {{r.unpriced}}
      </p>
      <details><summary>{{t("当前部署角色版本","Deployed role versions")}}</summary>
        <p v-for="(version,role) in roles" :key="role">{{role}} · {{version}}</p>
      </details>
    </template>
  </section>
</template>
<style scoped>
summary{cursor:pointer;color:var(--brand)}
section{display:grid;gap:10px}
</style>

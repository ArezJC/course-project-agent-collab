<script setup lang="ts">
import { ref,watch } from "vue"
import { t } from "../ui"
import { message,type Status } from "./shared"
const props=defineProps<{state:Status}>()
const alert=ref<HTMLElement>()
watch(()=>props.state.error,code=>{if(code)alert.value?.scrollIntoView({block:"nearest"})},{flush:"post"})
defineEmits<{refresh:[]}>()
</script>
<template>
  <div v-if="state.error" ref="alert" role="alert" class="notice">
    <span v-if="state.saved">{{t("提交成功，回读失败。","Saved, but reload failed.")}}</span>
    {{state.conflict?t("记录已变化，刷新后请重新核对再提交。","Record changed. Refresh and review before resubmitting."):message(state.error)}}
    <small v-if="state.rid">{{t("请求编号","Request ID")}} {{state.rid}}</small>
    <button type="button" @click="$emit('refresh')">{{t("刷新数据","Reload")}}</button>
  </div>
  <p v-else-if="state.busy" role="status" class="notice">{{t("正在处理…","Working…")}}</p>
  <p v-else-if="state.saved" role="status" class="notice">{{t("已保存并更新数据。","Saved and refreshed.")}}</p>
</template>

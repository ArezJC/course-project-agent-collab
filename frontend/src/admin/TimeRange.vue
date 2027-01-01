<script setup lang="ts">
import { t } from "../ui"
const from=defineModel<string>("from",{required:true}),to=defineModel<string>("to",{required:true})
</script>
<template>
  <label>{{t("开始时间（本地）","From (local)")}}<input type="datetime-local" v-model="from"></label>
  <label>{{t("结束时间（不含）","Until (exclusive)")}}<input type="datetime-local" v-model="to"></label>
</template>

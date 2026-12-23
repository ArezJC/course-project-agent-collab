<script setup lang="ts">
import { Document, Clock, User, Check, Lock } from "@element-plus/icons-vue"
import { stages, type Detail } from "./api"
import { t, label, language } from "./ui"

defineProps<{project:Detail}>()
</script>
<template>
  <div class="title"><h1>{{project.title}}</h1><span class="tag">{{label(project.project_role)}}</span></div>
  <ol class="card steps">
    <li v-for="(stage,index) in stages" :key="stage" :aria-current="project.stage===stage?'step':undefined">
      <strong><Check v-if="index<stages.indexOf(project.stage)"/><template v-else>{{index+1}}</template></strong>
      {{label(stage)}}
    </li>
  </ol>
  <div class="columns">
    <section class="card">
      <h2><Document/>{{t("初始需求","Initial requirements")}}</h2>
      <p class="bodytext">{{project.initial_requirement || t("未填写初始需求。","No initial requirements provided.")}}</p>
      <div class="sub"><h3><Lock/>{{t("需求规格说明书","Requirements specification")}}</h3>
        <span>{{t("尚未生成正式版本","No confirmed version yet")}}</span>
      </div>
    </section>
    <div>
      <section class="card">
        <h2><User/>{{t("项目成员","Project members")}}</h2>
        <div class="person" v-for="m in project.members" :key="m.id">
          <b class="avatar">{{m.display_name.slice(0,1)}}</b>{{m.display_name}}<span class="tag">{{label(m.role)}}</span>
        </div>
      </section>
      <section class="card">
        <h2><Clock/>{{t("最近动态","Recent activity")}}</h2>
        <div class="event" v-for="event in project.activity" :key="event.created_at">
          {{t("项目已创建，进入需求分析","Project created. Requirements stage started.")}}
          <time :datetime="event.created_at">{{new Date(event.created_at).toLocaleString(language)}}</time>
        </div>
      </section>
    </div>
  </div>
</template>

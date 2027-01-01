<script setup lang="ts">
import { ElButton } from "element-plus"
import { Plus, Reading, Document, ArrowRight, School } from "@element-plus/icons-vue"
import CourseSettings from "./CourseSettings.vue"
import type { Course, Project, Account, Session } from "./api"
import { t,label } from "./ui"

defineProps<{session:Session,courses:Course[],course:Course|undefined,projects:Project[],role:Account}>()
defineEmits<{expired:[],select:[id:number],open:[id:number],create:[]}>()
</script>
<template>
  <div class="title">
    <h1>{{ t("课程与项目","Courses & projects") }}</h1>
    <ElButton v-if="course" type="primary" :icon="Plus" @click="$emit('create')">{{role==="TEACHER"?t("发布与审核选题","Manage topics"):t("选题与立项","Course topics")}}</ElButton>
  </div>
  <CourseSettings :key="course?.id" :cid="course?.id ?? 0" :session="session"
    @created="$emit('select',$event)" @expired="$emit('expired')"/>
  <section v-if="!course" class="card">{{t("暂无可用课程，请联系任课教师或课程负责人。","No courses available. Contact your course coordinator.")}}</section>
  <template v-else>
    <div class="card course">
      <School/><h2>{{course.name}}</h2>
      <select :aria-label="t('切换课程与学期','Course and term')" :value="course.id"
        @change="$emit('select',Number(($event.target as HTMLSelectElement).value))">
        <option v-for="c in courses" :key="c.id" :value="c.id">{{c.id===course.id?c.term:c.name+' · '+c.term}}</option>
      </select>
      <div class="campus" aria-hidden="true"></div>
    </div>
    <section class="card listing">
      <div class="heading"><Document/><h2>{{role==='TEACHER'?t("课程项目","Class projects"):t("我的项目","My projects")}}</h2>
        <span>{{projects.length}} {{t("个项目","projects")}}</span>
      </div>
      <button class="row" v-for="p in projects" :key="p.id" @click="$emit('open',p.id)">
        <i class="tile"><Reading/></i><b>{{p.title}}</b>
        <span class="tag">{{label(p.project_role)}}</span><span>{{label(p.stage)}}</span><ArrowRight/>
      </button>
      <p class="empty" v-if="!projects.length">{{ role==="TEACHER"?t("该课程暂无项目。","No projects yet."):
        course.can_create?t("暂无项目，点击选题与立项开始。","Create your first project to get started."):
        t("还没有加入小组，请联系组长或向教师申请立项权限。","Ask a leader to add you or request permission from your teacher.") }}</p>
    </section>
  </template>
</template>

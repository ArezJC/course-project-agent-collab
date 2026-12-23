<script setup lang="ts">
import { ref } from "vue"
import { ElButton } from "element-plus"
import { User, Lock, View, Hide } from "@element-plus/icons-vue"
import { request, requestId, session, ApiError, type Session } from "./api"
import { t } from "./ui"

defineProps<{demo:boolean}>()
const emit=defineEmits<{signed:[session:Session]}>()
const username=ref(""),password=ref(""),error=ref("")
const busy=ref(false),show=ref(false),rid=ref("")

async function login(name?:string){
  if(busy.value) return
  busy.value=true
  error.value=""
  try {
    const result=name ? await request("/api/auth/demo/"+name,session,{})
      : await request("/api/auth/login",session,{body:{username:username.value.trim(),password:password.value}})
    emit("signed",result)
  } catch(e) {
    rid.value=requestId(e)
    error.value=e instanceof ApiError && e.status===401?"invalid":"unavailable"
  } finally {
    password.value=""
    busy.value=false
  }
}
</script>

<template>
  <main class="welcome">
    <section class="intro">
      <div class="brand"><i/>{{ t("课研协作","Course Studio") }}</div>
      <div class="slogan">
        <h1>{{ t("课程项目智能体协作台","Course project workspace") }}</h1>
        <p>{{ t("从需求分析到项目验收","From requirements to final review") }}</p>
      </div>
      <div class="campus" aria-hidden="true"></div>
    </section>
    <section class="signin">
      <form @submit.prevent="login()">
        <h2>{{ t("登录","Sign in") }}</h2>
        <label for="username">{{ t("账号","Account") }}</label>
        <div class="field"><User/><input id="username" v-model="username" required autocomplete="username"
          maxlength="80" :placeholder="t('请输入账号','Enter your account')"></div>
        <label for="password">{{ t("密码","Password") }}</label>
        <div class="field"><Lock/><input id="password" v-model="password" :type="show?'text':'password'"
          required maxlength="256" autocomplete="current-password" :placeholder="t('请输入密码','Enter your password')">
          <button type="button" :aria-label="show?t('隐藏密码','Hide password'):t('显示密码','Show password')"
            @click="show=!show"><Hide v-if="show"/><View v-else/></button>
        </div>
        <div v-if="error" role="alert">
          <p>{{ error==='invalid'?t("账号或密码不正确","Invalid account or password"):t("登录失败，请重试","Unable to sign in. Try again.") }}</p>
          <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
        </div>
        <ElButton native-type="submit" type="primary" :loading="busy">{{ t("登录","Sign in") }}</ElButton>
        <div v-if="demo" class="demo">
          <span>{{ t("本地演示 · 选择身份体验","Local demo · choose a role") }}</span>
          <div>
            <button v-for="(title,key) in {leader:t('组长','Leader'), member:t('组员','Member'),teacher:t('教师','Teacher'),admin:t('管理员','Admin')}"
              :key="key" type="button" :disabled="busy" @click="login(String(key))">{{title}}</button>
          </div>
        </div>
      </form>
    </section>
  </main>
</template>

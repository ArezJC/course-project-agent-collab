import { ref, watchEffect } from "vue"
import type { Account, Role, Stage } from "./api"

function preference(key:string, fallback:string) {
  let initial=fallback
  try { initial=localStorage.getItem(key) ?? fallback } catch { /* 隐私模式使用默认值 */ }
  const value=ref(initial)
  watchEffect(()=>{
    const current=value.value
    try { localStorage.setItem(key,current) } catch { /* 限制存储时仅当页生效 */ }
  })
  return value
}

export const language=preference("cpac.language","zh-CN")
export const theme=preference("cpac.theme","light")
export const t=(zh:string,en:string)=>language.value==="en"?en:zh
export function label(key:Account|Role|Stage) {
  return {
    STUDENT:t("学生","Student"), TEACHER:t("任课教师","Teacher"), ADMIN:t("管理员","Admin"),
    LEADER:t("项目组长","Leader"), MEMBER:t("项目组员","Member"),
    REQUIREMENT:t("需求分析","Requirements"), DESIGN_PLANNING:t("架构与规划","Planning"),
    DEVELOPMENT:t("开发","Development"), QA_ACCEPTANCE:t("项目验收","Acceptance"),
    ARCHIVED:t("已归档","Archived"),
  }[key]
}

watchEffect(()=>{
  document.documentElement.lang=language.value
  document.documentElement.dataset.theme=theme.value
  document.title=t("课研协作","Course Studio")
})

export function statusLabel(state:string){
  return ({TODO:t("待开始","To do"),IN_PROGRESS:t("进行中","In progress"),PENDING_REVIEW:t("待审查","In review"),
    REJECTED:t("待整改","Revision required"),DONE:t("已完成","Done")} as Record<string,string>)[state] ?? state
}

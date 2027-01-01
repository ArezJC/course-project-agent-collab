<script setup lang="ts">
import {computed,ref} from "vue"
import type {ChangeBase,Detail,PlanTask} from "./api"
import {t} from "./ui"

const props=defineProps<{base:ChangeBase,members:Detail["members"]}>()
const items=props.base.items, plan=props.base.plan
const criteria=computed(()=>items.filter(i=>i.kind==="ACCEPTANCE"))
const fresh=ref<string[]>([])
function addItem(prefix:"F"|"N"|"A"){
  const kind={F:"FUNCTIONAL",N:"CONSTRAINT",A:"ACCEPTANCE"} as const
  items.push({id:prefix+props.base.next_ids[prefix]++,kind:kind[prefix],text:"",
    related_ids:prefix==="F"?[]:items.filter(i=>i.kind==="FUNCTIONAL").slice(0,1).map(i=>i.id)})
}
function check(task:PlanTask){
  const next=Math.max(0,...task.checks.map(c=>Number(c.id.split("-C")[1])))+1
  const item=criteria.value[0]
  task.checks.push({id:task.id+"-C"+next,item_id:item?.id??"",text:item?.text??"",contribution:""})
}
function addTask(){
  const id="T"+props.base.next_ids.T++
  const task:PlanTask={id,title:"",type:"REPORT",delivery:"",hours:2,skills:["QA"],assignee_id:null,
    due_at:plan.tasks.at(-1)?.due_at??"",dependencies:[],checks:[]}
  check(task)
  fresh.value.push(id)
  plan.tasks.push(task)
}
</script>
<template>
  <div class="scope">
    <h3>{{t("需求与课程标准","Requirements and criteria")}}</h3>
    <p>{{t("课程标准只读。移除条目后，请同步调整关联与检查项。","Course criteria are locked. Update references after removal.")}}</p>
    <div v-for="(item,i) in items" :key="item.id" class="entry">
      <label>{{item.id}} · {{item.kind}}<textarea v-model.trim="item.text" required maxlength="12000" :readonly="item.id.startsWith('C')"/></label>
      <template v-if="!item.id.startsWith('C')">
        <div v-if="item.kind!=='FUNCTIONAL'" class="line">
          {{t("关联","Related")}}
          <label v-for="r in items.filter(r=>r.kind==='FUNCTIONAL'||(item.kind==='ACCEPTANCE' && r.kind==='CONSTRAINT'))" :key="r.id">
            <input v-model="item.related_ids" type="checkbox" :value="r.id">{{r.id}}
          </label>
        </div>
        <button type="button" @click="items.splice(i,1);items.forEach(r=>r.related_ids=r.related_ids.filter(x=>x!==item.id))">{{t("移除","Remove")}} {{item.id}}</button>
      </template>
    </div>
    <div class="line">
      <button type="button" @click="addItem('F')">+ {{t("功能","Function")}}</button>
      <button type="button" @click="addItem('N')">+ {{t("约束","Constraint")}}</button>
      <button type="button" @click="addItem('A')">+ {{t("验收项","Criterion")}}</button>
    </div>
    <h3>{{t("交付与依赖","Deliverables and dependencies")}}</h3>
    <label>{{t("架构","Architecture")}}<textarea v-model.trim="plan.architecture" required maxlength="500"/></label>
    <label>{{t("接口","Interface")}}<textarea v-model.trim="plan.interface" required maxlength="500"/></label>
    <div v-for="(task,i) in plan.tasks" :key="task.id" class="entry">
      <b>{{task.id}}</b>
      <label>{{t("任务","Task")}}<input v-model.trim="task.title" required maxlength="500"></label>
      <div v-if="fresh.includes(task.id)" class="line">
        <label>{{t("交付类型","Type")}}<select v-model="task.type"><option>REPORT</option><option>SOURCE</option></select></label>
        <label>{{t("负责人","Owner")}}<select v-model="task.assignee_id"><option :value="null">{{t("待分配","Unassigned")}}</option>
          <option v-for="m in members" :key="m.id" :value="m.id">{{m.display_name}}</option></select></label>
      </div>
      <label>{{task.type}} · {{t("交付物或相对路径","Deliverable or path")}}<input v-model.trim="task.delivery" required maxlength="500"></label>
      <div class="line">
        <label>{{t("工时","Hours")}}<input v-model.number="task.hours" type="number" min="2" max="8" required></label>
        <label>{{t("截止日期","Due")}} UTC<input v-model="task.due_at" type="date" required></label>
      </div>
      <div v-for="(edge,j) in task.dependencies" :key="j" class="line">
        <label>{{t("前置","Requires")}}<select v-model="edge.task_id" required>
          <option v-for="other in plan.tasks.filter(x=>x.id!==task.id)" :key="other.id">{{other.id}}</option></select></label>
        <select v-model="edge.kind" :aria-label="t('依赖类型','Dependency')" @change="edge.contract_ref=edge.kind==='SOFT'?plan.contract_ref:null">
          <option>HARD</option><option>SOFT</option></select>
        <button type="button" @click="task.dependencies.splice(j,1)">{{t("移除依赖","Remove dependency")}}</button>
      </div>
      <button type="button" v-if="plan.tasks.length>1" @click="task.dependencies.push({task_id:'',kind:'HARD',contract_ref:null})">+ {{t("前置任务","Dependency")}}</button>
      <div v-for="(c,j) in task.checks" :key="c.id">
        <label>{{c.id}}<select v-model="c.item_id" required>
          <option v-for="r in criteria" :value="r.id" :key="r.id">{{r.id}} · {{r.text.slice(0,35)}}</option></select></label>
        <label>{{t("验证方法","Verification")}}<textarea v-model.trim="c.text" required maxlength="500"/></label>
        <label>{{t("贡献","Contribution")}}<input v-model.trim="c.contribution" required maxlength="500"></label>
        <button type="button" @click="task.checks.splice(j,1)">{{t("移除检查","Remove check")}}</button>
      </div>
      <div class="line"><button type="button" @click="check(task)">+ {{t("检查项","Check")}}</button>
        <button type="button" @click="plan.tasks.splice(i,1)">{{t("移出计划","Remove task")}} {{task.id}}</button></div>
    </div>
    <button type="button" @click="addTask">+ {{t("添加任务","Add task")}}</button>
  </div>
</template>
<style scoped>
.scope,.entry,label{display:grid;gap:8px;min-width:0}
.entry{padding:14px;border:1px solid var(--el-border-color);border-radius:10px;margin-bottom:8px}
.line{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.line label{display:flex;align-items:center;flex-wrap:wrap}
input,textarea,select{max-width:100%;min-width:0;box-sizing:border-box}
button{justify-self:start}
</style>

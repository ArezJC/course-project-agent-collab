<script setup lang="ts">
import { ref, computed, onActivated } from "vue"
import { Plus, Refresh, OfficeBuilding, ArrowRight } from "@element-plus/icons-vue"
import { t } from "../ui"
import { request } from "../api"
import { command,org,query,type Org,type OrgKind } from "./contracts"
import { useTask,fetchTree,emptyTree,kinds,orgName } from "./shared"
import Feedback from "./Feedback.vue"

const {state,run,csrf}=useTask()
let post=command()
const tree=ref(emptyTree()),selected=ref<Record<OrgKind,number>>({colleges:0,majors:0,classes:0})
const editing=ref<{kind:OrgKind,item?:Org}>(),name=ref(""),code=ref(""),search=ref("")
const editor=ref<HTMLInputElement>()
function rows(kind:OrgKind){
  return tree.value[kind].filter(o=>kind==="colleges" || (kind==="majors"?
    o.college_id===selected.value.colleges:o.major_id===selected.value.majors))
}
function current(kind:OrgKind){return rows(kind).find(o=>o.id===selected.value[kind])}
function parent(kind:OrgKind){
  return kind==="colleges"?undefined:current(kind==="majors"?"colleges":"majors")
}
function allowed(kind:OrgKind){return kind==="colleges" || !!parent(kind)?.active}
function select(kind:OrgKind,id:number){
  selected.value[kind]=id
  if(kind==="colleges")selected.value.majors=0
  if(kind!=="classes")selected.value.classes=0
  editing.value=undefined
  search.value=""
}
const shown=computed(()=>kinds.map(k=>rows(k).filter(o=>!search.value ||
  (o.name+" "+o.code).toLowerCase().includes(search.value.toLowerCase()))))
async function reload(){
  tree.value=await fetchTree()
  for(const k of kinds)if(!current(k))selected.value[k]=0
}
function refresh(){editing.value=undefined;return run(reload)}
function edit(kind:OrgKind,item?:Org){
  editing.value={kind,item}
  code.value=item?.code??""
  name.value=item?.name??""
  state.saved=false
  setTimeout(()=>editor.value?.focus(),0)
}
function save(active?:boolean){
  if(!editing.value || state.conflict)return
  const {kind,item}=editing.value
  if(active===false && !confirm(t("确认停用","Deactivate")+" "+item?.name+"？"))return
  run(async()=>{
    const ref=kind==="majors"?{college_id:selected.value.colleges}:kind==="classes"?{major_id:selected.value.majors}:{}
    const result=item?await request(query(kind+"/"+item.id),org(kind),{csrf,method:"PATCH",
      etag:item.resource_etag,body:active===undefined?{name:name.value}:{active}}):
      await request(query(kind),org(kind),post(kind,{name:name.value,code:code.value,...ref},csrf))
    post=command()
    state.saved=true
    select(kind,result.id)
    await reload()
  })
}
onActivated(()=>{if(!editing.value)run(reload)})
</script>
<template>
  <fieldset class="stack" :disabled="state.busy">
    <div class="bar"><h2><OfficeBuilding/>{{t("组织层级","Organization")}}</h2>
      <div class="group"><input class="find" type="search" v-model.trim="search" :placeholder="t('名称或编码','Name or code')" :aria-label="t('搜索资料','Find records')">
        <button class="outline" @click="refresh"><Refresh/>{{t("刷新","Refresh")}}</button></div>
    </div>
    <Feedback :state="state" @refresh="refresh"/>
    <div class="tree">
      <section v-for="(k,i) in kinds" :key="k" class="box stack">
        <div class="bar"><h3>{{orgName(k)}} <span class="pill">{{shown[i].length}}</span></h3>
          <button :disabled="!allowed(k)" @click="edit(k)"><Plus/>{{t("新增","New")}}</button></div>
        <small v-if="parent(k)">{{parent(k)?.name}}</small>
        <p v-if="!shown[i].length" class="hint">{{i && !parent(k)?t("请先选择上级资料","Select a parent first"):t("暂无匹配记录","No matching records")}}</p>
        <div v-for="item in shown[i]" :key="item.id" class="branch">
          <button class="choice" :aria-pressed="selected[k]===item.id" @click="select(k,item.id)">
            <span>{{item.name}}<small>{{item.code}} · {{item.active?t("启用","Active"):t("停用","Inactive")}}</small></span><ArrowRight/>
          </button>
          <button @click="edit(k,item)">{{t("编辑","Edit")}}</button>
        </div>
      </section>
    </div>
    <form v-if="editing" class="box stack" @submit.prevent="save()">
      <h3>{{editing.item?t("编辑","Edit"):t("新增","New")}} · {{orgName(editing.kind)}} {{parent(editing.kind)?.name}}</h3>
      <div class="filters">
        <label>{{t("编码","Code")}}<input required maxlength="40" v-model.trim="code" :disabled="!!editing.item"></label>
        <label>{{t("名称","Name")}}<input ref="editor" required maxlength="100" v-model.trim="name"></label>
        <div class="group"><button class="solid" :disabled="state.conflict || !code || !name || name===editing.item?.name">{{t("保存","Save")}}</button>
          <button type="button" @click="editing=undefined">{{t("取消","Cancel")}}</button></div>
      </div>
      <div class="bar" v-if="editing.item"><small>{{t("启用的下级或人员引用会阻止停用。","Active children or assigned accounts prevent deactivation.")}}</small>
        <button type="button" class="outline" :class="{danger:editing.item.active}"
          :disabled="state.conflict || (!editing.item.active && !allowed(editing.kind))" @click="save(!editing.item.active)">
          {{editing.item.active?t("停用","Deactivate"):t("启用","Activate")}}</button></div>
    </form>
    <p v-else class="hint">{{t("选择学院查看专业，再选择专业查看班级。调整资料不会自动改变课程或项目关系。","Select a college, then a major to view classes. Directory changes do not alter courses or projects.")}}</p>
  </fieldset>
</template>
<style scoped>
.tree {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.branch {display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px}
.admin .find {width:190px}
@media(max-width:980px){.tree{grid-template-columns:minmax(0,1fr)}}
</style>

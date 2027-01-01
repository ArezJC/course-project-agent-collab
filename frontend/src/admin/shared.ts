import { inject, onBeforeUnmount, reactive, type InjectionKey } from "vue"
import { ApiError, requestId, request } from "../api"
import { language, t } from "../ui"
import { roles, query, org, page, type Org, type Page, type OrgKind, type RoleCode } from "./contracts"

export const context:InjectionKey<{csrf:string,expired:()=>void}>=Symbol("admin")
export function useTask(){
  const {csrf,expired}=inject(context)!
  const state=reactive({busy:false,error:"",rid:"",saved:false,conflict:false})
  let live=true
  onBeforeUnmount(()=>{live=false})
  async function run(job:()=>Promise<void>){
    if(!live || state.busy)return
    Object.assign(state,{busy:true,error:"",rid:"",saved:false,conflict:false})
    try{await job()}
    catch(e){
      if(!live)return
      if(e instanceof ApiError && [401,403].includes(e.status))return expired()
      state.error=e instanceof ApiError?e.message:e instanceof RangeError?"WINDOW":"NETWORK"
      state.conflict=e instanceof ApiError && [404,412,428].includes(e.status)
      state.rid=requestId(e)
    }finally{state.busy=false}
  }
  return {state,run,csrf}
}
export type Status=ReturnType<typeof useTask>["state"]
export function message(code:string){
  const messages:Record<string,string>={
    DUPLICATE:t("账号或同级编码已存在。","Account or sibling code already exists."),
    ROLE_IN_USE:t("请先处理有效的任课、选课或项目关系，再切换角色。","Resolve teaching, enrollment or project assignments before changing roles."),
    CREDENTIAL_REQUIRED:t("请先在本机初始化凭据。","Initialize credentials locally first."),
    ORG_IN_USE:t("请先调整人员归属或停用下级资料。","Reassign accounts or deactivate child records first."),
    ORG_INACTIVE:t("上级资料已失效，请刷新后重新选择。","Parent unavailable. Refresh and select again."),
    INVALID_INPUT:t("请检查字段、数值范围和时间区间。","Check fields, limits and time range."),
    IDEMPOTENCY_MISMATCH:t("请求内容不一致，请刷新并核对结果。","Request changed. Refresh and check the result."),
    WINDOW:t("结束时间必须晚于开始时间。","End must be later than start."),
    INVALID_RESPONSE:t("返回数据不完整，请刷新核对。","Incomplete response. Refresh to verify.")
  }
  return messages[code]??t("服务暂不可用。提交结果未确认时，可使用相同内容重试。","Service unavailable. Retry unchanged submissions to verify the result.")
}
export function roleName(role:string){
  return [t("需求分析","Requirements"),t("架构规划","Planning"),t("开发辅助","Development"),
    t("质量审查","Quality"),t("进度督导","Supervision")][roles.indexOf(role as RoleCode)]??role
}
export const when=(at:string)=>new Date(at).toLocaleString(language.value,{hour12:false})
export const kinds:OrgKind[]=["colleges","majors","classes"]
export function orgName(kind:OrgKind){
  return {colleges:t("学院","College"),majors:t("专业","Major"),classes:t("班级","Class")}[kind]
}
export type Tree=Record<OrgKind,Org[]>
export const emptyTree=():Tree=>({colleges:[],majors:[],classes:[]})
export async function fetchTree(){
  const tree=emptyTree()
  await Promise.all(kinds.map(async kind=>{
    let cursor:number|null=null
    do{
      const data:Page<Org>=await request(query(kind,{limit:100,cursor}),page(org(kind)))
      tree[kind].push(...data.items)
      if(data.next_cursor!==null && data.next_cursor<=(cursor??0))throw new ApiError(502,"INVALID_RESPONSE")
      cursor=data.next_cursor
    }while(cursor)
  }))
  return tree
}

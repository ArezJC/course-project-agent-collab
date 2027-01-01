import { formCommand, usage, type Usage, type Account } from "../api.ts"

export const tabs=["users","access","directory","agents","monitor","logs"] as const
export type Tab=typeof tabs[number]
export function destination(role:Account,hash:string):{tab?:Tab,denied?:boolean}{
  if(role==="ADMIN") return {tab:tabs.find(tab=>hash==="#admin/"+tab)??"users"}
  return {denied:/^#admin(?:\/|$)/.test(hash)}
}
export type Check<T>=(value:unknown)=>value is T
type Dict=Record<string,unknown>
const obj=(v:unknown):v is Dict=>!!v && typeof v==="object" && !Array.isArray(v)
const text=(v:unknown):v is string=>typeof v==="string" && !!v.trim()
const count=(v:unknown):v is number=>typeof v==="number" && Number.isSafeInteger(v) && v>=0
const id=(v:unknown):v is number=>count(v) && v>0
const optional=(v:unknown)=>v===null || id(v)
const date=(v:unknown):v is string=>text(v) && v.endsWith("Z") && Number.isFinite(Date.parse(v))
const only=(v:Dict,fields:string)=>Object.keys(v).every(k=>fields.split(" ").includes(k))
export type Page<T>={items:T[],next_cursor:number|null}
export function page<T>(valid:Check<T>):Check<Page<T>>{
  return (v:unknown):v is Page<T>=>obj(v) && Array.isArray(v.items) && v.items.every(valid) &&
    optional(v.next_cursor) && (!v.next_cursor || v.items.length>0)
}
export type Filter=Record<string,string|number|boolean|undefined|null>
export function query(path:string,params:Filter={}){
  const search=new URLSearchParams()
  for(const [k,v] of Object.entries(params))if(v!=null && v!=="")search.set(k,String(v))
  return "/api/admin/"+path+(search.size?"?"+search:"")
}
export function timeFilter(from:string,to:string){
  if(from && to && new Date(from)>=new Date(to))throw new RangeError("WINDOW")
  return {from:from?new Date(from).toISOString():undefined,to:to?new Date(to).toISOString():undefined}
}
export function command(){
  const keyFor=formCommand()
  return (target:string,body:object,csrf:string,etag?:string)=>({
    body,csrf,etag,key:keyFor({target,etag,body},csrf).key
  })
}
export type OrgKind="colleges"|"majors"|"classes"
type Resource={id:number,active:boolean,version:number,resource_etag:string}
export type Org=Resource & {name:string,code:string,college_id?:number,major_id?:number}
export type Person=Resource & {username:string,display_name:string,role:"TEACHER"|"STUDENT",
  college_id:number|null,class_id:number|null,can_create_course:boolean,credential_ready:boolean,permissions:string[]}
function resource(v:Dict,kind:string){
  return id(v.id) && id(v.version) && typeof v.active==="boolean" &&
    v.resource_etag==='"'+kind+'-'+v.id+'-'+v.version+'"'
}
export const org=(kind:OrgKind)=>(v:unknown):v is Org=>obj(v) && resource(v,kind) &&
  text(v.code) && text(v.name) && only(v,"id active version resource_etag code name college_id major_id") &&
  (kind==="majors"?id(v.college_id):v.college_id===undefined) &&
  (kind==="classes"?id(v.major_id):v.major_id===undefined)
export const person=(v:unknown):v is Person=>obj(v) && resource(v,"users") &&
  only(v,"id active version resource_etag username display_name role college_id class_id can_create_course credential_ready permissions") &&
  text(v.username) && text(v.display_name) && typeof v.can_create_course==="boolean" &&
  typeof v.credential_ready==="boolean" && (!v.active || v.credential_ready) &&
  (v.role==="TEACHER"?optional(v.college_id) && v.class_id===null:
    v.role==="STUDENT" && optional(v.class_id) && v.college_id===null && !v.can_create_course) &&
  Array.isArray(v.permissions) && v.permissions.every(text)
export const roles=["req_analyst","arch_planner","dev_assistant","quality_reviewer","progress_supervisor"] as const
export type RoleCode=typeof roles[number]
export const limits=["max_input_tokens","max_output_tokens","timeout_ms"] as const
export type Limit=typeof limits[number]
export type Params=Record<Limit,number> & {instruction_version:string,model_id:string}
export type Version=Params & {role_code:RoleCode,version:number,published_at:string,published_by:number|null}
export type Agent=Version & {resource_etag:string,allowed:Record<Limit,[number,number]> & {
  instruction_versions:string[],model_ids:string[]}}
export const version=(v:unknown):v is Version=>obj(v) && roles.some(r=>r===v.role_code) &&
  id(v.version) && text(v.instruction_version) && text(v.model_id) && date(v.published_at) &&
  optional(v.published_by) && limits.every(k=>id(v[k]))
export function agent(v:unknown):v is Agent{
  if(!version(v) || !("allowed" in v) || !obj(v.allowed) || !("resource_etag" in v) ||
      v.resource_etag!=='"agent-'+v.role_code+'-'+v.version+'"')return false
  const a=v.allowed
  return Array.isArray(a.instruction_versions) && a.instruction_versions.every(text) &&
    a.instruction_versions.includes(v.instruction_version) && Array.isArray(a.model_ids) &&
    a.model_ids.every(text) && a.model_ids.includes(v.model_id) && limits.every(k=>{
      const pair=a[k]
      return Array.isArray(pair) && pair.length===2 && pair.every(id) && pair[0]<=v[k] && v[k]<=pair[1]
    })
}
export const agents=(v:unknown):v is Page<Agent>=>page(agent)(v) && v.next_cursor===null &&
  v.items.length===roles.length && new Set(v.items.map(a=>a.role_code)).size===roles.length
export function values(a:Version):Params{
  return {instruction_version:a.instruction_version,model_id:a.model_id,max_input_tokens:a.max_input_tokens,
    max_output_tokens:a.max_output_tokens,timeout_ms:a.timeout_ms}
}
export type State="HEALTHY"|"UNKNOWN"|"STALE"
export type Health={sampled_at:string,heartbeat_at:string|null,worker:State,service:State,
  queued:number,running:number,failed:number,timed_out:number,from:string,to:string}
export const health=(v:unknown):v is Health=>obj(v) && date(v.sampled_at) && date(v.from) && date(v.to) &&
  count(v.queued) && count(v.running) && count(v.failed) && count(v.timed_out) && v.timed_out<=v.failed &&
  v.service===v.worker && (v.heartbeat_at===null?v.worker==="UNKNOWN":
    date(v.heartbeat_at) && (v.worker==="STALE" || (v.worker==="HEALTHY" &&
      Date.parse(v.sampled_at)>=Date.parse(v.heartbeat_at) && Date.parse(v.sampled_at)-Date.parse(v.heartbeat_at)<=15000)))
export const platformUsage=(v:unknown):v is Usage=>usage(v) &&
  v.roles.every(r=>roles.some(role=>role===r.role) && r.unknown+r.unpriced<=r.attempts)
type Entry={id:number,occurred_at:string,request_id:string}
export type Audit=Entry & {actor_id:number|null,action:string,target_type:string,target_id:string|null,
  result:"SUCCESS"|"FAILED"|"DENIED",reason_code:string,before_version:number|null,after_version:number|null}
export type Fault=Entry & {component:string,level:string,error_code:string}
const entry=(v:Dict)=>id(v.id) && date(v.occurred_at) && text(v.request_id) && /^[a-f0-9]{32}$/.test(v.request_id)
export const audit=(v:unknown):v is Audit=>obj(v) && entry(v) &&
  only(v,"id occurred_at request_id actor_id action target_type target_id result reason_code before_version after_version") &&
  optional(v.actor_id) && text(v.action) && text(v.target_type) && (v.target_id===null || text(v.target_id)) &&
  (v.result==="SUCCESS" || v.result==="FAILED" || v.result==="DENIED") && text(v.reason_code) &&
  (v.before_version===null || count(v.before_version)) && optional(v.after_version)
export const fault=(v:unknown):v is Fault=>obj(v) && entry(v) &&
  only(v,"id occurred_at request_id component level error_code") && text(v.component) && text(v.level) && text(v.error_code)

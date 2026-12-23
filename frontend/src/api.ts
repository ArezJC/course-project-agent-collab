export type Account = "STUDENT" | "TEACHER" | "ADMIN"
export type Role = "LEADER" | "MEMBER" | "TEACHER"
export const stages = ["REQUIREMENT","DESIGN_PLANNING","DEVELOPMENT","QA_ACCEPTANCE","ARCHIVED"] as const
export type Stage = typeof stages[number]
export type Session = {
  user: {id:number, display_name:string, username:string, role:Account}
  csrf_token:string
  demo:boolean
}
export type Course = {id:number, name:string, term:string, can_create:boolean}
export type Project = {
  id:number, course_id:number, title:string, project_role:Role, stage:Stage, stage_version:number
}
export type Detail = Project & {
  initial_requirement:string
  members:{id:number, display_name:string, role:"LEADER"|"MEMBER", resource_etag:string}[]
  activity:{action:"PROJECT_CREATED",created_at:string}[]
  actions:string[]
  requirement_version:null
}
export type Draft = {course_id:number,title:string,initial_requirement:string}

function record(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v)
}
const id = (v:unknown) => Number.isSafeInteger(v) && Number(v)>0
const str = (v:unknown) => typeof v === "string"
export const config = (v:unknown): v is {demo:boolean} => record(v) && typeof v.demo==="boolean"
export const result = (v:unknown): v is {id:number} => record(v) && id(v.id)
export const session = (v:unknown): v is Session => record(v) && record(v.user) &&
  id(v.user.id) && str(v.user.display_name) && str(v.user.username) &&
  (v.user.role==="ADMIN" || v.user.role==="TEACHER" || v.user.role==="STUDENT") &&
  typeof v.csrf_token==="string" && !!v.csrf_token && typeof v.demo==="boolean"
export const courses = (v:unknown): v is Course[] => Array.isArray(v) &&
  v.every(c=>record(c) && id(c.id) && str(c.name) && str(c.term) && typeof c.can_create==="boolean")
export const project = (p:unknown): p is Project => record(p) && id(p.id) && id(p.course_id) &&
  str(p.title) && stages.some(s=>s===p.stage) && id(p.stage_version) &&
  ["LEADER","MEMBER","TEACHER"].some(r=>r===p.project_role)
export const list = (v:unknown): v is Project[] => Array.isArray(v) && v.every(project)
export const detail = (v:unknown): v is Detail => record(v) &&
  str(v.initial_requirement) && v.requirement_version===null && Array.isArray(v.actions) &&
  v.actions.every(str) && Array.isArray(v.members) && v.members.every(m=>record(m) &&
    id(m.id) && str(m.display_name) && str(m.resource_etag) && (m.role==="LEADER" || m.role==="MEMBER")) &&
  Array.isArray(v.activity) && v.activity.every(a=>record(a) && a.action==="PROJECT_CREATED" &&
    typeof a.created_at==="string" && Number.isFinite(Date.parse(a.created_at))) && project(v)
export const empty = (v:unknown): v is null => v===null

export class ApiError extends Error {
  status: number
  requestId: string
  constructor(status:number, code:string, requestId="") {
    super(code)
    this.status=status
    this.requestId=requestId
  }
}

export const requestId = (error:unknown) => error instanceof ApiError ? error.requestId : ""

type Write = {body?:object, csrf?:string, key?:string}
export async function request<T>(path:string, valid:(v:unknown)=>v is T, write?:Write):Promise<T> {
  if (!/^\/api\/[a-zA-Z0-9_/?=&-]+$/.test(path)) throw new Error("Invalid endpoint")
  const headers = new Headers()
  if(write) {
    headers.set("X-Requested-With","cpac")
    if(write.body) headers.set("Content-Type","application/json")
    if(write.csrf) headers.set("X-CSRF-Token",write.csrf)
    if(write.key) headers.set("Idempotency-Key",write.key)
  }
  const response = await fetch(path, {
    headers, method:write ? "POST":"GET", credentials:"same-origin", redirect:"error",
    body:JSON.stringify(write?.body), signal:AbortSignal.timeout(15000),
  })
  let rid=response.headers.get("X-Request-ID") ?? ""
  let data:unknown = null
  if(response.status!==204) {
    try { data=await response.json() }
    catch { throw new ApiError(response.ok ? 502 : response.status,"INVALID_RESPONSE",rid) }
  }
  if(!rid && record(data) && typeof data.request_id==="string") rid=data.request_id
  if(!response.ok) throw new ApiError(response.status,
    record(data) && typeof data.code==="string" ? data.code : "REQUEST_FAILED",rid)
  if(!valid(data)) throw new ApiError(502,"INVALID_RESPONSE",rid)
  return data
}

// 只在当前表单内保留请求键。网络失败后重试同一份正文不会重复立项。
export function createCommand() {
  const keys=new Map<string,string>()
  return (draft:Draft, csrf:string) => {
    const body = {...draft, title:draft.title.trim()}
    const fingerprint = JSON.stringify(body)
    let key=keys.get(fingerprint)
    if(!key) {
      key=crypto.randomUUID()
      keys.set(fingerprint,key)
    }
    return {body,csrf,key}
  }
}

export function latestOnly() {
  let version=0
  return () => {
    const current=++version
    return () => current===version
  }
}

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
  activity:{action:typeof events[number],created_at:string}[]
  actions:string[]
  requirement_version:number|null
  requirement_document_id?:number
  requirement_model?:"deepseek-flash"
  requirement_run_id?:number|null
}
const events=["PROJECT_CREATED","REQUIREMENT_STARTED","REQUIREMENT_ANSWERED",
  "SRS_REVISED","SRS_REJECTED","SRS_ACCEPTED"] as const
export type Item={id:string,kind:string,text:string,related_ids:string[]}
type Spec={title:string,scope:string,items:Item[],missing_questions:[]}
type Dispute={before:Spec,draft:Spec,rounds:Array<{
  role:"arch_planner",round:number,candidate_version:number,verdict:"REVISE"|"ESCALATE",
  summary:string,checked_ids:string[],findings:{item_id:string,issue:string,suggestion:string}[]
}>}
export type GateSummary={gate_id:number,run_id:number,gate_kind:"SRS",draft_version:number,status:"PENDING_CONFIRM"}
type Advice={role:"arch_planner",candidate_version:number,round:number,checked_ids:string[],
  verdict:"AGREE"|"REVISE",summary:string}
export type Gate=Omit<GateSummary,"status"> & {
  status:"PENDING_CONFIRM"|"REJECTED"
  draft:Spec,feedback:string|null
  review:{mode:"SAMPLE"|"REAL",author:"req_analyst",before:Spec,rounds:Advice[],feedback:string|null}
}
export type DocumentBody={id:number,version:number,kind:"SRS",title:string,markdown:string}
export type RunReceipt = {run_id:number,mode:"SAMPLE"|"REAL",status:"NEEDS_HUMAN"|"SUCCEEDED"|"RUNNING"|"QUEUED"|"FAILED"}
type Attempt={attempt_no:number,role_code:"req_analyst"|"arch_planner",state:string,
  input_tokens:number|null,output_tokens:number|null,reserved:number,estimated_cny?:string|null}
export type RequirementRun = RunReceipt & {
  input_revision:number, context_run_id:number|null
  model?:"deepseek-flash", error_code?:string|null, attempts?:Attempt[]
  gate?:Gate|null
  result:{missing_questions:string[],answers:{question:string,answer:string}[],dispute?:Dispute}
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
  str(v.initial_requirement) && (v.requirement_version===null ||
    (id(v.requirement_version) && id(v.requirement_document_id) && v.stage!=="REQUIREMENT")) && Array.isArray(v.actions) &&
  v.actions.every(str) && Array.isArray(v.members) && v.members.every(m=>record(m) &&
    id(m.id) && str(m.display_name) && str(m.resource_etag) && (m.role==="LEADER" || m.role==="MEMBER")) &&
  (v.requirement_model===undefined || v.requirement_model==="deepseek-flash") &&
  (v.requirement_run_id===undefined || v.requirement_run_id===null || id(v.requirement_run_id)) &&
  Array.isArray(v.activity) && v.activity.every(a=>record(a) &&
    events.some(action=>action===a.action) &&
    typeof a.created_at==="string" && Number.isFinite(Date.parse(a.created_at))) && project(v)
export const empty = (v:unknown): v is null => v===null
export const receipt = (v:unknown): v is RunReceipt => record(v) && id(v.run_id) &&
  ((v.mode==="SAMPLE" && (v.status==="NEEDS_HUMAN" || v.status==="SUCCEEDED")) ||
    (v.mode==="REAL" && ["NEEDS_HUMAN","SUCCEEDED","QUEUED","RUNNING","FAILED"].some(s=>s===v.status)))
const nonempty=(v:unknown)=>typeof v==="string" && !!v.trim()
const itemIds=["F1","N1","A1","A2"]
function spec(v:unknown,initial=false):v is Spec {
  return record(v) && nonempty(v.title) && nonempty(v.scope) &&
    Array.isArray(v.missing_questions) && v.missing_questions.length===0 &&
    Array.isArray(v.items) && (v.items.length===4 || (initial && v.items.length===3)) &&
    v.items.every((item,i)=>record(item) && item.id===itemIds[i] && nonempty(item.text) &&
      item.kind===["FUNCTIONAL","CONSTRAINT","ACCEPTANCE","ACCEPTANCE"][i] &&
      Array.isArray(item.related_ids) && item.related_ids.length===Math.min(i,2) &&
      item.related_ids.every((ref,j)=>ref===itemIds[j]))
}
const gateIds=(v:Record<string,unknown>)=>v.gate_kind==="SRS" && id(v.gate_id) && id(v.run_id) && id(v.draft_version)
const summaries=(v:unknown):v is GateSummary[]=>Array.isArray(v) && v.length<=1 &&
  v.every(g=>record(g) && gateIds(g) && g.status==="PENDING_CONFIRM" &&
    Object.keys(g).every(k=>["gate_kind","gate_id","run_id","draft_version","status"].includes(k)))
function validGate(v:unknown):v is Gate {
  if(!record(v) || !gateIds(v) || !spec(v.draft) || !record(v.review)) return false
  const r=v.review, rounds=r.rounds
  return ((v.status==="PENDING_CONFIRM" && v.feedback===null) ||
    (v.status==="REJECTED" && nonempty(v.feedback))) &&
    (r.mode==="SAMPLE" || r.mode==="REAL") && r.author==="req_analyst" && spec(r.before,r.mode==="SAMPLE") &&
    (r.feedback===null || nonempty(r.feedback)) &&
    Array.isArray(rounds) && (rounds.length===1 || (rounds.length===2 && (r.mode==="REAL" || r.before.items.length===3))) &&
    rounds.every((a,i)=>record(a) && a.role==="arch_planner" && a.round===i+1 &&
      a.candidate_version===v.draft_version && nonempty(a.summary) &&
      a.verdict===(i===rounds.length-1?"AGREE":"REVISE") &&
      Array.isArray(a.checked_ids) && a.checked_ids.length===(r.mode==="REAL" || i===rounds.length-1?4:3) &&
      a.checked_ids.every((k,j)=>k===itemIds[j]))
}
export const decided=(v:unknown):v is {decision:"REJECT"|"ACCEPT",gate_id:number,draft_version:number}=>
  record(v) && id(v.gate_id) && id(v.draft_version) && id(v.stage_version) &&
  ((v.decision==="ACCEPT" && v.stage==="DESIGN_PLANNING") ||
   (v.decision==="REJECT" && v.stage==="REQUIREMENT"))
const documentBody=(v:unknown):v is DocumentBody=>record(v) && v.kind==="SRS" &&
  id(v.id) && id(v.version) && nonempty(v.markdown) && nonempty(v.title)
const tokens=(n:unknown)=>Number.isSafeInteger(n) && Number(n)>=0
function realRun(v:Record<string,unknown>) {
  return v.model==="deepseek-flash" && (v.status==="FAILED"?nonempty(v.error_code):v.error_code===null) &&
    (v.status!=="SUCCEEDED" || !!v.gate) && Array.isArray(v.attempts) && v.attempts.length<=4 &&
    v.attempts.every((a,i)=>record(a) && a.attempt_no===i+1 && id(a.reserved) &&
      (a.estimated_cny==null || (a.state==="SETTLED" && typeof a.estimated_cny==="string" &&
        /^\d+\.\d{6}$/.test(a.estimated_cny))) &&
      (a.role_code==="req_analyst" || a.role_code==="arch_planner") &&
      (a.state==="SETTLED" ? tokens(a.input_tokens) && tokens(a.output_tokens) :
        ["RESERVED","SENT","UNKNOWN","RELEASED"].some(s=>s===a.state) &&
        a.input_tokens===null && a.output_tokens===null)) &&
    (v.status!=="SUCCEEDED" || (v.attempts.at(-1)?.role_code==="arch_planner" &&
      v.attempts.every(a=>a.state==="SETTLED")))
}
function validDispute(v:unknown):v is Dispute {
  if(!record(v) || !spec(v.before) || !spec(v.draft) || !Array.isArray(v.rounds)) return false
  const rounds=v.rounds
  return (rounds.length===1 || rounds.length===2) && rounds.every((r,i)=>
    record(r) && r.role==="arch_planner" && r.round===i+1 && id(r.candidate_version) &&
    r.candidate_version===rounds[0].candidate_version && nonempty(r.summary) &&
    Array.isArray(r.checked_ids) && r.checked_ids.length===4 && r.checked_ids.every((k,j)=>k===itemIds[j]) &&
    Array.isArray(r.findings) && r.findings.length<=8 &&
    r.findings.every(f=>record(f) && itemIds.some(k=>k===f.item_id) && nonempty(f.issue) && nonempty(f.suggestion)) &&
    ((r.verdict==="ESCALATE" && i===rounds.length-1) ||
     (r.verdict==="REVISE" && rounds.length===2 && r.findings.length>0)))
}
export const requirementRun = (v:unknown): v is RequirementRun => record(v) &&
  id(v.input_revision) && (v.context_run_id===null || id(v.context_run_id)) &&
  record(v.result) && Array.isArray(v.result.missing_questions) &&
  v.result.missing_questions.every(nonempty) && Array.isArray(v.result.answers) &&
  v.result.answers.every(a=>record(a) && nonempty(a.question) && nonempty(a.answer)) &&
  (v.mode!=="REAL" || realRun(v)) &&
  (v.result.dispute===undefined || (v.mode==="REAL" && v.status==="NEEDS_HUMAN" &&
    v.result.missing_questions.length===1 && validDispute(v.result.dispute))) &&
  (v.gate==null?(v.mode==="REAL" ? Number(v.input_revision)>=v.result.answers.length+1 :
    v.input_revision===v.result.answers.length+1):
    (v.status==="SUCCEEDED" && validGate(v.gate) && v.gate.review.mode===v.mode && v.gate.run_id===v.run_id &&
     Number(v.input_revision)>=v.result.answers.length+1)) &&
  (v.context_run_id===null)===(v.input_revision===1) &&
  (v.status==="NEEDS_HUMAN")===(v.result.missing_questions.length>0) && receipt(v)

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

// 请求键仅保留在当前表单内。同一份正文可安全重试。
export function formCommand() {
  const keys=new Map<string,string>()
  return <T extends object>(body:T, csrf:string) => {
    const fingerprint = JSON.stringify(body)
    let key=keys.get(fingerprint)
    if(!key) {
      key=crypto.randomUUID()
      keys.set(fingerprint,key)
    }
    return {body,csrf,key}
  }
}

export function createCommand() {
  const command=formCommand()
  return (draft:Draft,csrf:string)=>command({...draft,title:draft.title.trim()},csrf)
}

export function requirementCommand() {
  const command=formCommand()
  return (context:number|null,answer:string,csrf:string,model?:"deepseek-flash")=>{
    const action="GENERATE_SRS"
    const payload=model?{action,model}:{action}
    if(context===null) return command(payload,csrf)
    const user_input=answer.trim()
    if(!user_input || Array.from(user_input).length>4000) throw new Error("INVALID_INPUT")
    return command({...payload,context_run_id:context,user_input},csrf)
  }
}

export type OverviewData=Detail & {run?:RequirementRun,document?:DocumentBody,summary?:GateSummary}
export async function projectDetail(pid:number):Promise<OverviewData> {
  const path="/api/projects/"+pid
  const data=await request(path,detail)
  if(data.id!==pid) throw new ApiError(502,"INVALID_RESPONSE")
  const rid=data.requirement_run_id
  if(data.requirement_version!==null){
    const doc=await request(path+"/documents/"+data.requirement_document_id,documentBody)
    if(doc.id!==data.requirement_document_id || doc.version!==data.requirement_version)
      throw new ApiError(502,"INVALID_RESPONSE")
    return {...data,document:doc}
  }
  if(data.project_role==="TEACHER" && data.actions.includes("VIEW_GATE_SUMMARY")){
    const [summary]=await request(path+"/gates",summaries)
    return {...data,summary}
  }
  if(!rid) return data
  if(data.project_role!=="LEADER" || data.stage!=="REQUIREMENT" ||
     !data.actions.includes("GENERATE_SRS")) throw new ApiError(502,"INVALID_RESPONSE")
  const run=await request(path+"/agent-runs/"+rid,requirementRun)
  if(run.run_id!==rid) throw new ApiError(502,"INVALID_RESPONSE")
  return {...data,run}
}

export function latestOnly() {
  let version=0
  return () => {
    const current=++version
    return () => current===version
  }
}

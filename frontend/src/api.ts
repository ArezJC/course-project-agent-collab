export type Account = "STUDENT" | "TEACHER" | "ADMIN"
export type Role = "LEADER" | "MEMBER" | "TEACHER"
export const stages = ["REQUIREMENT","DESIGN_PLANNING","DEVELOPMENT","QA_ACCEPTANCE","ARCHIVED"] as const
export type Stage = typeof stages[number]
export type Session = {
  user: {id:number, display_name:string, username:string, role:Account, can_create_course:boolean}
  csrf_token:string
  demo:boolean
}
export type Course = {id:number, name:string, term:string, can_create:boolean}
export type Project = {
  id:number, course_id:number, title:string, project_role:Role, stage:Stage, stage_version:number
}
export type Detail = Project & {
  origin?:Origin|null
  initial_requirement:string
  assistance_policy?:"OFF"|"SCAFFOLD_ONLY"|"FULL"
  members:{id:number, display_name:string, role:"LEADER"|"MEMBER", resource_etag:string}[]
  activity:{action:typeof events[number],created_at:string}[]
  actions:string[]
  requirement_version:number|null
  requirement_document_id?:number
  supervision_model?:"deepseek-flash"
  delivery_model?:"deepseek-flash"
  requirement_model?:"deepseek-flash"
  requirement_run_id?:number|null
  planning?:Planning|null
}
const events=["REPOSITORY_BOUND","REPOSITORY_REVOKED","SNAPSHOT_VERIFIED","PLAN_CREATED","PLAN_REVISED","PLAN_ACCEPTED","PLAN_REJECTED","PROJECT_CREATED","REQUIREMENT_STARTED","REQUIREMENT_ANSWERED","REQUIREMENT_RETRIED",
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
  progress?:{revision:number,next:string,round:number,checked:number,batches:number}|null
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
  typeof v.user.can_create_course==="boolean" && (!v.user.can_create_course || v.user.role==="TEACHER") &&
  typeof v.csrf_token==="string" && !!v.csrf_token && typeof v.demo==="boolean"
export const courses = (v:unknown): v is Course[] => Array.isArray(v) &&
  v.every(c=>record(c) && id(c.id) && str(c.name) && str(c.term) && typeof c.can_create==="boolean")
export const project = (p:unknown): p is Project => record(p) && id(p.id) && id(p.course_id) &&
  str(p.title) && stages.some(s=>s===p.stage) && id(p.stage_version) &&
  ["LEADER","MEMBER","TEACHER"].some(r=>r===p.project_role)
export const list = (v:unknown): v is Project[] => Array.isArray(v) && v.every(project)
export const detail = (v:unknown): v is Detail => record(v) &&
  (v.assistance_policy===undefined || ["OFF","SCAFFOLD_ONLY","FULL"].some(mode=>v.assistance_policy===mode)) &&
  (v.origin==null || validOrigin(v.origin)) && str(v.initial_requirement) && (v.requirement_version===null ||
    (id(v.requirement_version) && id(v.requirement_document_id) && v.stage!=="REQUIREMENT")) && Array.isArray(v.actions) &&
  v.actions.every(str) && Array.isArray(v.members) && v.members.every(m=>record(m) &&
    id(m.id) && str(m.display_name) && str(m.resource_etag) && (m.role==="LEADER" || m.role==="MEMBER")) &&
  (v.planning==null || validPlanning(v.planning,v.project_role,v.stage)) &&
  (v.supervision_model===undefined || v.supervision_model==="deepseek-flash") &&
  (v.delivery_model===undefined || v.delivery_model==="deepseek-flash") &&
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
  if(!record(v) || !nonempty(v.title) || !nonempty(v.scope) ||
    !Array.isArray(v.missing_questions) || v.missing_questions.length || !Array.isArray(v.items))return false
  const count=initial && v.items[3]?.id!=="A2"?3:4
  return v.items.length>=count && v.items.length<=count+32 &&
    v.items.every((item,i)=>record(item) && item.id===(i<count?itemIds[i]:"C"+(i-count+1)) && nonempty(item.text) &&
      item.kind===(i===0?"FUNCTIONAL":i===1?"CONSTRAINT":"ACCEPTANCE") &&
      Array.isArray(item.related_ids) && item.related_ids.length===Math.min(i,2) &&
      item.related_ids.every((ref,j)=>ref===itemIds[j]))
}
const gateIds=(v:Record<string,unknown>)=>v.gate_kind==="SRS" && id(v.gate_id) && id(v.run_id) && id(v.draft_version)
const summaries=(v:unknown):v is GateSummary[]=>Array.isArray(v) && v.length<=1 &&
  v.every(g=>record(g) && gateIds(g) && g.status==="PENDING_CONFIRM" &&
    Object.keys(g).every(k=>["gate_kind","gate_id","run_id","draft_version","status"].includes(k)))
function validGate(v:unknown):v is Gate {
  if(!record(v) || !gateIds(v) || !spec(v.draft) || !record(v.review)) return false
  const draft=v.draft,r=v.review, rounds=r.rounds
  return ((v.status==="PENDING_CONFIRM" && v.feedback===null) ||
    (v.status==="REJECTED" && nonempty(v.feedback))) &&
    (r.mode==="SAMPLE" || r.mode==="REAL") && r.author==="req_analyst" && spec(r.before,r.mode==="SAMPLE") &&
    (r.feedback===null || nonempty(r.feedback)) &&
    Array.isArray(rounds) && (rounds.length===1 || (rounds.length===2 && (r.mode==="REAL" || !r.before.items.some(i=>i.id==="A2")))) &&
    rounds.every((a,i)=>record(a) && a.role==="arch_planner" && a.round===i+1 &&
      a.candidate_version===v.draft_version && nonempty(a.summary) &&
      a.verdict===(i===rounds.length-1?"AGREE":"REVISE") &&
      Array.isArray(a.checked_ids) && a.checked_ids.length===draft.items.length-(r.mode==="SAMPLE" && i!==rounds.length-1?1:0) &&
      a.checked_ids.every((k,j)=>k===draft.items[j+(r.mode==="SAMPLE" && i!==rounds.length-1 && j>=3?1:0)]?.id))
}
export const decided=(v:unknown):v is {decision:"REJECT"|"ACCEPT",gate_id:number,draft_version:number}=>
  record(v) && id(v.gate_id) && id(v.draft_version) && id(v.stage_version) &&
  ((v.decision==="ACCEPT" && v.stage==="DESIGN_PLANNING") ||
   (v.decision==="REJECT" && v.stage==="REQUIREMENT"))
const documentBody=(v:unknown):v is DocumentBody=>record(v) && v.kind==="SRS" &&
  id(v.id) && id(v.version) && nonempty(v.markdown) && nonempty(v.title)
const tokens=(n:unknown)=>Number.isSafeInteger(n) && Number(n)>=0
function graphProgress(v:Record<string,unknown>,attempts:unknown[]){
  const p=v.progress
  if(p==null)return true
  if(!record(p) || p.revision!==v.input_revision || !nonempty(p.next) ||
    !tokens(p.round) || Number(p.round)>2 || !tokens(p.batches) || Number(p.batches)>4 ||
    (p.round===0)!==(p.batches===0) || !tokens(p.checked) || !Array.isArray(p.completed))return false
  const seen=new Set<string>()
  let checked=0
  for(const step of p.completed){
    if(!record(step) || !id(step.attempt) || !id(step.round) || !tokens(step.batch))return false
    const attempt=attempts[Number(step.attempt)-1]
    const key=step.node+"/"+step.round+"/"+step.batch
    if(!record(attempt) || attempt.state!=="SETTLED" || attempt.role_code!==step.role ||
      key!==attempt.node_key || seen.has(key))return false
    seen.add(key)
    if(step.node==="check"){
      if(step.role!=="arch_planner" || !id(step.batch) || Number(step.batch)>Number(p.batches) ||
        Number(step.round)>Number(p.round))return false
      if(step.round===p.round)checked++
    }else if(step.role!=="req_analyst" || step.batch!==0 ||
      !["ask","draft","revise"].some(name=>name===step.node))return false
  }
  return p.checked===checked && (v.status!=="SUCCEEDED" || (p.next==="end" && checked>0 &&
    checked===p.batches && (p.round!==2 || p.completed.filter(s=>s.node==="check" && s.round===1).length===p.batches)))
}

function realRun(v:Record<string,unknown>) {
  return v.model==="deepseek-flash" && (v.status==="FAILED"?nonempty(v.error_code):v.error_code===null) &&
    (v.status!=="SUCCEEDED" || !!v.gate) && Array.isArray(v.attempts) && v.attempts.length<=4 && graphProgress(v,v.attempts) &&
    v.attempts.every((a,i)=>record(a) && a.attempt_no===i+1 && id(a.reserved) &&
      (a.estimated_cny==null || (a.state==="SETTLED" && typeof a.estimated_cny==="string" &&
        /^\d+\.\d{6}$/.test(a.estimated_cny))) &&
      (a.role_code==="req_analyst" || a.role_code==="arch_planner") &&
      (a.state==="SETTLED" ? tokens(a.input_tokens) && tokens(a.output_tokens) :
        ["RESERVED","SENT","UNKNOWN","RELEASED"].some(s=>s===a.state) &&
        a.input_tokens===null && a.output_tokens===null)) &&
    (v.status!=="SUCCEEDED" || (v.attempts.at(-1)?.role_code==="arch_planner" &&
      v.attempts.every((a,i,all)=>a.state==="SETTLED" || (a.state==="RELEASED" &&
        a.outcome==="NOT_SENT" && nonempty(a.node_key) && all.slice(i+1).some(b=>b.state==="SETTLED" &&
          b.node_key===a.node_key && b.role_code===a.role_code)))))
}
function validDispute(v:unknown):v is Dispute {
  if(!record(v) || !spec(v.before) || !spec(v.draft) || !Array.isArray(v.rounds)) return false
  const ids=v.draft.items.map(item=>item.id),rounds=v.rounds
  return (rounds.length===1 || rounds.length===2) && rounds.every((r,i)=>
    record(r) && r.role==="arch_planner" && r.round===i+1 && id(r.candidate_version) &&
    r.candidate_version===rounds[0].candidate_version && nonempty(r.summary) &&
    Array.isArray(r.checked_ids) && r.checked_ids.length===ids.length && r.checked_ids.every((k,j)=>k===ids[j]) &&
    Array.isArray(r.findings) && r.findings.length<=8 &&
    r.findings.every(f=>record(f) && ids.some(k=>k===f.item_id) && nonempty(f.issue) && nonempty(f.suggestion)) &&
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

type Write = {body?:object, csrf?:string, key?:string,method?:"PUT"|"DELETE"|"PATCH",etag?:string}
export async function request<T>(path:string, valid:(v:unknown)=>v is T, write?:Write):Promise<T> {
  if (!/^\/api\/[a-zA-Z0-9_/?=&-]+$/.test(path) &&
      !/^\/api\/admin\/(?:users|colleges|majors|classes|agents|health|usage|logs|audit-events)(?:\/[a-z_0-9]+)*\?[a-zA-Z0-9_+.%=&*-]+$/.test(path) &&
      !/^\/api\/projects\/\d+\/(statistics|timeline)\?at=[0-9T:.Z-]+$/.test(path)) throw new Error("Invalid endpoint")
  const headers = new Headers()
  if(write) {
    headers.set("X-Requested-With","cpac")
    if(write.body && !(write.body instanceof FormData)) headers.set("Content-Type","application/json")
    if(write.csrf) headers.set("X-CSRF-Token",write.csrf)
    if(write.etag) headers.set(write.etag==="*" ? "If-None-Match":"If-Match",write.etag)
    if(write.key) headers.set("Idempotency-Key",write.key)
  }
  const response = await fetch(path, {
    headers, method:write ? write.method ?? "POST":"GET", credentials:"same-origin", redirect:"error",
    body:write?.body instanceof FormData ? write.body : JSON.stringify(write?.body),
    signal:AbortSignal.timeout(/(repository|start|refs|submissions)/.test(path) ? 35000 : 15000),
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

export type PlanTask={
  id:string,title:string,type:"SOURCE"|"REPORT",delivery:string,hours:number,skills:string[],
  assignee_id:number|null,due_at:string,
  dependencies:{task_id:string,kind:"HARD"|"SOFT",contract_ref:string|null}[],
  checks:{id:string,item_id:string,text:string,contribution:string}[]
}
export type Plan={architecture:string,interface:string,contract_ref:string,tasks:PlanTask[]}
type Round={role:"req_analyst",candidate_version:number,round:number,verdict:"AGREE"|"REVISE",
  batches:{batch:number,checked_ids:string[],missing:string[],verdict:"AGREE"|"REVISE"}[]}
type PlanOpinion={checked_ids:string[],summary:string,verdict:"AGREE"|"REVISE"|"ESCALATE"}
export type Planning={
  model?:"deepseek-flash"
  pending_version?:number,published?:Plan,version?:number,documents?:{kind:string,id:number}[],
  team?:{id:number,capacity:number,skills:string[]}[],criteria?:Record<string,string>,
  run?:null|{run_id:number,input_revision:number,mode:"REAL",status:"QUEUED"|"RUNNING"|"FAILED",
    gate_id:null,gate_status:null,feedback:null,result:{draft?:never}}|
    {run_id:number,input_revision:number,mode?:"REAL"|"SAMPLE",status:"SUCCEEDED"|"NEEDS_HUMAN",
    gate_id:number|null,gate_status:"PENDING_CONFIRM"|"REJECTED"|null,feedback:string|null,
    result:{draft:Plan,errors:string[],review:{before:Plan,rounds:Round[],opinions?:PlanOpinion[][]}}}
}

function validPlan(v:unknown):v is Plan {
  return record(v) && nonempty(v.architecture) && nonempty(v.interface) && nonempty(v.contract_ref) &&
    Array.isArray(v.tasks) && v.tasks.length>0 && v.tasks.every(a=>record(a) &&
      nonempty(a.id) && nonempty(a.title) && nonempty(a.delivery) && ["SOURCE","REPORT"].some(x=>x===a.type) &&
      Array.isArray(a.skills) && a.skills.every(nonempty) && typeof a.hours==="number" && id(a.hours) && a.hours>=2 && a.hours<=8 &&
      (a.assignee_id===null || id(a.assignee_id)) && nonempty(a.due_at) &&
      Array.isArray(a.dependencies) && a.dependencies.every(d=>record(d) && nonempty(d.task_id) &&
        (d.kind==="HARD" || d.kind==="SOFT") && (d.contract_ref===null || nonempty(d.contract_ref))) &&
      Array.isArray(a.checks) && a.checks.length>0 && a.checks.every(c=>record(c) &&
        nonempty(c.id) && nonempty(c.item_id) && nonempty(c.text) && nonempty(c.contribution)))
}

export function validPlanning(v:unknown,role:unknown,stage:unknown):v is Planning {
  if(!record(v))return false
  if(stage!=="DESIGN_PLANNING")return stage!=="REQUIREMENT" && id(v.version) && validPlan(v.published) &&
    v.run===undefined && Array.isArray(v.documents) && v.documents.length===2 &&
    v.documents.every(d=>record(d) && id(d.id) && (d.kind==="ARCHITECTURE" || d.kind==="WBS"))
  if(role==="TEACHER")return id(v.pending_version) && Object.keys(v).length===1
  if(role!=="LEADER" || !record(v.criteria) || !Object.values(v.criteria).every(nonempty) ||
    !Array.isArray(v.team) || !v.team.every(m=>record(m) && id(m.id) && tokens(m.capacity) &&
      Array.isArray(m.skills) && m.skills.every(nonempty))) return false
  if(v.model!==undefined && v.model!=="deepseek-flash")return false
  const run=v.run, ids=Object.keys(v.criteria)
  if(record(run) && run.mode!==undefined && run.mode!=="REAL" && run.mode!=="SAMPLE")return false
  if(record(run) && run.mode==="REAL" && ["QUEUED","RUNNING","FAILED"].some(s=>s===run.status)){
    return id(run.run_id) && id(run.input_revision) && run.gate_id===null && run.gate_status===null &&
      record(run.result) && run.result.draft===undefined
  }
  if(run===null)return true
  if(!record(run) || !id(run.run_id) || !id(run.input_revision) || !record(run.result) ||
    !validPlan(run.result.draft) || !Array.isArray(run.result.errors) || !run.result.errors.every(nonempty) ||
    !record(run.result.review) || !validPlan(run.result.review.before))return false
  const rounds=run.result.review.rounds, opinions=run.result.review.opinions
  if(run.mode==="REAL" && (run.result.review.mode!=="REAL" || !Array.isArray(opinions) ||
    !Array.isArray(rounds) || opinions.length!==rounds.length))return false
  if(run.mode!=="REAL" && (opinions!==undefined || run.result.review.mode==="REAL"))return false
  if(!Array.isArray(rounds) || rounds.length<1 || rounds.length>2)return false
  for(const [i,r] of rounds.entries()){
    if(!record(r) || r.role!=="req_analyst" || r.round!==i+1 || r.candidate_version!==run.input_revision ||
      !Array.isArray(r.batches) || !r.batches.length || r.batches.length!==Math.ceil(ids.length/8))return false
    const batchOpinions=Array.isArray(opinions)?opinions[i]:undefined
    if(run.mode==="REAL" && (!Array.isArray(batchOpinions) || batchOpinions.length!==r.batches.length))return false
    const checked:string[]=[]
    let missing=false
    for(const [j,b] of r.batches.entries()){
      if(!record(b) || b.batch!==j+1 || !Array.isArray(b.checked_ids) || !b.checked_ids.length ||
        !b.checked_ids.every(nonempty) || b.checked_ids.length>8 ||
        (j<r.batches.length-1 && b.checked_ids.length!==8) || !Array.isArray(b.missing) ||
        b.missing.some(k=>!Array.isArray(b.checked_ids) || !b.checked_ids.includes(k)) ||
        b.verdict!==(b.missing.length?"REVISE":"AGREE"))return false
      if(run.mode==="REAL"){
        const opinion=batchOpinions[j]
        if(!record(opinion) || !nonempty(opinion.summary) ||
          JSON.stringify(opinion.checked_ids)!==JSON.stringify(b.checked_ids) ||
          !["AGREE","REVISE","ESCALATE"].some(value=>value===opinion.verdict) ||
          (run.status==="SUCCEEDED" && i===rounds.length-1 && opinion.verdict!=="AGREE"))return false
      }
      checked.push(...b.checked_ids)
      missing ||= b.missing.length>0
    }
    if(r.verdict!==(missing?"REVISE":"AGREE") || checked.length!==ids.length ||
      new Set(checked).size!==ids.length || !ids.every(k=>checked.includes(k)))return false
  }
  if(run.status==="NEEDS_HUMAN")return run.gate_id===null && run.gate_status===null && run.result.errors.length>0
  return run.status==="SUCCEEDED" && id(run.gate_id) && !run.result.errors.length &&
    rounds.at(-1).verdict==="AGREE" && ((run.gate_status==="PENDING_CONFIRM" && run.feedback===null) ||
      (run.gate_status==="REJECTED" && nonempty(run.feedback)))
}

export function planDecision(v:unknown):v is {gate_id:number,draft_version:number,decision:string} {
  return record(v) && id(v.gate_id) && id(v.draft_version) && id(v.stage_version) &&
    ((v.decision==="ACCEPT" && v.stage==="DEVELOPMENT" && v.plan_version===v.draft_version && id(v.task_count)) ||
     (v.decision==="REJECT" && v.stage==="DESIGN_PLANNING"))
}

type SnapshotJob={job_id:number,binding_version:number,branch:string,sha:string,
  status:"QUEUED"|"RUNNING"|"FAILED"|"STALE"|"SUCCEEDED",error_code:string|null,
  sha256:string|null,size_bytes:number|null}
type Platform="GITHUB"|"GITEE"
const platform=(v:unknown):v is Platform=>v==="GITHUB" || v==="GITEE"
export type Repository={target:string|null,target_platform?:Platform,binding:null|{
  platform:Platform,pushes?:{verified:number,unknown:number},
  repository:string,version:number,resource_etag:string,default_branch:string,read_only:true
},jobs:SnapshotJob[]}
export type Refs={version:number,default_branch:string,heads:Record<string,string>}
const gitSha=(v:unknown)=>typeof v==="string" && /^[a-f0-9]{40}$/.test(v)
export const refs=(v:unknown):v is Refs=>record(v) && id(v.version) && record(v.heads) &&
  typeof v.default_branch==="string" && gitSha(v.heads[v.default_branch]) && Object.values(v.heads).every(gitSha)
export const grant=(v:unknown):v is {authorization_id:string}=>record(v) &&
  typeof v.authorization_id==="string" && /^[0-9a-f]{32}$/.test(v.authorization_id)
export const queued=(v:unknown):v is {job_id:number}=>record(v) && id(v.job_id)
export const repository=(v:unknown):v is Repository=>record(v) && (v.target===null || nonempty(v.target)) &&
  (v.target_platform===undefined || platform(v.target_platform)) &&
  (v.binding===null || (record(v.binding) && v.binding.read_only===true && platform(v.binding.platform) &&
    (v.binding.pushes===undefined || (record(v.binding.pushes) && tokens(v.binding.pushes.verified) &&
      tokens(v.binding.pushes.unknown))) &&
    nonempty(v.binding.repository) && nonempty(v.binding.default_branch) && id(v.binding.version) &&
    typeof v.binding.resource_etag==="string" && /^"repository-\d+-\d+"$/.test(v.binding.resource_etag))) &&
  Array.isArray(v.jobs) && v.jobs.every(j=>record(j) && id(j.job_id) && id(j.binding_version) &&
    nonempty(j.branch) && gitSha(j.sha) && typeof j.status==="string" && (j.status==="SUCCEEDED" ?
      typeof j.sha256==="string" && /^[a-f0-9]{64}$/.test(j.sha256) && id(j.size_bytes) && j.error_code===null :
      j.sha256===null && j.size_bytes===null && ((["RUNNING","QUEUED"].includes(j.status) && j.error_code===null)
        || (["FAILED","STALE"].includes(j.status) && nonempty(j.error_code)))))

export type Policy={mode:"OFF"|"FULL"|"SCAFFOLD_ONLY",resource_etag:string}
export type Profile={weekly_hours:number,skills:string[],resource_etag:string}
export type Enrollment={user_id:number,display_name:string,active:boolean,can_create:boolean,resource_etag:string}
export type Transfer={id:number,previous_id:number,target_id:number}
export type Work={
  task_id:string,title:string,task_type:"SOURCE"|"REPORT",hours:number,delivery:string,due_at:string,
  task_version:number,status:string,assignee_id:number|null,resource_etag:string,start_sha:string|null,
  dependencies:{kind:"HARD"|"SOFT",predecessor:string,contract_ref:string|null,blocks_start:boolean,blocks_submit:boolean}[],
  checks:{check_id:string,check_text:string}[],start_blocked:boolean,submit_blocked:boolean
}
const tag=(v:unknown)=>typeof v==="string" && /^"[a-z]+(?:-\d+)+(?:-T\d+-\d+)?"$/.test(v)
export const policy=(v:unknown):v is Policy=>record(v) && tag(v.resource_etag) &&
  (v.mode==="OFF" || v.mode==="SCAFFOLD_ONLY" || v.mode==="FULL")
export const profile=(v:unknown):v is Profile=>record(v) && tag(v.resource_etag) && tokens(v.weekly_hours) &&
  Number(v.weekly_hours)<=168 && Array.isArray(v.skills) && v.skills.every(nonempty)
export const roster=(v:unknown):v is Enrollment[]=>Array.isArray(v) && v.every(m=>record(m) &&
  tag(m.resource_etag) && id(m.user_id) && nonempty(m.display_name) &&
  typeof m.active==="boolean" && typeof m.can_create==="boolean")
export const transfer=(v:unknown):v is Transfer|null=>v===null || (record(v) && id(v.id) && id(v.target_id) && id(v.previous_id))
export const started=(v:unknown):v is {task_version:number,start_sha:string|null}=>record(v) &&
  id(v.task_version) && (v.start_sha===null || gitSha(v.start_sha))
export const work=(v:unknown):v is Work[]=>Array.isArray(v) && v.every(a=>record(a) &&
  typeof a.task_id==="string" && /^T[1-9]\d*$/.test(a.task_id) && nonempty(a.title) &&
  id(a.task_version) && id(a.hours) && tag(a.resource_etag) && (a.task_type==="SOURCE" || a.task_type==="REPORT") &&
  (a.start_sha===null || gitSha(a.start_sha)) && (a.assignee_id===null || id(a.assignee_id)) &&
  nonempty(a.delivery) && nonempty(a.due_at) && typeof a.status==="string" &&
  ["TODO","IN_PROGRESS","REJECTED","PENDING_REVIEW","DONE"].includes(a.status) &&
  Array.isArray(a.dependencies) && a.dependencies.every(d=>record(d) && nonempty(d.predecessor) &&
    (d.kind==="HARD" || d.kind==="SOFT") && typeof d.blocks_start==="boolean" && typeof d.blocks_submit==="boolean") &&
  a.start_blocked===a.dependencies.some(d=>d.blocks_start) && a.submit_blocked===a.dependencies.some(d=>d.blocks_submit) &&
  Array.isArray(a.checks) && a.checks.every(c=>record(c) && nonempty(c.check_id) && nonempty(c.check_text)))

export type Reference={reference:string,explanation:string,verification:string,check_id?:string}
export const assistance=(v:unknown):v is {level:"FULL"|"SCAFFOLD_ONLY",result:Reference}=>record(v) &&
  v.action==="ASSIST" && (v.level==="FULL" || v.level==="SCAFFOLD_ONLY") &&
  record(v.result) && (v.result.check_id===undefined || nonempty(v.result.check_id)) && nonempty(v.result.reference) && str(v.result.explanation) && str(v.result.verification)
type DeliveryRun=RunReceipt & {action:"ASSIST"|"REVIEW_REPORT",error_code:string|null,result:unknown}
export const deliveryRun=(v:unknown):v is DeliveryRun=>record(v) && v.mode==="REAL" &&
  (v.action==="ASSIST" || v.action==="REVIEW_REPORT") && v.status!=="NEEDS_HUMAN" &&
  (v.status==="FAILED"?nonempty(v.error_code):v.error_code===null) &&
  (v.status==="SUCCEEDED"?(v.action==="ASSIST"?record(v.result) && nonempty(v.result.check_id) &&
    assistance(v) && v.level==="FULL":record(v.result) && Array.isArray(v.result.findings)):
    v.result===null) && receipt(v)

export async function awaitDelivery(path:string,run:RunReceipt,action:DeliveryRun["action"],valid:()=>boolean){
  return pollAdvice(path,run,action,valid,deliveryRun)
}
type SupervisionAction="EXPLAIN_RISKS"|"WEEKLY_BRIEF"|"ASSESS_ACCEPTANCE"
type SupervisionRun=RunReceipt & {action:SupervisionAction,document_id:number|null,error_code:string|null}
export const supervisionRun=(v:unknown):v is SupervisionRun=>record(v) && v.mode==="REAL" &&
  (v.action==="EXPLAIN_RISKS" || v.action==="WEEKLY_BRIEF" || v.action==="ASSESS_ACCEPTANCE") &&
  v.status!=="NEEDS_HUMAN" && (v.status==="FAILED"?nonempty(v.error_code):v.error_code===null) &&
  (v.action==="WEEKLY_BRIEF" && v.status==="SUCCEEDED"?id(v.document_id):v.document_id===null) && receipt(v)
export async function supervise(base:string,body:{action:SupervisionAction,model:string,stage_version:number,
  acceptance_round_id?:number},csrf:string,command:ReturnType<typeof formCommand>,valid:()=>boolean){
  const path=base+"/agent-runs"
  const run=await request(path,receipt,command(body,csrf))
  return pollAdvice(path,run,body.action,valid,supervisionRun)
}
async function pollAdvice<T extends DeliveryRun|SupervisionRun>(path:string,run:RunReceipt,action:T["action"],
  valid:()=>boolean,check:(v:unknown)=>v is T){
  if(run.mode!=="REAL")throw new ApiError(502,"INVALID_RESPONSE")
  const until=Date.now()+185000
  while(valid()){
    const response=await request(path+"/"+run.run_id,check)
    if(!valid())return
    if(response.run_id!==run.run_id || response.action!==action)throw new ApiError(502,"INVALID_RESPONSE")
    if(response.status==="SUCCEEDED")return response
    if(response.status==="FAILED")throw new ApiError(409,response.error_code!)
    if(Date.now()>=until)throw new ApiError(408,"DEADLINE_EXCEEDED")
    await new Promise(resolve=>setTimeout(resolve,1000))
  }
}
export const selection=(v:unknown):v is {repo_binding_version:number,repository:string,heads:Record<string,string>} =>
  record(v) && id(v.repo_binding_version) && nonempty(v.repository) && record(v.heads) && Object.values(v.heads).every(gitSha)
export const submitted=(v:unknown):v is {submission_id:number}=>record(v) && id(v.submission_id)
type Finding={check_id:string,observation:"SUPPORT"|"CONTRADICT"|"UNKNOWN",section:string,
  position:number,reason:string,suggestion:string}
type ReportAdvice={run_id:number,findings:Finding[]}
function validFindings(e:Record<string,unknown>){
  const a=e.advice,checks=e.checks,locations=e.locations
  if(a===undefined)return true
  return (e.unit==="paragraph" || e.unit==="page") && record(a) && id(a.run_id) && Array.isArray(a.findings) && a.findings.length>0 &&
    Array.isArray(checks) && a.findings.length===checks.length && record(locations) &&
    a.findings.every((f,i)=>record(f) && f.check_id===checks[i]?.check_id &&
      ["SUPPORT","CONTRADICT","UNKNOWN"].some(v=>v===f.observation) &&
      str(f.section) && id(f.position) && locations[f.section]===f.position &&
      nonempty(f.reason) && nonempty(f.suggestion))
}
type Evidence={id:string,rule:string,advice?:ReportAdvice,uncertain?:boolean,checks:{check_id:string,item_id:string,check_text:string,observation:"UNKNOWN"}[],path?:string,lines?:number[],unit?:string,locations?:Record<string,number>}
type Appeal={appeal_id:number,status:"PENDING"|"ACCEPTED"|"REJECTED"|"SUPERSEDED",reason:string,reply:string|null,sha256:string}
export const appealReceipt=(v:unknown):v is Pick<Appeal,"appeal_id"|"status">=>record(v) &&
  id(v.appeal_id) && ["PENDING","ACCEPTED","REJECTED","SUPERSEDED"].some(s=>s===v.status)
export type ReviewRound={
  appeal?:Appeal|null,
  submission_id:number,version_no:number,actor_id:number,review_round:number,review_status:string,
  reason:string,format:string,sha256:string,sha:string|null,branch:string|null,withdrawn:boolean,
  evidence:Evidence[],comparison:{available:boolean,base_sha:string|null,added?:string[],removed?:string[],modified?:string[]}|null
}
export type History={rounds:ReviewRound[],job:{job_id:number,status:string,error_code:string|null}|null}
function comparison(v:unknown){
  return v===null || (record(v) && typeof v.available==="boolean" &&
    (v.base_sha===null || gitSha(v.base_sha)) && (!v.available ||
      [v.added,v.removed,v.modified].every(a=>Array.isArray(a) && a.every(str))))
}
export const history=(v:unknown):v is History=>record(v) && Array.isArray(v.rounds) &&
  (v.job===null || (record(v.job) && id(v.job.job_id) && str(v.job.status) &&
    (v.job.error_code===null || str(v.job.error_code)))) &&
  v.rounds.every(r=>record(r) && id(r.submission_id) && id(r.version_no) && id(r.actor_id) &&
    id(r.review_round) && str(r.review_status) && ["QUEUED","INCONCLUSIVE","PASS","FAIL"].includes(r.review_status) &&
    str(r.reason) && typeof r.withdrawn==="boolean" && str(r.sha256) && /^[0-9a-f]{64}$/.test(r.sha256) &&
    (r.format==="zip"?gitSha(r.sha) && str(r.branch):["pdf","docx"].some(k=>k===r.format) && r.sha===null) &&
    (r.appeal==null || (record(r.appeal) && nonempty(r.appeal.reason) &&
      (r.appeal.reply===null || nonempty(r.appeal.reply)) && str(r.appeal.sha256) &&
      /^[a-f0-9]{64}$/.test(r.appeal.sha256) && appealReceipt(r.appeal))) &&
    comparison(r.comparison) && Array.isArray(r.evidence) && r.evidence.every(e=>record(e) && nonempty(e.id) &&
      validFindings(e) && nonempty(e.rule) && Array.isArray(e.checks) && e.checks.every(c=>record(c) && nonempty(c.check_id) &&
        nonempty(c.item_id) && nonempty(c.check_text) && c.observation==="UNKNOWN") &&
      (e.path===undefined || str(e.path)) && (e.lines===undefined || (Array.isArray(e.lines) && e.lines.every(id))) &&
      (e.locations===undefined || (record(e.locations) && Object.values(e.locations).every(id)))))

const instant=(v:unknown)=>str(v) && v.endsWith("Z") && Number.isFinite(Date.parse(v))
const optionalId=(v:unknown)=>v===null || id(v)
const taskCode=(v:unknown)=>str(v) && /^T[1-9]\d*$/.test(v)
export type Risk={id:number,task_id:string,kind:"BLOCKED"|"OVERDUE"|"DUE",advice:string|null,
  opened_at:string,created_at:string,facts:{version:number,status:string,due_at:string|null,
    assignee_id:number|null,blocked_by:string[]}}
type RiskAdvice={risk_id:number,advice:string}
type Supervision={run_id:number,explanations:RiskAdvice[],consultations?:RiskAdvice[]}
export type Scan={checked_at:string|null,failed_at:string|null,risks:Risk[],supervision?:Supervision}
function adviceMatches(rows:unknown,risks:Risk[]){
  return Array.isArray(rows) && rows.length===risks.length &&
    new Set(rows.map(r=>r?.risk_id)).size===rows.length && rows.every(r=>record(r) &&
      nonempty(r.advice) && risks.some(item=>item.id===r.risk_id))
}
export const scan=(v:unknown):v is Scan=>record(v) && (v.checked_at===null || instant(v.checked_at)) &&
  (v.failed_at===null || instant(v.failed_at)) && Array.isArray(v.risks) &&
  (v.checked_at!==null || !v.risks.length) && v.risks.every(r=>record(r) && id(r.id) && taskCode(r.task_id) &&
    (r.kind==="BLOCKED" || r.kind==="OVERDUE" || r.kind==="DUE") && (r.advice===null || nonempty(r.advice)) &&
    instant(r.opened_at) && instant(r.created_at) && record(r.facts) && id(r.facts.version) &&
    nonempty(r.facts.status) && optionalId(r.facts.assignee_id) && (r.facts.due_at===null || instant(r.facts.due_at)) &&
    Array.isArray(r.facts.blocked_by) && r.facts.blocked_by.every(taskCode)) &&
  (v.supervision===undefined || (record(v.supervision) && id(v.supervision.run_id) &&
    adviceMatches(v.supervision.explanations,v.risks) &&
    adviceMatches(v.supervision.consultations??[],v.risks.filter(r=>r.kind==="BLOCKED"))))
export const inspected=(v:unknown):v is {checked_at:string,changes:number}=>record(v) &&
  instant(v.checked_at) && tokens(v.changes)
export const brief=(v:unknown):v is {run_id:number,document_id:number}=>record(v) && id(v.run_id) &&
  id(v.document_id) && v.status==="SUCCEEDED" && (v.mode==="SAMPLE" || v.mode==="REAL")
export type Stats={at:string,task_count:number,hours:number,on_time:number,members:{
  id:number,display_name:string,accepted:number,on_time:number,hours:number,active_events:number,
  assisted:number,assist_rate:number|null,tasks:{task_id:string,hours:number,assisted:boolean,on_time:boolean}[]
}[]}
export const stats=(v:unknown):v is Stats=>record(v) && instant(v.at) && tokens(v.task_count) &&
  tokens(v.hours) && tokens(v.on_time) && Array.isArray(v.members) && v.members.every(m=>record(m) &&
    id(m.id) && nonempty(m.display_name) && tokens(m.accepted) && tokens(m.hours) && tokens(m.active_events) &&
    tokens(m.assisted) && tokens(m.on_time) && Array.isArray(m.tasks) && m.tasks.length===m.accepted &&
    m.tasks.every(a=>record(a) && taskCode(a.task_id) && id(a.hours) &&
      typeof a.assisted==="boolean" && typeof a.on_time==="boolean") &&
    m.tasks.filter(a=>a.assisted).length===m.assisted && m.tasks.filter(a=>a.on_time).length===m.on_time &&
    m.tasks.reduce((n,a)=>n+a.hours,0)===m.hours && new Set(m.tasks.map(a=>a.task_id)).size===m.accepted &&
    (m.accepted===0?m.assist_rate===null:m.assist_rate===Number(m.assisted)/Number(m.accepted)))
export type Entry={id:string,track:"USER"|"SYSTEM",actor_id:number|null,action:string,
  created_at:string,detail:Record<string,unknown> & {document_id?:number}}
export const timeline=(v:unknown):v is Entry[]=>Array.isArray(v) && v.every(e=>record(e) &&
  nonempty(e.id) && nonempty(e.action) && instant(e.created_at) && record(e.detail) &&
  (e.detail.document_id===undefined || id(e.detail.document_id)) &&
  (e.track==="USER"?id(e.actor_id):e.track==="SYSTEM" && e.actor_id===null))
export const kinds=["SRS","ARCHITECTURE","WBS","REVIEW","WEEKLY","ACCEPTANCE"] as const
export type Publication={word_available?:boolean,id:number,kind:typeof kinds[number],source_ref:string,version:number,
  created_at:string,is_current:boolean,issuer_id:number|null,task_id:string|null,submission_id:number|null,
  requirement_version:number,plan_version:number|null}
const publication=(v:unknown):v is Publication=>record(v) && id(v.id) && kinds.some(k=>k===v.kind) &&
  (v.word_available===undefined || v.word_available===false || (v.word_available===true && v.kind!=="WBS" && v.kind!=="REVIEW")) &&
  id(v.version) && instant(v.created_at) && nonempty(v.source_ref) && typeof v.is_current==="boolean" &&
  id(v.requirement_version) && optionalId(v.plan_version) && optionalId(v.issuer_id) &&
  (v.kind==="REVIEW"?taskCode(v.task_id) && id(v.submission_id):v.task_id===null && v.submission_id===null)
export const publications=(v:unknown):v is Publication[]=>Array.isArray(v) && v.every(publication)
export function selectedDocument(doc:Publication){
  return (v:unknown):v is Publication & {markdown:string}=>record(v) && nonempty(v.markdown) &&
    publication(v) && v.id===doc.id && v.version===doc.version && v.source_ref===doc.source_ref && v.kind===doc.kind
}
export type Usage={to:string,roles:{role:string,attempts:number,unknown:number,reserved:number,
  input_tokens:number|null,output_tokens:number|null,estimated_cny:string|null,unpriced:number}[]}
export const usage=(v:unknown):v is Usage=>record(v) && instant(v.to) && Array.isArray(v.roles) &&
  v.roles.every(r=>record(r) && nonempty(r.role) && id(r.attempts) && tokens(r.unknown) && tokens(r.unpriced) &&
    tokens(r.reserved) && (r.input_tokens===null?r.output_tokens===null && r.estimated_cny===null:
      tokens(r.input_tokens) && tokens(r.output_tokens)) &&
    (r.estimated_cny===null || (str(r.estimated_cny) && /^\d+\.\d{6}$/.test(r.estimated_cny))))
export const versions=(v:unknown):v is {versions:Record<string,string>}=>record(v) && record(v.versions) &&
  Object.keys(v.versions).length===5 && Object.values(v.versions).every(nonempty)

type Outcome="ARCHIVE"|"RETURN_FOR_REWORK"
type Summary={acceptance_round_id:number,stage_version:number,decision:Outcome|null,document_id:number|null}
type Dependency={task_id:string,kind:"HARD"|"SOFT",predecessor:string,contract_ref:string|null}
type TestRecord={target:string,version:string,steps:string,result:string}
export type Evaluation={item_id:string,confirmed:boolean,comment:string,test?:TestRecord|null}
type Comparison={item_id:string,task_id:string,difference:string,note:string,submission_id:number,evidence_ids:string[]}
export type Acceptance=Summary & {
  quality_review?:{run_id:number,acceptance_round_id:number,findings:Comparison[]}
  requirement_version:number,plan_version:number,coverage:{total:number,confirmed:number,gaps:string[]},
  items:{item_id:string,text:string,checks:{task_id:string,check_id:string,check_text:string,contribution:string}[]}[],
  tasks:{task_id:string,task_version:number,submission_id:number,delivery:string,sha256:string,review_round:number}[],
  dependencies:Dependency[],integration:{sha:string,branch:string,paths:Record<string,string>}|null,
  assessment:null|{reason:string,rework:string[],evaluations:Evaluation[]}
}
const summary=(v:unknown):boolean=>record(v) && id(v.acceptance_round_id) && id(v.stage_version) &&
  (v.decision===null?v.document_id===null:(v.decision==="ARCHIVE" || v.decision==="RETURN_FOR_REWORK") && id(v.document_id))
export const rounds=(v:unknown):v is Summary[]=>Array.isArray(v) && v.every(summary)
export const roundReceipt=(v:unknown):v is {acceptance_round_id:number,stage_version:number}=>
  record(v) && id(v.acceptance_round_id) && id(v.stage_version)
export const integrationJob=(v:unknown):v is {status:string,error_code:string|null,acceptance_round_id:number|null}=>
  record(v) && id(v.job_id) && (v.status==="SUCCEEDED"?id(v.acceptance_round_id):
    v.status==="QUEUED" || v.status==="RUNNING" || ((v.status==="STALE" || v.status==="FAILED") && nonempty(v.error_code)))
export function acceptance(v:unknown):v is Acceptance {
  if(!record(v) || !summary(v) || !id(v.requirement_version) || !id(v.plan_version))return false
  const {items,tasks,coverage,dependencies,integration,assessment}=v
  if(!Array.isArray(tasks) || !tasks.length || !tasks.every(a=>record(a) && taskCode(a.task_id) &&
    id(a.task_version) && id(a.submission_id) && id(a.review_round) && nonempty(a.delivery) &&
    str(a.sha256) && /^[a-f0-9]{64}$/.test(a.sha256)))return false
  const known=(tid:unknown)=>tasks.some(t=>t.task_id===tid)
  if(!Array.isArray(items) || !items.length || !items.every(i=>record(i) && nonempty(i.item_id) &&
    nonempty(i.text) && Array.isArray(i.checks) && i.checks.length && i.checks.every(c=>record(c) &&
    known(c.task_id) && nonempty(c.check_id) && nonempty(c.contribution) && nonempty(c.check_text))))return false
  if(!record(coverage) || coverage.total!==items.length || !tokens(coverage.confirmed) ||
    !Array.isArray(coverage.gaps) || coverage.gaps.length+Number(coverage.confirmed)!==items.length ||
    !coverage.gaps.every(g=>items.some(i=>i.item_id===g)))return false
  if(!Array.isArray(dependencies) || !dependencies.every(d=>record(d) && known(d.task_id) &&
    known(d.predecessor) && (d.kind==="HARD" || (d.kind==="SOFT" && nonempty(d.contract_ref)))))return false
  if(integration!==null && (!record(integration) || !gitSha(integration.sha) || !nonempty(integration.branch) ||
    !record(integration.paths) || !Object.entries(integration.paths).every(([k,p])=>known(k) &&
      (p==="MISSING" || p==="CHANGED" || p==="UNCHANGED"))))return false
  const quality=v.quality_review
  if(quality!==undefined){
    if(!record(quality) || quality.acceptance_round_id!==v.acceptance_round_id || !id(quality.run_id) ||
      !Array.isArray(quality.findings))return false
    const expected=items.flatMap(i=>[...new Set(i.checks.map((c:{task_id:string})=>c.task_id))]
      .map(task=>({task,item:i.item_id})))
    const paths=(integration as Acceptance["integration"])?.paths
    if(quality.findings.length!==expected.length || !quality.findings.every((f,i)=>{
      const task=tasks.find(a=>a.task_id===expected[i].task)
      return record(f) && nonempty(f.note) && f.item_id===expected[i].item && f.task_id===task.task_id &&
        f.submission_id===task.submission_id && f.difference===(paths?.[task.task_id]??"REPORT") &&
        Array.isArray(f.evidence_ids) && f.evidence_ids.length && f.evidence_ids.every(nonempty) &&
        JSON.stringify(f.evidence_ids)===JSON.stringify(task.evidence_ids)
    }))return false
  }
  return v.decision===null?assessment===null:record(assessment) && nonempty(assessment.reason) &&
    Array.isArray(assessment.rework) && assessment.rework.every(known) && Array.isArray(assessment.evaluations) &&
    assessment.evaluations.length===items.length && assessment.evaluations.every(e=>record(e) &&
      nonempty(e.comment) && typeof e.confirmed==="boolean" && items.some(i=>i.item_id===e.item_id) &&
      (e.test===null || (record(e.test) && gitSha(e.test.version) && nonempty(e.test.steps) &&
        nonempty(e.test.result) && nonempty(e.test.target))))
}
export function reworkScope(selected:string[],edges:Dependency[]){
  const required=new Set(selected)
  for(const tid of required)for(const edge of edges)
    if(edge.predecessor===tid && edge.kind==="HARD")required.add(edge.task_id)
  return {required:[...required],optional:edges.filter(e=>e.kind==="SOFT" && required.has(e.predecessor))}
}

export type ChangeItem={id:string,kind:"FUNCTIONAL"|"CONSTRAINT"|"ACCEPTANCE",text:string,related_ids:string[]}
export type ChangeBase={requirement_version:number,plan_version:number,items:ChangeItem[],plan:Plan,
  next_ids:Record<string,number>}
const changeItem=(v:unknown):v is ChangeItem=>record(v) && str(v.id) && /^[FNAC][1-9]\d{0,5}$/.test(v.id) &&
  nonempty(v.text) && ["FUNCTIONAL","CONSTRAINT","ACCEPTANCE"].some(k=>k===v.kind) &&
  Array.isArray(v.related_ids) && v.related_ids.every(str)
export const changeBase=(v:unknown):v is ChangeBase=>record(v) && id(v.requirement_version) && id(v.plan_version) &&
  Array.isArray(v.items) && v.items.length>0 && v.items.every(changeItem) && validPlan(v.plan) &&
  record(v.next_ids) && ["A","F","N","T"].every(k=>record(v.next_ids) && id(v.next_ids[k]))
type Estimate={finish:string|null,late_days:Record<string,number>,unknown:string[],hours:number}
const estimate=(v:unknown)=>record(v) && (v.finish===null || nonempty(v.finish)) && tokens(v.hours) &&
  Array.isArray(v.unknown) && v.unknown.every(taskCode) && record(v.late_days) &&
  Object.entries(v.late_days).every(([k,n])=>taskCode(k) && id(n))
export type ChangePreview={change_id:number,before:string,after:string,hours:number,impact:string[],reuse:string[],
  request:{kind?:string,item_id?:string,reason:string,requirement_version:number,plan_version:number,plan?:Plan},
  forecast?:{as_of:string,before:Estimate,after:Estimate},previous_plan?:Plan,
  diff?:{items:{id:string,before:ChangeItem|null,after:ChangeItem|null}[],added:string[],removed:string[],modified:string[],contract_changed:boolean}}
export const changePreview=(v:unknown):v is ChangePreview|null=>v===null || (record(v) && id(v.change_id) &&
  nonempty(v.before) && nonempty(v.after) && tokens(v.hours) && Array.isArray(v.impact) && v.impact.length>0 &&
  v.impact.every(taskCode) && Array.isArray(v.reuse) && v.reuse.every(taskCode) && record(v.request) &&
  (v.request.kind==="STRUCTURE"?validPlan(v.request.plan) && validPlan(v.previous_plan) && record(v.diff) &&
    record(v.forecast):nonempty(v.request.item_id)) && nonempty(v.request.reason) &&
  id(v.request.requirement_version) && id(v.request.plan_version) &&
  (v.forecast===undefined || (record(v.forecast) && nonempty(v.forecast.as_of) &&
    estimate(v.forecast.before) && estimate(v.forecast.after))) &&
  (v.diff===undefined || (record(v.diff) && typeof v.diff.contract_changed==="boolean" &&
    [v.diff.added,v.diff.removed,v.diff.modified].every(a=>Array.isArray(a) && a.every(taskCode)) &&
    Array.isArray(v.diff.items) && v.diff.items.every(i=>record(i) && nonempty(i.id) &&
      (i.before===null || changeItem(i.before)) && (i.after===null || changeItem(i.after))))))
export const changeReceipt=(v:unknown):v is {change_id:number,status:string}=>record(v) && id(v.change_id) &&
  ["PENDING","ACCEPTED","CANCELLED"].some(s=>s===v.status)

type TopicRef={id:string,version:number,resource_etag:string}
type TopicBody={title:string,requirements:string,deadline:string,criteria:{id:string,text:string}[]}
type Origin=TopicBody & {kind:"TOPIC"|"PROPOSAL",id:string,version:number}
export type Topic=TopicRef & TopicBody
export type Proposal=Topic & {status:"PENDING"|"RETURNED"|"APPROVED",author_id:number,
  feedback:string|null,project_id:number|null}
const sourceId=(v:unknown)=>typeof v==="string" && /^[0-9a-f]{32}$/.test(v)
const topicBody=(v:Record<string,unknown>)=>nonempty(v.title) && nonempty(v.requirements) &&
  typeof v.deadline==="string" && Number.isFinite(Date.parse(v.deadline)) &&
  Array.isArray(v.criteria) && v.criteria.length>0 && v.criteria.length<=32 &&
  v.criteria.every((row,i)=>record(row) && row.id==="C"+(i+1) && nonempty(row.text))
const validOrigin=(v:unknown):v is Origin=>record(v) && sourceId(v.id) && id(v.version) &&
  (v.kind==="TOPIC" || v.kind==="PROPOSAL") && topicBody(v)
export const topicRef=(v:unknown):v is TopicRef & Record<string,unknown>=>record(v) && sourceId(v.id) && id(v.version) &&
  typeof v.resource_etag==="string" && /^"(topic|proposal)-[1-9]\d*-[a-f0-9]{32}-[1-9]\d*"$/.test(v.resource_etag) &&
  v.resource_etag.endsWith("-"+v.id+"-"+v.version+'"')
export const topics=(v:unknown):v is Topic[]=>Array.isArray(v) &&
  v.every(r=>record(r) && topicBody(r) && topicRef(r) && r.resource_etag.startsWith('"topic-'))
export const proposals=(v:unknown):v is Proposal[]=>Array.isArray(v) &&
  v.every(r=>record(r) && topicBody(r) && topicRef(r) && r.resource_etag.startsWith('"proposal-') &&
    id(r.author_id) && (r.feedback===null || nonempty(r.feedback)) &&
    ((r.status==="APPROVED" && id(r.project_id)) ||
      (r.project_id===null && (r.status==="PENDING" && r.feedback===null ||
        r.status==="RETURNED" && nonempty(r.feedback)))))
export const topicDecision=(v:unknown):v is {status:string,project_id:number|null}=>record(v) &&
  ((v.status==="RETURNED" && v.project_id===null && v.leader_id===null) ||
    ((v.status==="CLAIMED" || v.status==="APPROVED") && id(v.project_id) && id(v.leader_id)))

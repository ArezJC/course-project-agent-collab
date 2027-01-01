<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue"
import { ElButton } from "element-plus"
import { ChatLineRound, CircleCheck } from "@element-plus/icons-vue"
import * as api from "./api"
import { t } from "./ui"

const props=defineProps<{pid:number,model?:"deepseek-flash",run?:api.RequirementRun,csrf:string}>()
const emit=defineEmits<{refresh:[],expired:[]}>()
const answer=ref(""),busy=ref(false),error=ref(""),rid=ref("")
const length=computed(()=>Array.from(answer.value.trim()).length)
const pending=computed(()=>props.run?.result.missing_questions ?? [])
const answers=computed(()=>props.run?.result.answers ?? [])
const dispute=computed(()=>props.run?.result.dispute)
const real=computed(()=>props.run?props.run.mode==="REAL":!!props.model)
const failed=computed(()=>props.run?.status==="FAILED")
const running=computed(()=>props.run?.status==="QUEUED" || props.run?.status==="RUNNING")
const messages:Record<string,[string,string]>={
  BUDGET_EXCEEDED:["可用额度不足，请检查服务端额度。","Check the server quota."],
  NOT_SENT:["连接未建立，请求未发出，额度已释放。","Connection failed before sending. Reservation released."],
  PROVIDER_AUTH:["请检查服务端凭据。","Check the server credentials."],
  PROVIDER_BALANCE:["服务账户余额不足。","Insufficient provider balance."],
  PROVIDER_LIMIT:["服务请求过于频繁。","Provider rate limit reached."],
  PROVIDER_DENIED:["服务拒绝了本次请求。","The provider declined this request."],
  INVALID_OUTPUT:["模型返回的内容格式不正确。","Invalid model output."],
  INVALID_REVIEW:["复核未覆盖全部条目。","Incomplete review."],
  REVIEW_UNRESOLVED:["复核仍有分歧，草案未通过。","Review disagreement remains."],
  INPUT_LIMIT:["输入超过本次额度限制。","Input limit exceeded."],
  CONTEXT_CHANGED:["项目或权限已变更。","Project or permissions changed."]
}
const problem=computed(()=>messages[props.run?.error_code ?? ""])
watch(()=>running.value && props.run?.run_id,(id,_,cleanup)=>{
  if(!id) return
  const stream=new EventSource(`/api/projects/${props.pid}/agent-runs/${id}/events`)
  const refresh=()=>{stream.close();emit("refresh")}
  stream.addEventListener("end",refresh)
  stream.addEventListener("needs_human",refresh)
  const timer=window.setInterval(()=>emit("refresh"),stream.readyState===EventSource.CLOSED?2500:10000)
  cleanup(()=>{stream.close();window.clearInterval(timer)})
},{immediate:true})
const command=api.requirementCommand()
const next=api.latestOnly()
onBeforeUnmount(()=>next())

async function submit(){
  if(busy.value || error.value==="conflict" || props.run?.status==="SUCCEEDED") return
  if(running.value || (real.value && !props.model)) return
  if(props.run && !failed.value && (!length.value || length.value>4000)) return
  const fresh=next()
  busy.value=true
  error.value=rid.value=""
  try{
    await api.request("/api/projects/"+props.pid+"/agent-runs",api.receipt,
      command(props.run?.run_id ?? null,failed.value?"重新尝试":answer.value,props.csrf,props.model))
    if(fresh()) emit("refresh")
  }catch(e){
    if(!fresh()) return
    if(e instanceof api.ApiError){
      if(e.status===401) return emit("expired")
      if(e.status===403 || e.status===404) return emit("refresh")
      if(e.message==="INPUT_LIMIT" || e.message==="SENSITIVE_INPUT"){
        error.value=e.message
        return
      }
      rid.value=e.requestId
    }
    error.value=e instanceof api.ApiError && e.status===409?"conflict":"retry"
  }finally{
    if(fresh()) busy.value=false
  }
}
</script>

<template>
  <section class="questions" aria-labelledby="questions-title">
    <div class="question-heading">
      <h2 id="questions-title"><ChatLineRound/>{{t("需求追问","Clarify requirements")}}</h2>
      <span class="tag">{{real?"DeepSeek · deepseek-flash":t("本地样例","Local sample")}}</span>
    </div>
    <p v-if="real" class="hint">{{t("提交后会将虚构预约需求、补答、草案和复核意见发送给 DeepSeek，可能产生费用。请勿输入个人信息、密钥或真实资料。",
      "DeepSeek receives the fictional case, answers, drafts and feedback. Charges may apply. Do not include personal or sensitive data.")}}</p>
    <p v-else class="hint">{{t("按固定问题补充需求。回答只保存在本项目，不会发送给外部模型。",
      "These preset questions stay in this project. No external model is used.")}}</p>
    <ol v-if="answers.length" class="answers">
      <li v-for="item in answers" :key="item.question">
        <b>{{item.question}}</b>
        <p>{{item.answer}}</p>
      </li>
    </ol>
    <p v-if="run?.progress?.round" role="status">
      {{t("复核轮次","Review round")}} {{run.progress.round}} ·
      {{t("已核验批次","Verified batches")}} {{run.progress.checked}} / {{run.progress.batches}}
    </p>
    <ul v-if="run?.attempts?.length" class="attempts">
      <li v-for="a in run.attempts" :key="a.attempt_no">
        {{a.role_code==="req_analyst"?t("需求分析","Analysis"):t("架构复核","Review")}} ·
        <template v-if="a.state==='SETTLED'">
          {{t("输入","Input")}} {{a.input_tokens}} / {{t("输出","Output")}} {{a.output_tokens}} tokens
          <span v-if="a.estimated_cny"> · {{t("高峰估费","Peak estimate")}} ¥{{a.estimated_cny}}</span>
        </template>
        <template v-else-if="a.state==='RELEASED'">{{t("预留已释放","Reservation released")}}</template>
        <template v-else>{{a.state==="UNKNOWN"?t("用量未知，保留额度","Usage unknown, held"):t("已预留","Reserved")}} {{a.reserved}} tokens</template>
      </li>
    </ul>
    <section v-if="dispute" class="answers">
      <h3>{{t("复核有分歧，请补充后重审","Clarification required before another review")}}</h3>
      <div v-for="r in dispute.rounds" :key="r.round">
        <h4>{{t("复核轮次","Round")}} {{r.round}} · {{r.verdict}}</h4>
        <p>{{r.summary}}</p>
        <p v-for="(f,i) in r.findings" :key="i">{{f.item_id}} · {{f.issue}} — {{f.suggestion}}</p>
        <details>
          <summary>{{t("查看本轮草案","Show this draft")}}</summary>
          <p v-for="item in (r.round===1?dispute.before:dispute.draft).items" :key="item.id">
            {{item.id}} · {{item.text}}
          </p>
        </details>
      </div>
    </section>
    <p v-if="running" role="status">{{t("DeepSeek 正在处理，结果会自动更新。","DeepSeek is working. This view updates automatically.")}}</p>
    <div v-else-if="run?.status==='SUCCEEDED'" role="status" class="complete">
      <h3><CircleCheck/>{{t("补答已保存","Answers saved")}}</h3>
      <p>{{t("可在下方核对草案与复核意见。仅组长确认后才会生效。",
        "Review the draft below. Only leader confirmation makes it effective.")}}</p>
    </div>
    <p v-else-if="real && !model">{{t("服务已停用，原有记录仍可查看。","Service disabled. Existing records are available.")}}</p>
    <form v-else @submit.prevent="submit">
      <p v-if="failed" role="alert">
        {{problem?t(...problem):t("本次调用未完成。","Request did not complete.")}} ({{run?.error_code}})
        {{t("没有自动重试。重新发送可能再次计费。","No automatic retry. Sending again may incur charges.")}}
      </p>
      <template v-else-if="run">
        <label for="answer">
          <span>{{t("问题","Question")}} {{answers.length+1}} / {{answers.length+pending.length}}</span>
          {{pending[0]}}
        </label>
        <textarea id="answer" rows="4" required v-model="answer" :disabled="busy"
          :placeholder="t('写下具体规则和预期结果','Describe the rule and expected result')"
          aria-describedby="answer-count"/>
        <small id="answer-count" :class="{invalid:length>4000}">{{length}} / 4000</small>
      </template>
      <div v-if="error" role="alert">
        {{error==="SENSITIVE_INPUT"?t("检测到疑似凭据，请去除后再提交。","Remove possible credentials before submitting."):
          error==="INPUT_LIMIT"?t("请缩短内容后再次提交。补答和驳回理由各限 1800 字节，修订合计限 4500 字节。",
            "Shorten the content. Answers and feedback allow 1800 bytes each, edits 4500 bytes total."):
          error==='conflict'?t("进度已变化，请加载最新问题。","Progress changed. Load the latest question."):
          t("未能确认是否保存，请重试。","Save not confirmed. Please retry.")}}
        <small v-if="rid">{{t("请求编号","Request ID")}} {{rid}}</small>
      </div>
      <ElButton v-if="error==='conflict'" type="primary" @click="emit('refresh')">
        {{t("加载最新进度","Load latest progress")}}
      </ElButton>
      <ElButton v-else type="primary" native-type="submit" :loading="busy"
        :disabled="busy || (!!run && !failed && (!length || length>4000))">
        {{error?t("重试","Retry"):failed?t("重新发送","Send again"):dispute?t("补充并重新复核","Clarify and review"):run?t("提交补答","Submit answer"):t("开始需求追问","Start questions")}}
      </ElButton>
    </form>
  </section>
</template>

<style scoped>
.questions {border-top:1px solid var(--line);padding:24px 0;margin-top:16px}
.question-heading {display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.hint,.complete p {color:var(--muted);margin:8px 0 18px;font-size:15px}
.attempts {padding:0;list-style:none;color:var(--muted);font-size:14px}
.answers {list-style:none;padding:0}
.answers li {border-left:3px solid var(--line);padding-left:14px;margin:16px 0}
.answers p {white-space:pre-wrap;margin-top:6px}
label span {display:block;font-size:14px;color:var(--brand);margin-bottom:6px}
#answer-count {display:block;text-align:right;color:var(--muted)}
#answer-count.invalid {color:var(--danger)}
.complete h3 {color:var(--brand)}
</style>

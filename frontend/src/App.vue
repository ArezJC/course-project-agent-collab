<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { ElSkeleton, ElSkeletonItem } from "element-plus";
import { ApiError, api, createIdempotency } from "./api.mjs";
import type { Course, NewProject, ProjectDetail, ProjectRole, User, UserRole } from "./api.mjs";
import { translations } from "./language";
import type { Locale, MessageKey } from "./language";

type Theme = "light" | "dark";
type Route = { view: "home" } | { view: "create" } | { view: "detail"; id: number };
function readPreference(key: string) { try { return localStorage.getItem(key); } catch { return null; } }
function writePreference(key: string, value: string) { try { localStorage.setItem(key, value); } catch { /* UI remains usable */ } }
const locale = ref<Locale>(readPreference("cpac.locale") === "en" ? "en" : "zh-CN");
const theme = ref<Theme>(readPreference("cpac.theme") === "dark" ? "dark" : "light");
const t = (key: MessageKey) => translations[locale.value][key];
watch(locale, value => {
  document.documentElement.lang = value;
  document.title = t("app");
  writePreference("cpac.locale", value);
}, { immediate: true });
watch(theme, value => {
  document.documentElement.dataset.theme = value;
  writePreference("cpac.theme", value);
}, { immediate: true });
const stages = ["REQUIREMENT", "DESIGN_PLANNING", "DEVELOPMENT", "QA_ACCEPTANCE", "ARCHIVED"] as const;
const stageLabels: Record<string, MessageKey> = { REQUIREMENT: "requirement", DESIGN_PLANNING: "planning", DEVELOPMENT: "development", QA_ACCEPTANCE: "review", ARCHIVED: "archive" };
const roleLabels: Record<UserRole | ProjectRole, MessageKey> = { ADMIN: "admin", TEACHER: "teacher", STUDENT: "student", LEADER: "leader", MEMBER: "member" };
const labelStage = (stage: string) => t(Object.hasOwn(stageLabels, stage) ? stageLabels[stage] : "unknownStage");
const labelRole = (role?: UserRole | ProjectRole | null) => role ? t(roleLabels[role]) : t("noRole");

const routeFromLocation = (): Route => {
  const match = /^#project\/(\d+)$/.exec(location.hash);
  if (match && Number.isSafeInteger(Number(match[1])) && Number(match[1]) > 0) return { view: "detail", id: Number(match[1]) };
  return location.hash === "#create" ? { view: "create" } : { view: "home" };
};
const route = ref<Route>(routeFromLocation());
const titleEl = ref<HTMLElement | null>(null);
const mainEl = ref<HTMLElement | null>(null);
async function focusTitle() { await nextTick(); (titleEl.value || mainEl.value)?.focus(); }
function syncRoute() {
  const next = routeFromLocation();
  const old = route.value;
  if (next.view !== old.view || (next.view === "detail" && old.view === "detail" && next.id !== old.id)) route.value = next;
  void focusTitle();
}
function navigate(hash: string) {
  if (location.hash !== hash) history.pushState(null, "", hash);
  syncRoute();
}

const session = ref<User | null>(null);
const initial = ref(true);
const sessionError = ref<ApiError | null>(null);
const loginError = ref<ApiError | null>(null);
const expired = ref(false);
const pendingLogin = ref(false);
const pendingLogout = ref(false);
const account = reactive({ username: "", password: "" });
const courses = ref<Course[]>([]);
const projects = ref<Awaited<ReturnType<typeof api.projects>>>([]);
const filter = ref(0);
const homeLoad = ref(false);
const indexReady = ref(false);
const homeError = ref<ApiError | null>(null);
const actionError = ref<ApiError | null>(null);
const detailLoad = ref(false);
const detailError = ref<ApiError | null>(null);
const detail = ref<ProjectDetail | null>(null);
let accountEpoch = 0;
let indexEpoch = 0;
let detailEpoch = 0;
const form = reactive({ course_id: 0, title: "", raw_requirement: "" });
const fields = reactive({ course: false, title: false, need: false });
const courseEl = ref<HTMLSelectElement | null>(null);
const formTitleEl = ref<HTMLInputElement | null>(null);
const formNeedEl = ref<HTMLTextAreaElement | null>(null);
const createError = ref<ApiError | null>(null);
const creating = ref(false);
const created = ref(false);
const submission = createIdempotency(() => crypto.randomUUID());

const asError = (error: unknown) => error instanceof ApiError ? error : new ApiError(0, "NETWORK_ERROR");
function errorText(error: ApiError, context?: "login" | "detail") {
  if (context === "login" && error.status === 401) return t("credentials");
  if (error.code === "NETWORK_ERROR") return t("network");
  if (error.code === "TOO_MANY_PENDING_DRAFTS") return t("tooManyDrafts");
  if (error.code === "INVALID_RESPONSE") return t("invalidResponse");
  if (error.status === 401) return t("sessionEnded");
  if (error.status === 404 && context === "detail") return t("notFound");
  if (error.status === 403) return t("denied");
  if (error.status === 409) return t("conflict");
  if (error.status === 400 || error.status === 422) return t("formError");
  return t("generic");
}

const courseMap = computed(() => new Map(courses.value.map(course => [course.id, course])));
const eligible = computed(() => session.value?.role === "STUDENT" ? courses.value.filter(course => course.can_create_project) : []);
const visibleProjects = computed(() => projects.value.filter(project => !filter.value || project.course_id === filter.value));
const canOpenCreate = computed(() => indexReady.value && eligible.value.length > 0);
function resetForm() {
  form.course_id = 0; form.title = ""; form.raw_requirement = "";
  fields.course = false; fields.title = false; fields.need = false;
  createError.value = null;
}
function clearSession() {
  accountEpoch++; indexEpoch++; detailEpoch++;
  session.value = null; indexReady.value = false;
  courses.value = []; projects.value = []; detail.value = null;
  filter.value = 0; homeError.value = null; detailError.value = null; actionError.value = null;
  created.value = false; creating.value = false;
  submission.clear();
  resetForm();
}
function handle401(error: ApiError, epoch: number) {
  if (error.status !== 401 || accountEpoch !== epoch) return false;
  clearSession(); expired.value = true; syncRoute();
  return true;
}
async function restore() {
  initial.value = true; sessionError.value = null;
  try { session.value = await api.me(); }
  catch (error) { const e = asError(error); if (e.status !== 401) sessionError.value = e; }
  finally { initial.value = false; }
}
async function login() {
  if (pendingLogin.value || !account.username.trim() || !account.password) return;
  pendingLogin.value = true; loginError.value = null; expired.value = false;
  try {
    const result = await api.login(account.username.trim(), account.password);
    clearSession(); session.value = result;
    account.username = "";
    void focusTitle();
  } catch (error) { loginError.value = asError(error); }
  finally { account.password = ""; pendingLogin.value = false; }
}
async function logout() {
  if (pendingLogout.value || !session.value || creating.value) return;
  const epoch = accountEpoch;
  pendingLogout.value = true; actionError.value = null;
  try {
    await api.logout(session.value.csrf_token);
    if (epoch !== accountEpoch) return;
    clearSession(); expired.value = false; navigate("#home");
  } catch (error) {
    const e = asError(error);
    if (!handle401(e, epoch) && epoch === accountEpoch) actionError.value = e;
  } finally { pendingLogout.value = false; }
}
async function refreshIndex() {
  if (!session.value) return;
  const epoch = accountEpoch, request = ++indexEpoch;
  homeLoad.value = true; homeError.value = null; indexReady.value = false;
  try {
    const [newCourses, newProjects] = await Promise.all([api.courses(), api.projects()]);
    if (epoch !== accountEpoch || request !== indexEpoch) return;
    courses.value = newCourses; projects.value = newProjects; indexReady.value = true;
    if (filter.value && !courseMap.value.has(filter.value)) filter.value = 0;
  } catch (error) {
    const e = asError(error);
    if (request === indexEpoch && !handle401(e, epoch) && epoch === accountEpoch) {
      courses.value = []; projects.value = []; homeError.value = e;
    }
  } finally { if (epoch === accountEpoch && request === indexEpoch) homeLoad.value = false; }
}
async function getDetail(id: number) {
  if (!session.value) return;
  const epoch = accountEpoch, request = ++detailEpoch;
  detail.value = null; detailError.value = null; detailLoad.value = true;
  try {
    const data = await api.project(id);
    if (epoch === accountEpoch && request === detailEpoch) {
      detail.value = data;
      if (document.activeElement === mainEl.value) void focusTitle();
    }
  } catch (error) {
    const e = asError(error);
    if (request === detailEpoch && !handle401(e, epoch) && epoch === accountEpoch) detailError.value = e;
  } finally { if (epoch === accountEpoch && request === detailEpoch) detailLoad.value = false; }
}
function retryDetail() { if (route.value.view === "detail") void getDetail(route.value.id); }
watch(session, value => { if (value) void refreshIndex(); });
watch([route, session], ([current, user]) => {
  detailEpoch++; detail.value = null; detailLoad.value = false; detailError.value = null;
  if (current.view === "detail" && user) void getDetail(current.id);
  if (current.view === "create") {
    created.value = false;
    if (!form.course_id && eligible.value.some(c => c.id === filter.value)) form.course_id = filter.value;
  } else if (current.view === "home") created.value = false;
}, { immediate: true });

async function createProject() {
  if (!session.value || creating.value || pendingLogout.value || !indexReady.value) return;
  const body: NewProject = { course_id: form.course_id, title: form.title.trim(), raw_requirement: form.raw_requirement.trim() };
  fields.course = !eligible.value.some(course => course.id === body.course_id);
  fields.title = !body.title || Array.from(body.title).length > 160;
  fields.need = Array.from(body.raw_requirement).length > 12000;
  if (fields.course || fields.title || fields.need) {
    await nextTick();
    (fields.course ? courseEl.value : fields.title ? formTitleEl.value : formNeedEl.value)?.focus();
    return;
  }
  const epoch = accountEpoch;
  creating.value = true; createError.value = null;
  try {
    const result = await api.create(body, session.value.csrf_token, submission.keyFor(body));
    if (epoch !== accountEpoch) return;
    submission.complete(body);
    resetForm(); created.value = true; navigate("#project/" + result.id);
    void refreshIndex();
  } catch (error) {
    const e = asError(error);
    if (!handle401(e, epoch) && epoch === accountEpoch) createError.value = e;
  } finally { if (epoch === accountEpoch) creating.value = false; }
}
function skip(event: MouseEvent) { event.preventDefault(); mainEl.value?.focus(); }
onMounted(() => {
  addEventListener("popstate", syncRoute);
  addEventListener("hashchange", syncRoute);
  void restore();
});
onUnmounted(() => { removeEventListener("popstate", syncRoute); removeEventListener("hashchange", syncRoute); accountEpoch++; });
</script>

<template>
  <a class="skip" href="#main-content" @click="skip">{{ t("skip") }}</a>
  <header class="top">
    <div class="top-inner">
      <div class="brand"><span class="brand-icon" aria-hidden="true">C</span><div><strong>{{ t("app") }}</strong><small>{{ t("workspace") }}</small></div></div>
      <div class="controls">
        <label>{{ t("theme") }}
          <select v-model="theme"><option value="light">{{ t("light") }}</option><option value="dark">{{ t("dark") }}</option></select>
        </label>
        <label>{{ t("language") }}
          <select v-model="locale"><option value="zh-CN" lang="zh-CN">简体中文</option><option value="en" lang="en">English</option></select>
        </label>
        <template v-if="session">
          <span class="profile">{{ session.display_name }} · {{ labelRole(session.role) }}</span>
          <button type="button" :disabled="pendingLogout || creating" @click="logout">{{ pendingLogout ? t("signingOut") : t("signOut") }}</button>
        </template>
      </div>
    </div>
  </header>

  <main id="main-content" ref="mainEl" class="wrap" tabindex="-1">
    <div v-if="initial" class="panel notice" role="status">{{ t("initial") }}</div>
    <div v-else-if="sessionError" class="panel">
      <p class="error" role="alert">{{ errorText(sessionError) }} <small v-if="sessionError.requestId">{{ t("requestId") }}: {{ sessionError.requestId }}</small></p>
      <button type="button" @click="restore">{{ t("retry") }}</button>
    </div>
    <section v-else-if="!session" class="panel login">
      <h1 ref="titleEl" tabindex="-1">{{ t("login") }}</h1>
      <p class="muted">{{ t("loginLead") }}</p>
      <p v-if="expired" class="notice" role="status">{{ t("sessionEnded") }}</p>
      <form class="fields" @submit.prevent="login">
        <label>{{ t("username") }} <input v-model="account.username" autocomplete="username" required maxlength="96" /></label>
        <label>{{ t("password") }} <input v-model="account.password" type="password" autocomplete="current-password" required maxlength="512" /></label>
        <p v-if="loginError" class="error" role="alert">{{ errorText(loginError, "login") }} <small v-if="loginError.requestId">{{ t("requestId") }}: {{ loginError.requestId }}</small></p>
        <button type="submit" class="primary" :disabled="pendingLogin">{{ pendingLogin ? t("signingIn") : t("signIn") }}</button>
      </form>
    </section>

    <template v-else>
      <p v-if="actionError" class="error panel" role="alert">{{ errorText(actionError) }} <small v-if="actionError.requestId">{{ t("requestId") }}: {{ actionError.requestId }}</small></p>

      <section v-if="route.view === 'home'">
        <div class="heading">
          <div><span class="eyebrow">{{ t("home") }}</span><h1 ref="titleEl" tabindex="-1">{{ t("overview") }}</h1><p class="muted">{{ t("overviewLead") }}</p></div>
          <a v-if="canOpenCreate" class="button primary" href="#create" @click.prevent="navigate('#create')">{{ t("create") }}</a>
        </div>
        <p v-if="indexReady && !canOpenCreate" class="muted">{{ session.role === "STUDENT" ? t("noCreate") : t("noTeacherCreate") }}</p>
        <div v-if="homeLoad" class="panel" role="status">
          <p>{{ t("loading") }}</p>
          <el-skeleton aria-hidden="true" animated><template #template><el-skeleton-item variant="p" /></template></el-skeleton>
        </div>
        <div v-else-if="homeError" class="panel">
          <p class="error" role="alert">{{ errorText(homeError) }} <small v-if="homeError.requestId">{{ t("requestId") }}: {{ homeError.requestId }}</small></p>
          <button type="button" @click="refreshIndex">{{ t("retry") }}</button>
        </div>
        <div v-else-if="indexReady" class="dashboard">
          <section class="panel courses">
            <h2>{{ t("courses") }}</h2>
            <p v-if="courses.length === 0" class="muted">{{ t("emptyCourses") }}</p>
            <label v-else>{{ t("filter") }}
              <select v-model.number="filter">
                <option :value="0">{{ t("allCourses") }}</option>
                <option v-for="course in courses" :key="course.id" :value="course.id">{{ course.course_name }} · {{ course.course_code }}</option>
              </select>
            </label>
          </section>
          <section class="panel projects">
            <h2>{{ t("projects") }}</h2>
            <p v-if="visibleProjects.length === 0" class="muted" role="status">{{ t("emptyProjects") }}</p>
            <ul v-else class="project-list">
              <li v-for="project in visibleProjects" :key="project.id">
                <div><h3><a :href="'#project/' + project.id" @click.prevent="navigate('#project/' + project.id)">{{ project.title }}</a></h3>
                <p class="muted">{{ courseMap.get(project.course_id)?.course_name ?? t("unavailable") }} · {{ labelRole(project.my_role) }}</p></div>
                <span class="badge">{{ labelStage(project.current_stage) }}</span>
              </li>
            </ul>
          </section>
        </div>
      </section>

      <section v-else-if="route.view === 'create'">
        <a href="#home" @click.prevent="navigate('#home')">{{ t("back") }}</a>
        <div class="panel form-panel">
          <h1 ref="titleEl" tabindex="-1">{{ t("createFrom") }}</h1>
          <p class="muted">{{ t("createLead") }}</p>
          <p v-if="homeLoad" role="status">{{ t("loading") }}</p>
          <div v-else-if="homeError">
            <p class="error" role="alert">{{ errorText(homeError) }}</p>
            <button type="button" @click="refreshIndex">{{ t("retry") }}</button>
          </div>
          <p v-else-if="!canOpenCreate" role="status">{{ session.role === "STUDENT" ? t("noCreate") : t("noTeacherCreate") }}</p>
          <form v-else class="fields" novalidate @submit.prevent="createProject">
            <p v-if="fields.course || fields.title || fields.need" class="error" role="alert">{{ t("required") }}</p>
            <fieldset :disabled="creating">
              <label>{{ t("courses") }} <span aria-hidden="true">*</span>
                <select ref="courseEl" v-model.number="form.course_id" required :aria-invalid="fields.course" :aria-describedby="fields.course ? 'course-error' : undefined">
                  <option disabled :value="0">{{ t("pickCourse") }}</option>
                  <option v-for="course in eligible" :key="course.id" :value="course.id">{{ course.course_name }} · {{ course.course_code }}</option>
                </select>
              </label>
              <p v-if="fields.course" id="course-error" class="error inline">{{ t("invalidCourse") }}</p>
              <label>{{ t("projectTitle") }} <span aria-hidden="true">*</span>
                <input ref="formTitleEl" v-model="form.title" maxlength="160" required :aria-invalid="fields.title" :aria-describedby="fields.title ? 'title-error' : undefined" />
              </label>
              <p v-if="fields.title" id="title-error" class="error inline">{{ t("invalidTitle") }}</p>
              <label>{{ t("initialRequirement") }}
                <textarea ref="formNeedEl" v-model="form.raw_requirement" rows="7" maxlength="12000" :aria-invalid="fields.need" :aria-describedby="fields.need ? 'need-help need-error' : 'need-help'"></textarea>
              </label>
              <p id="need-help" class="muted inline">{{ t("requirementHelp") }}</p>
              <p v-if="fields.need" id="need-error" class="error inline">{{ t("invalidNeed") }}</p>
            </fieldset>
            <p v-if="createError" class="error" role="alert">{{ errorText(createError) }} <small v-if="createError.requestId">{{ t("requestId") }}: {{ createError.requestId }}</small><small v-if="createError.code === 'NETWORK_ERROR' || createError.code === 'INVALID_RESPONSE'">{{ t("checkAfterRefresh") }}</small></p>
            <button type="submit" class="primary" :disabled="creating || pendingLogout">{{ creating ? t("saving") : t("create") }}</button>
          </form>
        </div>
      </section>

      <section v-else>
        <a href="#home" @click.prevent="navigate('#home')">{{ t("back") }}</a>
        <p v-if="created" class="notice" role="status">{{ t("created") }}</p>
        <div v-if="detailLoad" class="panel form-panel" role="status">{{ t("loadingDetail") }}</div>
        <div v-else-if="detailError" class="panel form-panel">
          <p class="error" role="alert">{{ errorText(detailError, "detail") }} <small v-if="detailError.requestId">{{ t("requestId") }}: {{ detailError.requestId }}</small></p>
          <button v-if="detailError.status !== 404" type="button" @click="retryDetail">{{ t("retry") }}</button>
        </div>
        <div v-else-if="detail" class="form-panel">
          <div class="heading">
            <div>
              <span class="eyebrow">{{ courseMap.get(detail.course_id)?.course_name ?? t("unavailable") }} · {{ labelRole(detail.my_role) }}</span>
              <h1 ref="titleEl" tabindex="-1">{{ detail.title }}</h1>
            </div>
            <span class="badge">{{ detail.srs_locked ? t("locked") : t("unlocked") }}</span>
          </div>
          <section class="panel">
            <h2>{{ t("stage") }}</h2>
            <span class="sr-only">{{ t("currentStage") }}: {{ labelStage(detail.current_stage) }}</span>
            <ol class="stages"><li v-for="step in stages" :key="step" :aria-current="step === detail.current_stage ? 'step' : undefined">{{ labelStage(step) }}</li></ol>
          </section>
          <section class="panel requirement">
            <h2>{{ t("need") }}</h2>
            <p class="literal">{{ detail.raw_requirement || t("noNeed") }}</p>
          </section>
        </div>
      </section>
    </template>
  </main>
</template>

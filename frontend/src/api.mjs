export class ApiError extends Error {
  constructor(status, code, requestId = "") {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export async function request(path, options = {}, fetcher = globalThis.fetch) {
  const headers = new Headers({ Accept: "application/json" });
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.csrf) headers.set("X-CSRF-Token", options.csrf);
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  let response;
  try {
    response = await fetcher(path, {
      method: options.method || "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR");
  }
  if (response.status === 204) return undefined;
  let data;
  try {
    data = await response.json();
  } catch {
    if (response.ok) throw new ApiError(response.status, "INVALID_RESPONSE");
  }
  if (!response.ok) {
    const code = isRecord(data) && typeof data.code === "string" ? data.code : "HTTP_ERROR";
    const requestId = isRecord(data) && typeof data.request_id === "string" ? data.request_id : "";
    throw new ApiError(response.status, code, requestId);
  }
  return data;
}

function assertShape(value, predicate) {
  if (!predicate(value)) throw new ApiError(200, "INVALID_RESPONSE");
  return value;
}

const isId = value => Number.isSafeInteger(value) && value > 0;
const isText = value => typeof value === "string";
const isUser = v => isRecord(v) && isId(v.id) && isText(v.username) &&
  isText(v.display_name) && ["ADMIN", "TEACHER", "STUDENT"].includes(v.role) &&
  isText(v.csrf_token) && v.csrf_token.length > 0;
const isCourse = v => isRecord(v) && isId(v.id) && isText(v.course_code) &&
  isText(v.course_name) && isText(v.semester) && typeof v.can_create_project === "boolean";
const isProject = v => isRecord(v) && isId(v.id) && isId(v.course_id) &&
  isText(v.title) && isText(v.current_stage) &&
  (v.my_role == null || ["TEACHER", "LEADER", "MEMBER"].includes(v.my_role));
const isDetail = v => isProject(v) && isText(v.raw_requirement) && Number.isSafeInteger(v.stage_version) && typeof v.srs_locked === "boolean";
const isList = predicate => v => Array.isArray(v) && v.every(predicate);
export const api = {
  login: async (username, password) => assertShape(
    await request("/api/auth/login", { method: "POST", body: { username, password } }), isUser),
  me: async () => assertShape(await request("/api/auth/me"), isUser),
  logout: csrf => request("/api/auth/logout", { method: "POST", csrf }),
  courses: async () => assertShape(await request("/api/courses"), isList(isCourse)),
  projects: async () => assertShape(await request("/api/projects"), isList(isProject)),
  project: async id => assertShape(await request("/api/projects/" + encodeURIComponent(id)), isDetail),
  create: async (body, csrf, idempotencyKey) => assertShape(
    await request("/api/projects", { method: "POST", body, csrf, idempotencyKey }), isDetail),
};

export function createIdempotency(newKey) {
  // Keep every unresolved draft key for this page session. Never silently evict an old key.
  const pending = new Map();
  const fingerprint = body => JSON.stringify([body.course_id, body.title, body.raw_requirement]);
  return {
    keyFor(body) {
      const draft = fingerprint(body);
      if (pending.has(draft)) return pending.get(draft);
      if (pending.size >= 32) throw new ApiError(0, "TOO_MANY_PENDING_DRAFTS");
      const key = newKey();
      pending.set(draft, key);
      return key;
    },
    complete(body) { pending.delete(fingerprint(body)); },
    clear() { pending.clear(); },
  };
}

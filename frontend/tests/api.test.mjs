import test from "node:test";
import assert from "node:assert/strict";
import { ApiError, createIdempotency, request } from "../src/api.mjs";

test("sends only the supplied creation fields, same-origin credentials and protection headers", async () => {
  const body = { course_id: 1, title: "设备预约", raw_requirement: "" };
  let captured;
  const response = await request("/api/projects", { method: "POST", body, csrf: "synthetic", idempotencyKey: "example" },
    async (path, init) => {
      captured = { path, ...init };
      return new Response(JSON.stringify({ id: 2 }), { status: 201 });
    });
  assert.deepEqual(response, { id: 2 });
  assert.equal(captured.path, "/api/projects");
  assert.equal(captured.credentials, "same-origin");
  assert.equal(captured.headers.get("X-CSRF-Token"), "synthetic");
  assert.equal(captured.headers.get("Idempotency-Key"), "example");
  assert.deepEqual(JSON.parse(captured.body), body);
});

test("reports a service denial by stable code without echoing service message", async () => {
  const error = () => request("/api/projects/5", {}, async () =>
    new Response(JSON.stringify({ code: "NOT_FOUND", request_id: "demo-1", message: "internal detail" }), { status: 404 }));
  await assert.rejects(error, e => e instanceof ApiError && e.status === 404 && e.code === "NOT_FOUND" &&
    e.requestId === "demo-1" && !e.message.includes("internal detail"));
});

test("distinguishes connection failures, unreadable response and successful logout", async () => {
  await assert.rejects(() => request("/api/auth/me", {}, async () => { throw new TypeError("network"); }),
    e => e.code === "NETWORK_ERROR" && e.status === 0);
  await assert.rejects(() => request("/api/auth/me", {}, async () => new Response("not json")),
    e => e.code === "INVALID_RESPONSE");
  assert.equal(await request("/api/auth/logout", { method: "POST" }, async () => new Response(null, { status: 204 })), undefined);
});

test("reuses a key when normalized content returns to an unresolved draft", () => {
  let sequence = 0;
  const draft = { course_id: 1, title: "设备预约", raw_requirement: "" };
  const keys = createIdempotency(() => "demo-" + ++sequence);
  assert.equal(keys.keyFor(draft), "demo-1");
  assert.equal(keys.keyFor({ ...draft }), "demo-1");
  assert.equal(keys.keyFor({ ...draft, title: "新标题" }), "demo-2");
  assert.equal(keys.keyFor(draft), "demo-1");
  keys.complete({ ...draft, title: "新标题" });
  assert.equal(keys.keyFor(draft), "demo-1");
  assert.equal(keys.keyFor({ ...draft, title: "新标题" }), "demo-3");
});

test("A unknown, B succeeds, A retry keeps A's key; clearing a session removes all unresolved keys", async () => {
  let sequence = 0;
  const keys = createIdempotency(() => "demo-" + ++sequence);
  const a = { course_id: 1, title: "预约 A", raw_requirement: "" };
  const b = { ...a, title: "预约 B" };
  const receipts = new Map();
  const sent = [];
  let lost = false;
  const fetcher = async (_, init) => {
    const key = init.headers.get("Idempotency-Key");
    const body = JSON.parse(init.body);
    sent.push([body.title, key]);
    if (!receipts.has(key)) receipts.set(key, { id: receipts.size + 1 });
    if (body.title === a.title && !lost) {
      lost = true;
      throw new TypeError("synthetic response loss after save");
    }
    return new Response(JSON.stringify(receipts.get(key)), { status: 201 });
  };
  const create = async body => {
    const result = await request("/api/projects", { method: "POST", body, csrf: "fixture", idempotencyKey: keys.keyFor(body) }, fetcher);
    keys.complete(body);
    return result;
  };

  await assert.rejects(() => create(a), e => e.code === "NETWORK_ERROR");
  assert.deepEqual(await create(b), { id: 2 });
  assert.deepEqual(await create(a), { id: 1 });
  assert.deepEqual(sent, [[a.title, "demo-1"], [b.title, "demo-2"], [a.title, "demo-1"]]);
  assert.equal(receipts.size, 2);
  assert.equal(keys.keyFor(a), "demo-3");
  assert.equal(keys.keyFor(b), "demo-4");
  keys.clear();
  assert.equal(keys.keyFor(a), "demo-5");
  assert.equal(keys.keyFor(b), "demo-6");
});

test("limits ambiguous draft keys without rotating keys already in use", () => {
  let sequence = 0;
  const keys = createIdempotency(() => "demo-" + ++sequence);
  const draft = { course_id: 1, title: "Draft", raw_requirement: "test" };
  for (let k = 0; k < 32; k++) assert.equal(keys.keyFor({ ...draft, title: String(k) }), "demo-" + (k + 1));
  assert.throws(() => keys.keyFor(draft), e => e.code === "TOO_MANY_PENDING_DRAFTS");
  assert.equal(keys.keyFor({ ...draft, title: "0" }), "demo-1");
});

"""TC-19～22。本机随机 Compose 项目，始终使用虚构资料与独立新卷。"""
import argparse
import json
import math
import os
import secrets
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from tests.delivery_files import docx
from tests.helpers import decision, pending_srs, run_command

ROOT = Path(__file__).resolve().parent.parent
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
MYSQL = 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE" -BN'
DUMP = ('MYSQL_PWD="$MYSQL_PASSWORD" mysqldump -u"$MYSQL_USER" --single-transaction --hex-blob '
        '--no-tablespaces --skip-add-drop-table --set-gtid-purged=OFF ')
BUSINESS = DUMP + '--ignore-table=cpac_demo_compose.browser_sessions "$MYSQL_DATABASE"'
SESSION_SCHEMA = DUMP + '--no-data "$MYSQL_DATABASE" browser_sessions'
# 只传递索引引用的原件，不复制缓存和导出物。清单和字节均不输出到终端。
OBJECTS = """
import base64, json, sys
from sqlalchemy import text
from server import database, storage
store = storage()
with database().connect() as conn:
    indexes = conn.execute(text('''
        SELECT project_id,object_key,size_bytes,sha256 FROM submissions
        UNION ALL SELECT project_id,object_key,size_bytes,sha256 FROM verification_snapshots
        UNION ALL SELECT project_id,object_key,size_bytes,sha256 FROM acceptance_rounds WHERE job_id IS NOT NULL
    ''')).all()
mode = sys.argv[1]
archive = json.load(sys.stdin) if mode == 'restore' else {}
for pid,key,size,digest in indexes:
    if mode == 'restore':
        store.sdk.put_object(Bucket=store.bucket,Key=key,Body=base64.b64decode(archive[key]),
                             Metadata={'sha256':digest},IfNoneMatch='*')
    elif mode == 'corrupt':
        store.sdk.put_object(Bucket=store.bucket,Key=key,Body=b'corrupt',Metadata={'sha256':digest})
        break
    archive[key] = base64.b64encode(store.read(pid,key,size,digest)).decode()
if mode == 'backup':
    print(json.dumps(archive))
"""
INVENTORY = """
SELECT version_num FROM alembic_version;
SELECT project_id,user_id,role FROM project_members WHERE active=1 ORDER BY 1,2;
SELECT project_id,task_id,status,task_version FROM tasks ORDER BY 1,2;
SELECT id,status FROM workflow_gates ORDER BY 1;
SELECT id,status,attempt_no,lease_until FROM snapshot_jobs ORDER BY 1;
SELECT run_id,attempt_no,state,reserved FROM model_attempts ORDER BY 1,2;
SELECT id,kind,SHA2(markdown,256) FROM documents ORDER BY 1;
SELECT id,stage_version,decision FROM acceptance_rounds ORDER BY 1;
"""


class Stack:
    def __init__(self, dist: Path):
        self.name = "cpac-drill-" + secrets.token_hex(8)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.origin = f"http://127.0.0.1:{port}"
        self.env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                    "CPAC_DIST": str(dist), "CPAC_PORT": str(port),
                    "CPAC_DB": secrets.token_hex(24), "CPAC_ROOT": secrets.token_hex(24),
                    "CPAC_ACCESS": secrets.token_hex(10), "CPAC_SECRET": secrets.token_hex(24)}

    def compose(self, *args: str, data: bytes = b"") -> bytes:
        return subprocess.run([*DOCKER, "compose", "--env-file", os.devnull, "-p", self.name,
                               "-f", str(ROOT/"deploy/compose.yaml"), *args], env=self.env,
                              check=True, input=data, stdout=subprocess.PIPE).stdout

    def sql(self, query: str) -> bytes:
        return self.compose("exec", "-T", "db", "sh", "-c", MYSQL, data=query.encode())

    def objects(self, mode: str, data: bytes = b"") -> bytes:
        return self.compose("run", "--rm", "-T", "--no-deps", "api", "python", "-c",
                            OBJECTS, mode, data=data)

    def up(self) -> None:
        self.compose("up", "-d", "--wait", "--wait-timeout", "100")
        assert httpx.get(self.origin, trust_env=False).status_code == 200

    @contextmanager
    def login(self, name: str = "leader") -> Iterator[httpx.Client]:
        with httpx.Client(base_url=self.origin, trust_env=False, timeout=15,
                          headers={"Origin": self.origin, "X-Requested-With": "cpac"}) as c:
            r = c.post("/api/auth/demo/"+name).raise_for_status()
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            yield c


@contextmanager
def isolated(dist: Path):
    stack = Stack(dist)
    stack.compose("config", "--quiet")
    try:
        yield stack
    finally:
        stack.compose("down", "-v")


def post(c: httpx.Client, path: str, **body) -> dict:
    return c.post(path, json=body, headers={"Idempotency-Key": uuid4().hex}).raise_for_status().json()


def dispatch(c: httpx.Client, count: int):
    pid, p, gate = pending_srs(c)
    decision(c, p, gate).raise_for_status()
    run_command(c, pid, "plan", action="GENERATE_PLAN").raise_for_status()
    plan, = c.get(p+"/gates").json()
    draft = plan["draft"]
    template = draft["tasks"][0]
    draft["tasks"] = [{**template, "id": f"T{n}", "assignee_id": 1 if count == 1 else None,
                       "delivery": "环境", "type": "REPORT",
                       "checks": [{**check, "id": f"T{n}-C{i}"}
                                  for i, check in enumerate(template["checks"], 1)]}
                      for n in range(1, count+1)]
    run_command(c, pid, "edit", action="GENERATE_PLAN", context_run_id=plan["run_id"],
                draft=draft).raise_for_status()
    plan, = c.get(p+"/gates").json()
    decision(c, p, plan, "dispatch").raise_for_status()
    assert len(c.get(p+"/tasks").json()) == count
    return p, plan


def recovery(source: Stack, dist: Path, *, interactive: bool = False) -> None:
    with source.login() as c, source.login("teacher") as teacher:
        _, pending, gate = pending_srs(c)
        p, plan = dispatch(c, 1)
        task = p+"/tasks/T1"
        post(c, task+"/start", task_version=1)
        raw = docx("环境", "本机演练")
        sid = c.post(task+"/submissions", data={"task_version": "2"},
                     files={"file": ("report.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                     headers={"Idempotency-Key": uuid4().hex}).raise_for_status().json()["submission_id"]
        for _ in range(40):
            if c.get(task+"/submissions").json()["rounds"][0]["review_status"] == "INCONCLUSIVE":
                break
            time.sleep(.25)
        post(teacher, f"{task}/submissions/{sid}/review-decisions", review_round=1, decision="PASS",
             reason="材料完整", evidence_ids=[f"E{sid}"])
        rid = post(c, p+"/acceptance-rounds", stage_version=c.get(p).json()["stage_version"])["acceptance_round_id"]
        qa = p+f"/acceptance-rounds/{rid}"
        snapshot = teacher.get(qa).json()
        docs = [f"{p}/documents/{d['id']}/download" for d in c.get(p+"/documents").json()]
        originals = [c.get(path).raise_for_status().content for path in docs]
    if interactive:
        print(f"本机演示 {source.origin} · 教师待验收项目 {p}", flush=True)
        input("按回车释放本次演示资源")
        return
    source.compose("stop", "web", "api")
    inventory = source.sql(INVENTORY)
    # 停写期间一并保存会话表结构，排除全部会话行。恢复时无需再访问源库。
    assert int(source.sql("SELECT COUNT(*) FROM browser_sessions")) > 0
    dump = source.compose("exec", "-T", "db", "sh", "-c", BUSINESS)
    dump += source.compose("exec", "-T", "db", "sh", "-c", SESSION_SCHEMA)
    objects = source.objects("backup")
    source.up()
    with source.login() as c:
        assert c.get(pending+"/gates").json() == [gate]
        assert c.get(qa).json() == snapshot
    print("重启后待决与验收基线一致", flush=True)
    source.compose("stop")
    assert not source.compose("ps", "--status", "running", "-q").strip()
    with isolated(dist) as target:
        start = time.monotonic()
        target.compose("up", "-d", "--wait", "db", "files")
        assert not target.sql("SHOW TABLES")
        target.compose("exec", "-T", "db", "sh", "-c", MYSQL, data=dump)
        assert target.sql("SELECT COUNT(*) FROM browser_sessions").strip() == b"0"
        print("源环境已停止，备份还原会话表结构且无历史会话", flush=True)
        assert inventory == target.sql(INVENTORY)
        target.objects("restore", objects)
        target.up()
        with target.login() as c:
            assert c.get(pending+"/gates").json() == [gate]
            assert c.get(qa).json() == snapshot
            assert c.get(p+f"/artifacts/{sid}").content == raw
            assert originals == [c.get(path).raise_for_status().content for path in docs]
            decision(c, p, plan, "dispatch").raise_for_status()
            assert len(c.get(p+"/tasks").json()) == 1
            assert len(c.get(p+"/documents").json()) == len(originals)
        print(f"配套恢复完成，重登、原件、派发重放和 {len(docs)} 份导出重建通过，耗时 {time.monotonic()-start:.1f}s", flush=True)
        target.objects("corrupt")
        with target.login("teacher") as teacher:
            result = teacher.post(qa+"/decision", headers={"Idempotency-Key": uuid4().hex}, json={
                "decision": "ARCHIVE", "stage_version": snapshot["stage_version"], "reason": "复查",
                "evaluations": [{"item_id": i["item_id"], "confirmed": True, "comment": "现场检查"}
                                for i in snapshot["items"]]})
            assert result.status_code == 409 and result.json()["code"] == "EVIDENCE_MISMATCH"
            assert teacher.get(qa).json() == snapshot
        print("已验证损坏原件阻止归档", flush=True)


def sample(client: httpx.Client, path: str, count: int) -> list[list[float | None]]:
    rows = []
    for _ in range(count):
        row = [None] * 4
        try:
            start = time.perf_counter()
            assert len(client.get(path+"/tasks").raise_for_status().json()) == 20
            row[0] = (time.perf_counter()-start)*1000
            start = time.perf_counter()
            pid = post(client, "/api/projects", course_id=1, title="虚构样例", initial_requirement="学生预约设备")["id"]
            row[1] = (time.perf_counter()-start)*1000
            start = time.perf_counter()
            run = run_command(client, pid, uuid4().hex)
            assert run.status_code == 202
            rid = run.json()["run_id"]
            row[2] = (time.perf_counter()-start)*1000
            with client.stream("GET", f"/api/projects/{pid}/agent-runs/{rid}/events") as stream:
                stream.raise_for_status()
                for line in stream.iter_lines():
                    if line.startswith("data: "):
                        assert json.loads(line[6:]) == {"run_id": rid, "status": "NEEDS_HUMAN"}
                        row[3] = (time.perf_counter()-start)*1000
                        break
        except (httpx.HTTPError, ValueError, AssertionError, KeyError):
            pass
        rows.append(row)
    return rows


def load(stack: Stack) -> None:
    """三个计时轮次，每轮十名虚构组长各执行十组串联请求。"""
    users = [f"drill{i}" for i in range(10)]
    with ExitStack() as resources, ThreadPoolExecutor(max_workers=10) as pool:
        teams = []
        for name in users:
            stack.sql(f"""
                INSERT INTO users(username,display_name,password_hash,role,demo)
                SELECT '{name}','{name}',password_hash,'STUDENT',1 FROM users WHERE id=1;
                INSERT INTO course_enrollments(course_id,user_id,can_create) VALUES(1,LAST_INSERT_ID(),1);
            """)
            c = resources.enter_context(stack.login(name))
            teams.append((c, dispatch(c, 20)[0]))
        passed = True
        for number in range(4):
            futures = [pool.submit(sample, client, path, 10 if number else 1) for client, path in teams]
            rows = [row for future in futures for row in future.result()]
            for i, (label, threshold) in enumerate(zip(("任务读取", "立项", "受理", "SSE"),
                                                       (500, 500, 1000, 2000), strict=True)):
                times = sorted(row[i] if row[i] is not None else math.inf for row in rows)
                errors = times.count(math.inf)
                p50, p95 = [times[math.ceil(len(times)*q)-1] for q in (.5, .95)]
                print(f"轮 {number} {label} n={len(times)} 错误={errors} P50={p50:.1f} P95={p95:.1f} ms", flush=True)
                passed &= not errors and p95 <= threshold
        if not passed:
            raise RuntimeError("出现错误或超时，请检查分项结果")


def upgrade(stack: Stack) -> None:
    """旧库内注入崩溃前状态，禁止实际发起外部调用。"""
    stack.compose("up", "-d", "--wait", "db", "files")
    stack.compose("run", "--rm", "-T", "--no-deps", "api", "python", "-c", """
from server import Config, command, database, seed
command.upgrade(Config("alembic.ini"), "0009_progress")
seed(database(), compose=True)
""")
    assert stack.sql("SELECT version_num FROM alembic_version").strip() == b"0009_progress"
    before = stack.sql("SELECT id,title,stage,stage_version FROM projects ORDER BY id")
    stack.sql("""
        INSERT INTO repository_bindings VALUES (1,1,1,'sample/course','main',0,UTC_TIMESTAMP());
        INSERT INTO snapshot_jobs(project_id,actor_id,binding_version,stage_version,member_version,
            branch,sha,request_key,body_hash,created_at,status,attempt_no,lease_until)
        VALUES(1,1,1,1,1,'main',REPEAT('a',40),'expired',RANDOM_BYTES(32),UTC_TIMESTAMP(),
               'RUNNING',1,UTC_TIMESTAMP()-INTERVAL 1 HOUR);
        INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,input_revision,
            result,request_key,body_hash,created_at)
        VALUES(1,1,'req_analyst','GENERATE_SRS','REAL','RUNNING',1,'{}','expired',RANDOM_BYTES(32),UTC_TIMESTAMP());
        SET @rid=LAST_INSERT_ID();
        INSERT INTO model_jobs(run_id,project_id,config_version,model,stage_version,context,expires_at)
        VALUES(@rid,1,REPEAT('b',64),'offline',1,'{}',UTC_TIMESTAMP()-INTERVAL 1 HOUR);
        INSERT INTO model_attempts(run_id,attempt_no,project_id,role_code,period,state,reserved,created_at)
        VALUES(@rid,1,1,'req_analyst',UTC_DATE(),'SENT',100,UTC_TIMESTAMP());
        INSERT INTO model_budgets(period,scope_id,token_limit,reserved)
        VALUES(UTC_DATE(),0,1000,100),(UTC_DATE(),1,1000,100);
    """)
    stack.up()
    for _ in range(2):
        assert stack.sql("SELECT version_num FROM alembic_version").strip() == b"0010_acceptance"
        assert stack.sql("SELECT id,title,stage,stage_version FROM projects ORDER BY id") == before
        assert stack.sql("SELECT status,error_code,active_slot FROM snapshot_jobs").strip() == b"FAILED\tTIMEOUT\tNULL"
        assert stack.sql("SELECT state,reserved FROM model_attempts").strip() == b"UNKNOWN\t100"
        assert stack.sql("SELECT reserved FROM model_budgets").split() == [b"100", b"100"]
        assert stack.sql("SELECT status FROM agent_runs").strip() == b"FAILED"
        if _ == 0:
            stack.compose("stop", "web", "api")
            stack.up()
    print("0009 → 0010 升级及再次重启，项目不变、过期槽释放、未知调用保持双层占额，无重复尝试")


def main() -> None:
    if not __debug__:
        raise RuntimeError("演练必须启用断言")
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=["recovery", "load", "upgrade", "demo"])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        dist = Path(tmp)/"dist"
        subprocess.run(["npm", "--prefix", str(ROOT/"frontend"), "run", "build", "--",
                        "--outDir", str(dist)], check=True)
        with isolated(dist) as source:
            if args.scenario == "upgrade":
                upgrade(source)
                return
            source.up()
            if args.scenario in ("recovery", "demo"):
                recovery(source, dist, interactive=args.scenario == "demo")
            else:
                load(source)


if __name__ == "__main__":
    main()

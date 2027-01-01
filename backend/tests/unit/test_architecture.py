"""保护重构后的模块依赖和两种模式的 HTTP 契约。"""
import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

import pytest
from fastapi.openapi.utils import get_openapi

from app import main

APP = Path(main.__file__).parent


def test_application_imports_are_acyclic():
    """同时检查模块级和函数内的导入，避免延迟导入掩盖环。"""
    modules = {}
    for source in APP.rglob("*.py"):
        name = ".".join(source.relative_to(APP.parent).with_suffix("").parts)
        modules[name.removesuffix(".__init__")] = source

    graph = TopologicalSorter()
    for name, source in modules.items():
        package = name if source.name == "__init__.py" else name.rpartition(".")[0]
        dependencies = set()
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                dependencies.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), package)
                dependencies.add(base)
                dependencies.update(f"{base}.{alias.name}" for alias in node.names)
        graph.add(name, *dependencies.intersection(modules))
    graph.prepare()


PROJECT = "/api/projects/{project_id}"
GATE = PROJECT + "/gates/{gate_id}"
STANDARD = {
    ("get", "/api/auth/config"): 200,
    ("post", "/api/auth/login"): 200,
    ("get", "/api/auth/me"): 200,
    ("post", "/api/auth/logout"): 204,
    ("get", "/api/courses"): 200,
    ("get", "/api/projects"): 200,
    ("get", PROJECT): 200,
    ("get", PROJECT + "/members"): 200,
}
COURSE = "/api/courses/{cid}"
STANDARD.update({
    ("get", COURSE + "/topics"): 200, ("get", COURSE + "/proposals"): 200,
    ("post", COURSE + "/topics"): 201, ("post", COURSE + "/proposals"): 201,
    ("post", COURSE + "/topics/{sid}/claim"): 201,
    ("post", COURSE + "/proposals/{sid}/decision"): 200,
})
TEAM = "/api/projects/{pid}"
STANDARD.update({
    ("post", "/api/courses"): 201,
    ("get", COURSE + "/enrollments"): 200,
    **{(method, path): code for path in ("/api/me/profile", COURSE + "/policy",
                                        COURSE + "/enrollments/{uid}")
       for method, code in (("get", 200), ("put", 204))},
    ("put", TEAM + "/members/{uid}"): 204,
    ("delete", TEAM + "/members/{uid}"): 204,
    ("get", TEAM + "/transfers"): 200,
    ("post", TEAM + "/transfers"): 201,
    ("post", TEAM + "/transfers/{tid}/accept"): 200,
    ("get", TEAM + "/tasks"): 200,
    ("get", TEAM + "/tasks/{tid}"): 200,
    ("put", TEAM + "/tasks/{tid}/assignee"): 204,
    ("post", TEAM + "/tasks/{tid}/start"): 200,
    ("get", TEAM + "/timeline"): 200,
})
ADMIN = "/api/admin/"
STANDARD.update({
    **{("get", ADMIN+resource): 200 for resource in
       ("users/{id}/access", "agents", "agents/{role_code}", "agents/{role_code}/versions",
        "health", "usage", "logs", "audit-events")},
    ("put", ADMIN+"users/{id}/access"): 200,
    ("post", ADMIN+"agents/{role_code}/versions"): 201,
})
for kind in ("users", "colleges", "majors", "classes"):
    STANDARD.update({("get", ADMIN+kind): 200, ("post", ADMIN+kind): 201,
                     ("get", ADMIN+kind+"/{id}"): 200, ("patch", ADMIN+kind+"/{id}"): 200})
DEMO = {
    ("get", TEAM + "/requirement-changes"): 200,
    ("post", TEAM + "/requirement-changes"): 201,
    ("post", TEAM + "/requirement-changes/{cid}/decision"): 200,
    ("get", TEAM + "/statistics"): 200,
    ("get", TEAM + "/usage"): 200,
    ("get", TEAM + "/risks"): 200,
    ("post", TEAM + "/inspections"): 200,
    ("get", "/api/agents"): 200,

    ("post", "/api/auth/demo/{username}"): 200,
    ("post", PROJECT + "/agent-runs"): 202,
    ("get", PROJECT + "/agent-runs/{run_id}"): 200,
    ("get", PROJECT + "/agent-runs/{run_id}/events"): 200,
    ("get", PROJECT + "/gates"): 200,
    ("post", GATE + "/revisions"): 202,
    ("post", GATE + "/decision"): 200,
    ("get", PROJECT + "/documents"): 200,
    ("get", PROJECT + "/documents/{document_id}"): 200,
    ("get", PROJECT + "/documents/{document_id}/download"): 200,
}


@pytest.mark.parametrize("demo", [False, True], ids=["standard", "demo"])
def test_api_contract(monkeypatch, demo):
    """只组装路由，不启动生命周期、访问数据库或调用模型。"""
    monkeypatch.setenv("APP_MODE", "demo" if demo else "standard")
    monkeypatch.setenv("APP_ORIGIN", "http://127.0.0.1:8010" if demo else "https://example.org")
    monkeypatch.setenv("DB_NAME", "cpac_demo_contract_test")
    monkeypatch.setenv("CPAC_MODEL_MODE", "SAMPLE")
    monkeypatch.setattr(main, "database", lambda: None)
    app = main.create_app()
    expected = STANDARD | DEMO if demo else STANDARD
    paths = get_openapi(title="API", version="1", routes=app.routes)["paths"]
    assert len(app.routes) == len(expected)
    assert {(method, path) for path, methods in paths.items() for method in methods} == set(expected)
    for (method, path), status in expected.items():
        assert str(status) in paths[path][method]["responses"]

    models = {}
    for path, methods in paths.items():
        body = methods.get("post", {}).get("requestBody")
        if body:
            assert body["required"]
            schema = body["content"]["application/json"]["schema"]
            models[path] = [ref["$ref"].split("/")[-1] for ref in schema.get("anyOf", [schema])]
    inputs = {"/api/auth/login": ["Login"], COURSE + "/topics": ["TopicInput"],
              COURSE + "/proposals": ["TopicInput"], COURSE + "/topics/{sid}/claim": ["Claim"],
              COURSE + "/proposals/{sid}/decision": ["TopicDecision"]}
    inputs.update({"/api/courses": ["Course"], TEAM + "/transfers": ["Transfer"],
                   TEAM + "/tasks/{tid}/start": ["Start"]})
    inputs.update({ADMIN+"users": ["NewUser"], ADMIN+"agents/{role_code}/versions": ["Publish"],
                   **{ADMIN+k: ["NewOrg"] for k in ("colleges", "majors", "classes")}})
    if demo:
        inputs[PROJECT + "/agent-runs"] = ["GenerateSRS", "GeneratePlan", "Assistance", "WeeklyBrief",
                                           "ReviewRequest", "HelpRequest", "SupervisionRequest",
                                           "AssessmentRequest"]
        inputs[TEAM + "/requirement-changes"] = ["Change", "Structure"]
        inputs[TEAM + "/requirement-changes/{cid}/decision"] = ["Resolution"]
        inputs[TEAM + "/inspections"] = ["Inspection"]
        inputs[GATE + "/revisions"] = ["Revision"]
        inputs[GATE + "/decision"] = ["Decision"]
    assert models == inputs

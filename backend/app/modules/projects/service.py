"""组装项目详情。"""
from app.integrations.llm.provider import Provider
from app.modules.documents.repository import latest_srs
from app.modules.planning import service as plan_service
from app.modules.projects import repository as projects
from app.modules.requirements import repository as requirements


def overview(conn, user, project_id: int, demo: bool, cfg: Provider | None) -> dict:
    row = projects.project(conn, user, project_id)
    data = projects.detail(conn, row)
    if (demo and cfg and cfg.supervision_enabled and cfg.allows(row)
            and ((row.stage == "DEVELOPMENT" and row.project_role in ("LEADER", "TEACHER"))
                 or (row.stage == "QA_ACCEPTANCE" and row.project_role == "TEACHER"))):
        data["supervision_model"] = cfg.model
    if (demo and row.stage == "DEVELOPMENT" and cfg and cfg.delivery_enabled
            and cfg.allows(row) and row.project_role != "TEACHER"):
        data["delivery_model"] = cfg.model
    if demo and row.project_role == "TEACHER" and row.stage == "REQUIREMENT":
        data["actions"].append("VIEW_GATE_SUMMARY")
    if demo and row.stage != "REQUIREMENT":
        doc = latest_srs(conn, project_id)
        if doc:
            data["requirement_version"] = doc.version
            data["requirement_document_id"] = doc.id
            data["planning"] = plan_service.view(conn, row)
            if row.stage == "DESIGN_PLANNING" and row.project_role == "LEADER":
                data["actions"].append("GENERATE_PLAN")
                current = requirements.latest(conn, project_id)
                if cfg and cfg.planning_enabled and cfg.allows(row) and current and current.mode == "REAL":
                    data["planning"]["model"] = cfg.model
    if demo and row.project_role == "LEADER" and row.stage == "REQUIREMENT":
        current = requirements.latest(conn, project_id)
        if cfg and cfg.requirements_enabled and cfg.allows(row) and (not current or current.mode == "REAL"):
            data["requirement_model"] = cfg.model
        data["requirement_run_id"] = current.run_id if current else None
        data["actions"].append("GENERATE_SRS")
    return data

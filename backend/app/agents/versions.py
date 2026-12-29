"""演示部署只读角色版本。真实运行另由 model_jobs 冻结供应商配置。"""
import json

VERSIONS = {
    "req_analyst": "srs-v1",
    "arch_planner": "plan-v1",
    "dev_assistant": "assistance-v1",
    "quality_reviewer": "review-v1",
    "progress_supervisor": "progress-v1",
}


def freeze(*roles: str) -> str:
    """仅保存当次参与者，避免回放时引用当前部署。"""
    return json.dumps({role: VERSIONS[role] for role in roles})

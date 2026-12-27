"""创建数据库连接池，生命周期由应用入口管理。"""
import os

from sqlalchemy import URL, Engine, create_engine


def database() -> Engine:
    url = URL.create(
        "mysql+pymysql", username=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "127.0.0.1"), port=int(os.environ.get("DB_PORT", "3306")),
        database=os.environ["DB_NAME"], query={"charset": "utf8mb4"},
    )
    return create_engine(url, isolation_level="READ COMMITTED", pool_pre_ping=True,
                         hide_parameters=True, connect_args={"connect_timeout": 5})

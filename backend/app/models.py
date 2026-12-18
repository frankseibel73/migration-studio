from datetime import datetime

from pydantic import BaseModel


class ConnectionIn(BaseModel):
    server: str
    port: int = 1433
    database_name: str
    username: str
    password: str | None = None  # None keeps the existing password
    trust_cert: bool = True


class ConnectionOut(BaseModel):
    server: str
    port: int
    database_name: str
    username: str
    trust_cert: bool
    has_password: bool


class ProjectIn(BaseModel):
    name: str
    description: str = ""


class ProjectSummary(BaseModel):
    id: int
    name: str
    description: str
    updated_at: datetime


class ProjectDetail(ProjectSummary):
    created_at: datetime
    source: ConnectionOut | None = None
    destination: ConnectionOut | None = None


class Event(BaseModel):
    id: int
    at: datetime
    kind: str
    detail: dict


class TestResult(BaseModel):
    __test__ = False
    ok: bool
    message: str

from typing import Literal

from pydantic import BaseModel


class HealthData(BaseModel):
    status: Literal["ok"]
    service: str
    environment: str


class HealthResponse(BaseModel):
    data: HealthData

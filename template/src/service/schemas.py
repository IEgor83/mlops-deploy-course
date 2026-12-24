from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ContractType = Literal["month-to-month", "one_year", "two_year"]
InternetService = Literal["fiber", "dsl", "none"]
PaymentMethod = Literal[
    "electronic_check",
    "mailed_check",
    "bank_transfer",
    "credit_card",
]

CUSTOMER_EXAMPLE = {
    "tenure_months": 12,
    "monthly_charges": 79.5,
    "total_charges": 954.0,
    "contract_type": "month-to-month",
    "internet_service": "fiber",
    "payment_method": "electronic_check",
    "num_support_calls": 3,
    "has_tech_support": 0,
    "is_senior": 0,
    "avg_monthly_gb": 45.0,
}


class Customer(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        json_schema_extra={"examples": [CUSTOMER_EXAMPLE]},
    )
    customer_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
    )
    tenure_months: int = Field(
        ...,
        ge=0,
        le=200,
        description="Стаж клиента в месяцах",
    )
    monthly_charges: float = Field(..., ge=0, le=1000)
    total_charges: float | None = Field(None, ge=0)

    contract_type: ContractType
    internet_service: InternetService
    payment_method: PaymentMethod

    num_support_calls: int = Field(..., ge=0, le=100)
    has_tech_support: int = Field(..., ge=0, le=1)
    is_senior: int = Field(..., ge=0, le=1)
    avg_monthly_gb: float = Field(..., ge=0, le=5000)


class BatchRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"items": [CUSTOMER_EXAMPLE]}]},
    )

    items: list[Customer] = Field(
        ...,
        min_length=1,
        max_length=1000,
    )


class Prediction(BaseModel):
    churn_probability: float = Field(..., ge=0, le=1)
    churn: Literal[0, 1]
    threshold: float = Field(..., ge=0, le=1)
    model_version: str


class BatchPrediction(BaseModel):
    predictions: list[Prediction]
    count: int


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    model_loaded: bool
    model_version: str


class FeatureContribution(BaseModel):
    feature: str
    contribution: float


class Explanation(BaseModel):
    method: Literal[
        "linear_contribution",
        "global_importance",
    ]
    top_features: list[FeatureContribution]
    model_version: str
    description: str


class VersionResponse(BaseModel):
    service_version: str
    model_version: str

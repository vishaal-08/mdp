from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Source = Literal["wearable", "synthetic"]
Quality = Literal["ok", "noisy", "invalid", "unavailable"]
Label = Literal["stress", "non_stress"]
Probability = Annotated[float, Field(ge=0, le=1)]
Axis = Annotated[float, Field(ge=-16, le=16)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class Rates(Contract):
    ppg_hz: int = Field(ge=1, le=200, strict=True)
    acc_hz: int = Field(ge=1, le=100, strict=True)
    temp_hz: int = Field(ge=1, le=10, strict=True)
    eda_hz: int | None = Field(default=None, ge=1, le=32, strict=True)


class SignalQuality(Contract):
    ppg: Quality
    acc: Quality
    temp: Quality
    heart_rate: Quality
    eda: Quality | None = None


def utc(value: datetime) -> datetime:
    if value.utcoffset() is None or value.microsecond % 1000:
        raise ValueError("Use a timezone-aware timestamp with millisecond precision")
    return value.astimezone(timezone.utc)


class Batch(Contract):
    session_id: UUID = Field(strict=False)
    session_started_at: datetime = Field(strict=False)
    purpose: Literal["monitoring", "calibration"]
    source: Source
    sequence: int = Field(ge=0, le=2147483647, strict=True)
    rates: Rates
    quality: SignalQuality
    ppg_ir_counts: list[Annotated[int, Field(ge=0, le=262143, strict=True)]] | None
    acc_g: list[Annotated[list[Axis], Field(min_length=3, max_length=3)]] | None
    skin_temp_c: list[Annotated[float, Field(ge=0, le=60)]] | None
    heart_rate_bpm: float | None = Field(ge=25, le=250)
    eda_us: list[Annotated[float, Field(ge=0, le=1000)]] | None = None

    @model_validator(mode="after")
    def check_samples(self):
        self.session_started_at = utc(self.session_started_at)
        channels = (
            ("ppg", self.ppg_ir_counts, self.rates.ppg_hz),
            ("acc", self.acc_g, self.rates.acc_hz),
            ("temp", self.skin_temp_c, self.rates.temp_hz),
            ("heart_rate", self.heart_rate_bpm, None),
        )
        eda_configured = self.rates.eda_hz is not None
        if eda_configured != (self.quality.eda is not None):
            raise ValueError("EDA quality and rate must both be declared when EDA is configured")
        if eda_configured or self.eda_us is not None:
            channels += (("eda", self.eda_us, self.rates.eda_hz),)
        for name, samples, rate in channels:
            quality = getattr(self.quality, name)
            if quality is None or (samples is not None) != (quality in ("ok", "noisy")):
                raise ValueError(f"{name}: sample presence must match quality")
            if samples is not None and rate is not None and len(samples) != 10 * rate:
                raise ValueError(f"{name}: expected {10 * rate} samples")
        return self

    def wire(self):
        payload = self.model_dump(mode="json")
        if self.rates.eda_hz is None:
            payload["rates"].pop("eda_hz")
            payload["quality"].pop("eda")
            payload.pop("eda_us")
        return payload


class Prediction(Contract):
    window_id: UUID = Field(strict=False)
    model_version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:+-]{0,95}$")
    status: Literal["scored", "skipped"]
    label: Label | None
    stress_probability: Probability | None
    confidence: Probability | None
    decision_threshold: Probability | None
    reason: Literal["missing_signal", "low_signal_quality", "high_motion",
                    "calibration_required", "model_unavailable"] | None
    predicted_at: datetime = Field(strict=False)

    @model_validator(mode="after")
    def check_result(self):
        self.predicted_at = utc(self.predicted_at)
        scores = (self.label, self.stress_probability, self.confidence, self.decision_threshold)
        if self.status == "skipped":
            if any(value is not None for value in scores) or self.reason is None:
                raise ValueError("Skipped predictions need a reason and null scores")
        else:
            if any(value is None for value in scores) or self.reason is not None:
                raise ValueError("Scored predictions need scores and a null reason")
            stress = self.stress_probability >= self.decision_threshold
            expected = self.stress_probability if stress else 1 - self.stress_probability
            if self.label != ("stress" if stress else "non_stress") or abs(self.confidence - expected) > 1e-6:
                raise ValueError("Label and confidence must agree with probability and threshold")
        return self

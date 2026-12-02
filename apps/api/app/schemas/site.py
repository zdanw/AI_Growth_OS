from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Active ISO 4217 codes (plus a few recently retired ones kept for legacy rows).
ISO_4217_CURRENCIES = frozenset(
    """
    AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB
    BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF CHW CLF CLP CNY COP COU CRC CUC
    CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF
    GTQ GYD HKD HNL HRK HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR
    KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP
    MRU MUR MVR MWK MXN MXV MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP
    PKR PLN PYG QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SLL SOS SRD
    SSP STN SVC SYP SZL THB TJS TMT TND TOP TRY TTD TWD TZS UAH UGX USD USN UYI
    UYU UYW UZS VED VES VND VUV WST XAF XAG XAU XBA XBB XBC XBD XCD XDR XOF XPD
    XPF XPT XSU XTS XUA XXX YER ZAR ZMW ZWL
    """.split()
)


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"timezone must be a valid IANA timezone: {value!r}") from exc
    return value


def validate_currency(value: str) -> str:
    code = value.upper()
    if code not in ISO_4217_CURRENCIES:
        raise ValueError(f"currency must be an ISO 4217 code: {value!r}")
    return code


def normalize_hostname(value: str) -> str:
    """Accept bare hosts or URLs; store hostname only (no scheme/path/port)."""
    raw = value.strip().lower()
    if not raw:
        raise ValueError("hostname must not be empty")
    candidate = raw if "://" in raw else f"https://{raw}"
    host = urlsplit(candidate).hostname
    if not host:
        raise ValueError(f"invalid hostname: {value!r}")
    return host.rstrip(".")


class SiteCreate(BaseModel):
    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    currency: str = Field(min_length=3, max_length=3)
    allowed_hosts: list[str] = Field(default_factory=list)

    @field_validator("domain")
    @classmethod
    def _check_domain(cls, value: str) -> str:
        return normalize_hostname(value)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_allowed_hosts(cls, value: list[str]) -> list[str]:
        return [normalize_hostname(v) for v in value]

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        return validate_timezone(value)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str) -> str:
        return validate_currency(value)


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    domain: str | None = Field(default=None, min_length=1)
    timezone: str | None = Field(default=None, min_length=1)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    allowed_hosts: list[str] | None = None

    @field_validator("domain")
    @classmethod
    def _check_domain(cls, value: str | None) -> str | None:
        return None if value is None else normalize_hostname(value)

    @field_validator("allowed_hosts")
    @classmethod
    def _check_allowed_hosts(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else [normalize_hostname(v) for v in value]

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str | None) -> str | None:
        return None if value is None else validate_timezone(value)

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str | None) -> str | None:
        return None if value is None else validate_currency(value)


class SiteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    domain: str
    timezone: str
    currency: str
    allowed_hosts: list[str]
    created_at: datetime
    updated_at: datetime


class SiteListResponse(BaseModel):
    items: list[SiteOut]
    next_cursor: str | None = None

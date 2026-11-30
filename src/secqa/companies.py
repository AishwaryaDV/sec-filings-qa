"""The indexed companies, from config/companies.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, field_validator

COMPANIES_PATH = Path(__file__).resolve().parents[2] / "config" / "companies.yaml"


class Company(BaseModel):
    name: str
    ticker: str
    cik: str  # 10 digits with leading zeros, as data.sec.gov expects
    pair: str
    aliases: list[str]

    @field_validator("cik")
    @classmethod
    def _ten_digits(cls, value: str) -> str:
        if len(value) != 10 or not value.isdigit():
            raise ValueError(f"CIK must be 10 digits with leading zeros, got {value!r}")
        return value


def load_companies(path: str | Path = COMPANIES_PATH) -> list[Company]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [Company(**c) for c in data["companies"]]


def by_ticker(ticker: str, path: str | Path = COMPANIES_PATH) -> Company:
    for company in load_companies(path):
        if company.ticker == ticker.upper():
            return company
    known = ", ".join(c.ticker for c in load_companies(path))
    raise KeyError(f"unknown ticker {ticker!r}; indexed: {known}")

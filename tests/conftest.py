import json
import sqlite3
from pathlib import Path

import pytest

from seller import config
from seller import db as store


@pytest.fixture
def settings(tmp_path: Path) -> config.Settings:
    return config.Settings(
        brand="TestBrand", public_url="https://t.example", address="1 Test St, Newark NJ", data=tmp_path / "data",
        stripe_secret="whsec_test", links={"pilot": "https://pay/p", "standard": "https://pay/s", "topup": "https://pay/t"},
        admin_token="admintoken",
    )


@pytest.fixture
def conn(settings):
    return store.connect(settings.db_path)


@pytest.fixture
def aihawk_home(tmp_path: Path) -> Path:
    """A minimal applier folder: the two tables the bridge reads, and an applied.csv."""
    home = tmp_path / "client"
    (home / "data").mkdir(parents=True)
    db = sqlite3.connect(home / "data" / "jobs.db")
    db.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, company TEXT, title TEXT, location TEXT, url TEXT, status TEXT)")
    db.execute("CREATE TABLE fit_scores (job_id TEXT PRIMARY KEY, certainty REAL, matched TEXT, missing TEXT, blockers TEXT)")
    rows = [
        ("j1", "Acme", "Data Analyst", "NYC", "https://acme/1", "new", 0.95, ["SQL"], ["Tableau"], []),
        ("j2", "Acme", "Data Analyst II", "NYC", "https://acme/2", "new", 0.9, ["SQL"], [], []),
        ("j3", "Beta", "Analyst", "Remote", "https://beta/1", "new", 0.85, ["Excel"], [], ["Clearance"]),
        ("j4", "Gamma", "BI Analyst", "NJ", "https://gamma/1", "new", 0.8, ["SQL"], ["dbt"], []),
        ("j5", "Delta", "Clerk", "NJ", "https://delta/1", "new", 0.3, [], [], []),
    ]
    for r in rows:
        db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)", r[:6])
        db.execute("INSERT INTO fit_scores VALUES (?,?,?,?,?)", (r[0], r[6], json.dumps(r[7]), json.dumps(r[8]), json.dumps(r[9])))
    db.commit()
    db.close()
    (home / "applied.csv").write_text(
        "﻿When,Company,Role,Status,What the page said,Outreach draft (not sent),Posting,Final address,Screenshot,What was filled,Page text\n"
        "2026-12-01T10:00:00,Acme,Data Analyst,sent and confirmed,Thanks,,https://acme/1,,s1.png,,\n"
        "2026-12-01T11:00:00,Gamma,BI Analyst,blocked,captcha,,https://gamma/1,,,,\n"
        "2026-12-02T09:00:00,Zeta,Analyst,sent and confirmed,Thanks,,https://zeta/1,,s2.png,,\n",
        encoding="utf-8",
    )
    return home

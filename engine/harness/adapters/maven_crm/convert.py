"""Convert the Maven Analytics CRM Sales Opportunities CSV folder into harness extracts.

The dataset (a fictitious company, public domain) was not written by the harness's
generator. It holds `sales_pipeline.csv` (one row per opportunity), `products.csv`
(list prices) and `sales_teams.csv` (agent, manager, regional office). `accounts.csv`
is not read: the deals name their accounts, and nothing else in it is needed.

`write_extract(folder, out, as_of)` writes what the company's systems would have held
at 23:00 UTC on `as_of`: a Salesforce-shaped folder (User, Account, Opportunity,
OpportunityHistory) and a people-system folder (people). One call, one as-of date.

Mapping
-------
- Opportunity: `opportunity_id` is the Id; type is always New Business. Owner and
  creator are the sales agent (a User whose email matches the roster).
- Created: `engage_date` at 09:00Z. Closed: `close_date` at 17:00Z, stage Closed Won
  or Closed Lost. History carries exactly those two dated events and nothing else.
- Segment (the harness's lane dimension) is the owning agent's regional office
  (Central, East, West), carried as the roster's `segment`. It is known for every
  deal from the day it exists. The alternatives were worse: account fields are
  missing for every open deal that has no account, and product series splits the
  roster, not the sales force. The catalog maps office to segment through the owner.
- Source (the other lane dimension) is not recorded: every deal is Unknown.

Assumptions the data forces
---------------------------
- As-of knowledge: a deal engaged after `as_of` does not exist yet. A deal whose
  `close_date` is after `as_of` is open at `as_of`, whatever it later became.
- Prospecting rows (500) have no engage date, so no known date at all. They are left
  out; none ever closes in the file, so no outcome is hidden.
- Open deals and the amount before closing: the file has no amount for an open deal,
  so the amount is the product's list price, from the creation row on, for won and
  lost deals too. A won deal's amount becomes `close_value` on its closing row. A lost
  deal keeps its list price (the file's `close_value` for a loss is 0).
  A product spelled without its space ("GTXPro") matches the list entry ignoring
  spaces and case; one that still matches nothing has a null amount until it closes.
- No expected close date is recorded, so an open deal's CloseDate is its engage date
  (a placeholder, not a prediction). The engine reads CloseDate only for closed deals.
- Every won or lost deal has an account; open deals mostly do not. A deal with none is
  attached to one placeholder account, "(no account recorded)", because the contract
  requires an AccountId. Accounts become known with their first engaged deal.
- Roster: there are no hire or leave dates. Every agent is an AE with the assumed start
  2016-01-01, before any engage date, never leaving. Heads are therefore constant
  and fully ramped. Managers are not rostered. The team is the regional office, not
  the manager: the evidence builder takes one AE team per segment (it keeps the first
  team it meets in a segment, then fails on a head from another), and the file has two
  managers per office.
- History starts when the file does: closes run from 2017-03-01 and nothing closed
  before then is in the file, so a deal that closed earlier is absent, not lost.
- No leads, MQLs, campaigns, plan or stage history exist. Those objects are not
  extracted, so the evidence reports them unavailable, never empty.
"""

import csv
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from ...contract.manifest import build_manifest, write_manifest

ASSUMED_START = "2016-01-01"
NO_ACCOUNT = "(no account recorded)"
OPEN_STAGE, WON, LOST = "Engaging", "Closed Won", "Closed Lost"
_STAGE = {"Won": WON, "Lost": LOST}
CREATED_AT, CLOSED_AT = "T09:00:00Z", "T17:00:00Z"
EMAIL_DOMAIN = "example.com"


@dataclass(frozen=True)
class Deal:
    id: str
    agent: str
    product: str
    account: str
    stage: str  # Won, Lost or an open stage
    engaged: str  # YYYY-MM-DD, never empty here
    closed: str  # YYYY-MM-DD for Won and Lost, else ""
    value: str


def _read(path: Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _squash(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


def read_deals(folder: Path) -> list[Deal]:
    """The deals with an engage date; Prospecting rows have none and are dropped."""
    return [
        Deal(
            r["opportunity_id"],
            r["sales_agent"],
            r["product"],
            r["account"],
            r["deal_stage"],
            r["engage_date"],
            r["close_date"],
            r["close_value"],
        )
        for r in _read(folder / "sales_pipeline.csv")
        if r["engage_date"]
    ]


def read_offices(folder: Path) -> dict[str, str]:
    """Each sales agent's regional office."""
    return {
        r["sales_agent"]: r["regional_office"]
        for r in _read(folder / "sales_teams.csv")
    }


def _list_prices(folder: Path) -> dict[str, float]:
    return {
        _squash(r["product"]): float(r["sales_price"])
        for r in _read(folder / "products.csv")
    }


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")


def _closed(deal: Deal, as_of: date) -> bool:
    return deal.stage in _STAGE and date.fromisoformat(deal.closed) <= as_of


def _amount(deal: Deal, prices: dict[str, float], closed: bool):
    if closed and deal.stage == "Won":
        return float(deal.value)
    return prices.get(_squash(deal.product))


def _history(deal: Deal, prices, as_of: date) -> list[dict]:
    """The creation image, then the closing image once it has happened by `as_of`."""
    listed = _amount(deal, prices, False)
    images = [
        (f"{deal.id}-1", OPEN_STAGE, listed, deal.engaged, deal.engaged + CREATED_AT)
    ]
    if _closed(deal, as_of):
        images.append(
            (
                f"{deal.id}-2",
                _STAGE[deal.stage],
                _amount(deal, prices, True),
                deal.closed,
                deal.closed + CLOSED_AT,
            )
        )
    return [
        {
            "Id": n,
            "OpportunityId": deal.id,
            "StageName": stage,
            "Amount": amount,
            "CloseDate": close,
            "CreatedDate": at,
        }
        for n, stage, amount, close, at in images
    ]


def _opportunity(deal: Deal, last: dict, users, accounts) -> dict:
    stage = last["StageName"]
    return {
        "Id": deal.id,
        "AccountId": accounts[deal.account or NO_ACCOUNT]["Id"],
        "OwnerId": users[deal.agent]["Id"],
        "CreatedById": users[deal.agent]["Id"],
        "Sourcing_User__c": None,
        "CampaignId": None,
        "LeadSource": None,
        "Type": "New Business",
        "StageName": stage,
        "Amount": last["Amount"],
        "CloseDate": last["CloseDate"],
        "IsClosed": stage != OPEN_STAGE,
        "IsWon": stage == WON,
        "CreatedDate": deal.engaged + CREATED_AT,
        "SystemModstamp": last["CreatedDate"],
    }


def _users(agents: list[dict]) -> dict[str, dict]:
    return {
        a["sales_agent"]: {
            "Id": f"USR-{i:03d}",
            "Name": a["sales_agent"],
            "Email": f"{_slug(a['sales_agent'])}@{EMAIL_DOMAIN}",
            "Title": "Account Executive",
            "IsActive": True,
            "CreatedDate": ASSUMED_START + CREATED_AT,
            "SystemModstamp": ASSUMED_START + CREATED_AT,
        }
        for i, a in enumerate(sorted(agents, key=lambda a: a["sales_agent"]), 1)
    }


def _accounts(deals: list[Deal]) -> dict[str, dict]:
    first: dict[str, str] = {}
    for d in sorted(deals, key=lambda d: d.engaged):
        first.setdefault(d.account or NO_ACCOUNT, d.engaged)
    return {
        name: {
            "Id": f"ACC-{i:04d}",
            "Name": name,
            "Tier__c": None,
            "BillingCountry": None,
            "BillingCountryCode": None,
            "CreatedDate": when + CREATED_AT,
            "SystemModstamp": when + CREATED_AT,
        }
        for i, (name, when) in enumerate(sorted(first.items()), 1)
    }


def _people(agents: list[dict], users) -> list[dict]:
    return [
        {
            "person_id": f"P-{u['Id'][4:]}",
            "name": a["sales_agent"],
            "email": u["Email"],
            "role": "AE",
            "team": a["regional_office"],
            "segment": a["regional_office"],
            "region": None,
            "start_date": ASSUMED_START,
            "end_date": None,
        }
        for a in agents
        for u in [users[a["sales_agent"]]]
    ]


def _write(folder: Path, system: str, at: datetime, objects: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in objects.items():
        (folder / f"{name}.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows)
        )
    write_manifest(folder, build_manifest(folder, system, at))


def write_extract(source: Path, out: Path, as_of: date) -> Path:
    """Write `out/extract_<as_of>/{salesforce,people_system}` and return that folder."""
    source = Path(source)
    prices, agents = _list_prices(source), _read(source / "sales_teams.csv")
    deals = [d for d in read_deals(source) if date.fromisoformat(d.engaged) <= as_of]
    users, accounts = _users(agents), _accounts(deals)
    histories = {d.id: _history(d, prices, as_of) for d in deals}
    at = datetime(as_of.year, as_of.month, as_of.day, 23, tzinfo=UTC)
    base = Path(out) / f"extract_{as_of.isoformat()}"
    _write(
        base / "salesforce",
        "salesforce",
        at,
        {
            "User": list(users.values()),
            "Account": list(accounts.values()),
            "Opportunity": [
                _opportunity(d, histories[d.id][-1], users, accounts) for d in deals
            ],
            "OpportunityHistory": [r for d in deals for r in histories[d.id]],
        },
    )
    _write(
        base / "people_system", "people_system", at, {"people": _people(agents, users)}
    )
    return base

"""The contract layer: contracts, subscriptions, renewals and co-termed upsells.

A separate book generated after the new-business simulation (spec decision 1): it reads the
finished simulation, draws from its own keyed streams, numbers its records in its own ID ranges,
and never touches `sim.opps` or any other simulation collection. Customer-success people own every
renewal and expansion; no AE capacity is used.

Conventions (decisions 2 to 4):
- Terms are whole years on half-open intervals `[start, boundary)`, anchored to the customer's
  first start day; the displayed end is boundary - 1 day and a renewal starts on the boundary.
- Each customer has one seat quantity and one unit price for life, set at the first contract.
  Annual value is authoritative in integer cents; the unit price is annual value / quantity, an
  exact fraction used for display and for pricing seat changes.
- A co-termed upsell books `round_half_up(added annual cents * days active / term days)`.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from math import exp, log

from .params import ContractParams, ContractSegmentSpec


def _anniversary(anchor: date, years: int) -> date:
    """The anchor's day `years` later; February 29 shows as February 28 in a non-leap year."""
    try:
        return anchor.replace(year=anchor.year + years)
    except ValueError:
        return anchor.replace(year=anchor.year + years, day=28)


def term(anchor: date, k: int) -> tuple[date, date]:
    """The k-th term (0 is the first) of a relationship that started on `anchor`: (start, boundary)."""
    return _anniversary(anchor, k), _anniversary(anchor, k + 1)


def term_days(anchor: date, k: int) -> int:
    start, boundary = term(anchor, k)
    return (boundary - start).days


def display_end(boundary: date) -> date:
    return boundary - timedelta(days=1)


def round_half_up(numerator: int, denominator: int) -> int:
    """numerator / denominator to the nearest integer, halves up (both non-negative integers)."""
    return (2 * numerator + denominator) // (2 * denominator)


def unit_price(annual_cents: int, quantity: int) -> Fraction:
    """Cents per seat-year, exact: for display and for pricing seat changes, never stored."""
    return Fraction(annual_cents, quantity)


def seat_value(seats: int, annual_cents: int, quantity: int) -> int:
    """Annual cents of `seats` at the price of `quantity` seats for `annual_cents`."""
    if seats == quantity:
        return annual_cents
    return round_half_up(seats * annual_cents, quantity)


def seats_for(annual_cents: int, spec: ContractSegmentSpec, u: float) -> int:
    """The first contract's seats: a log-uniform target price, clamped to the segment's bounds."""
    lo, hi = spec.unit_price
    price_cents = 100 * exp(log(lo) + u * (log(hi) - log(lo)))
    seats = int(annual_cents / price_cents + 0.5)
    return max(spec.seats[0], min(spec.seats[1], seats), 1)


# ---- one customer's book ------------------------------------------------------------------

PREFIX = {"contract": "800", "sub": "a0S", "line": "00k", "opp": "006", "ohist": "008"}
TERM_MONTHS = 12
OPENED_AT, DECIDED_AT = (
    "T11:00:00Z",
    "T15:00:00Z",
)  # times of day of a renewal's opening and outcome


class Ids:
    """The contract layer's own ID ranges (`SC` where new business has `SY`), keyed by customer,
    term and slot, so a record's ID never depends on what was drawn for anyone or anything else."""

    def __init__(self, customer: int = 0):
        self.customer = customer

    def key(self, kind: str, k: int, slot: int) -> str:
        if not (0 <= k < 100 and 0 <= slot < 100):
            raise ValueError(f"id slot out of range: term {k}, slot {slot}")
        return f"{PREFIX[kind]}SC{self.customer * 10_000 + k * 100 + slot:010d}"


# Slots within a term: the contract and new business 0, the upsell 1, the renewal opportunity 2
# (lines and subscriptions of a renewal: retained 2, added 3, in the term they start). History
# images of an opportunity in slot s are s * 10 + their index.
NEW, UPSELL, RENEWAL, ADDED = 0, 1, 2, 3


@dataclass(frozen=True)
class Win:
    """A won new-business deal as the contract layer reads it: when it was signed (its effective
    close date when the win was first recorded), when that was recorded, and every amount it has
    carried since, as (recorded at, cents); later amounts are corrections."""

    account_id: str
    opp_id: str
    segment: str
    signed: date
    recorded: str
    amounts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Upsell:
    close: date  # the seats are in force from here to the boundary
    seats: int
    created: date  # the expansion opportunity opens
    entered: str  # the win is entered in the CRM


@dataclass(frozen=True)
class Renewal:
    opened: date  # the renewal opportunity opens
    outcome: str  # lost, flat, more or fewer
    seats: int  # seats added (more) or removed (fewer)
    signed: date  # signature (or the decision to leave): the effective close date
    entered: str  # when the outcome is entered in the CRM


@dataclass(frozen=True)
class TermFate:
    """What happens in one term: an upsell or none, and the renewal at its boundary (None: the
    renewal is beyond the simulated history and was never opened)."""

    upsell: Upsell | None
    renewal: Renewal | None


OUTCOMES = ("lost", "flat", "more", "fewer")


def resolve_renewal(
    boundary: date, outcome: str, signed: date, grace: int
) -> tuple[str, date]:
    """A renewal not signed within `grace` days of the boundary is lost on the day after the grace."""
    if outcome not in OUTCOMES:
        raise ValueError(f"renewal outcome {outcome!r}")
    deadline = boundary + timedelta(days=grace)
    if signed > deadline:
        return "lost", deadline + timedelta(days=1)
    return outcome, signed


@dataclass
class BookOpp:
    id: str
    account_id: str
    owner: str
    type: str
    created: str
    renews: str | None = (
        None  # a renewal's predecessor contract (generator knowledge, not a field)
    )
    key: tuple = ()  # (term, slot) of its ids
    images: list = field(
        default_factory=list
    )  # (history id, recorded, stage, cents, close date)


@dataclass
class Book:
    contracts: list[dict] = field(default_factory=list)
    subscriptions: list[dict] = field(default_factory=list)  # every version
    lines: list[list[dict]] = field(default_factory=list)  # each line's versions
    opps: list[BookOpp] = field(default_factory=list)
    segments: dict[str, str] = field(
        default_factory=dict
    )  # account -> segment, frozen at inception

    def extend(self, other: "Book") -> None:
        self.segments.update(other.segments)
        self.contracts += other.contracts
        self.subscriptions += other.subscriptions
        self.lines += other.lines
        self.opps += other.opps


def _at(day: date, time: str) -> str:
    return f"{day.isoformat()}{time}"


class _Customer:
    """Builds one customer's chain; `components` are the subscriptions in force this term as
    (subscription id, seats, [(recorded at, annual cents)])."""

    def __init__(
        self, win: Win, quantity: int, owner, ids: Ids, grace: int, upsell_after: int
    ):
        self.win, self.quantity, self.owner, self.ids = win, quantity, owner, ids
        self.grace, self.upsell_after = grace, upsell_after
        self.book = Book(segments={win.account_id: win.segment})

    def annual_at(self, when: str) -> int:
        """The first contract's annual value as known at `when` (its price is that / quantity)."""
        known = [cents for at, cents in self.win.amounts if at <= when]
        return known[-1] if known else self.win.amounts[0][1]

    def line(
        self, key, opp_id, movement, seats, versions, booking, start, boundary
    ) -> str:
        """`versions`: [(recorded at, annual cents)]; a new-business line restates with its amount."""
        line_id, created = self.ids.key("line", *key), versions[0][0]
        self.book.lines.append([
            {"Id": line_id, "OpportunityId": opp_id, "Movement": movement, "Quantity": seats,
             "Annual_Value": annual, "Booking_Amount": annual if booking is None else booking,
             "Start": start.isoformat(), "Boundary": boundary.isoformat(),
             "CreatedDate": created, "SystemModstamp": when}
            for when, annual in versions
        ])  # fmt: skip
        return line_id

    def subscription(self, key, contract_id, seats, versions, start, boundary, line_id):
        sub_id = self.ids.key("sub", *key)
        self.book.subscriptions += [
            {"Id": sub_id, "Version": v, "ContractId": contract_id, "AccountId": self.win.account_id,
             "Quantity": seats, "Annual_Value": annual, "Start": start.isoformat(),
             "Boundary": boundary.isoformat(), "Opportunity_Line": line_id, "RecordedDate": when}
            for v, (when, annual) in enumerate(versions, start=1)
        ]  # fmt: skip
        return (sub_id, seats, versions)

    def contract(self, k, start, boundary, prior, origin, recorded) -> str:
        contract_id = self.ids.key("contract", k, NEW)
        self.book.contracts.append(
            {"Id": contract_id, "AccountId": self.win.account_id, "Start": start.isoformat(),
             "Boundary": boundary.isoformat(), "Term_Months": TERM_MONTHS, "Prior_Contract": prior,
             "Originating_Opportunity": origin, "CreatedDate": recorded}
        )  # fmt: skip
        return contract_id

    def opp(
        self, key, kind: str, created: str, day: date, renews: str | None = None
    ) -> BookOpp:
        o = BookOpp(self.ids.key("opp", *key), self.win.account_id, self.owner(day), kind,
                    created, renews)  # fmt: skip
        o.key = key
        self.book.opps.append(o)
        return o

    def image(
        self, opp: BookOpp, when: str, stage: str, cents: int, close: date
    ) -> None:
        k, slot = opp.key
        index = len(opp.images)
        if index >= 10:
            raise ValueError("more than ten images on one opportunity")
        opp.images.append(
            (self.ids.key("ohist", k, slot * 10 + index), when, stage, cents, close)
        )

    def build(self, fates: list[TermFate]) -> Book:
        w = self.win
        start, boundary = term(w.signed, 0)
        contract_id = self.contract(0, start, boundary, None, w.opp_id, w.recorded)
        versions = list(w.amounts)
        line_id = self.line(
            (0, NEW), w.opp_id, "new", self.quantity, versions, None, start, boundary
        )
        components = [
            self.subscription(
                (0, NEW), contract_id, self.quantity, versions, start, boundary, line_id
            )
        ]
        for k, fate in enumerate(fates):
            start, boundary = term(w.signed, k)
            if fate.upsell:
                if fate.renewal and fate.upsell.entered >= fate.renewal.entered:
                    raise ValueError("upsell entered after its renewal was entered")
                components.append(
                    self.upsell(fate.upsell, contract_id, k, start, boundary)
                )
            if fate.renewal is None:
                break
            renewed = self.renew(fate.renewal, components, contract_id, k)
            if renewed is None:
                break
            contract_id, components = renewed
        return self.book

    def upsell(self, u: Upsell, contract_id: str, k: int, start: date, boundary: date):
        if not (start + timedelta(days=self.upsell_after) <= u.close < boundary):
            raise ValueError(f"upsell on {u.close} outside its term's upsell window")
        if u.entered <= self.win.amounts[-1][0]:
            raise ValueError(
                "upsell entered before the new-business amount was settled"
            )
        days, term_length = (boundary - u.close).days, (boundary - start).days

        def priced(when: str) -> tuple[int, int]:
            added = seat_value(u.seats, self.annual_at(when), self.quantity)
            return added, round_half_up(added * days, term_length)

        opp = self.opp((k, UPSELL), "Expansion", _at(u.created, OPENED_AT), u.created)
        self.image(opp, opp.created, "Discovery", priced(opp.created)[1], u.close)
        for when, _ in self.win.amounts:
            if opp.created < when < u.entered and priced(when)[1] != opp.images[-1][3]:
                self.image(opp, when, "Discovery", priced(when)[1], u.close)
        added, booking = priced(u.entered)
        self.image(opp, u.entered, "Closed Won", booking, u.close)
        versions = [(u.entered, added)]
        line_id = self.line(
            (k, UPSELL),
            opp.id,
            "expansion",
            u.seats,
            versions,
            booking,
            u.close,
            boundary,
        )
        return self.subscription(
            (k, UPSELL), contract_id, u.seats, versions, u.close, boundary, line_id
        )

    def renew(self, r: Renewal, components, contract_id: str, k: int):
        _, boundary = term(self.win.signed, k)
        outcome, signed = resolve_renewal(boundary, r.outcome, r.signed, self.grace)
        entered = max(r.entered, _at(signed, DECIDED_AT))
        if any(versions[0][0] >= entered for _, _, versions in components):
            raise ValueError("a component recorded after its renewal was entered")
        changes = sorted(
            (when, annual - (versions[i - 1][1] if i else 0))
            for _, _, versions in components
            for i, (when, annual) in enumerate(versions)
        )

        def due(at: str) -> int:
            return sum(delta for when, delta in changes if when <= at)

        opp = self.opp(
            (k, RENEWAL), "Renewal", _at(r.opened, OPENED_AT), r.opened, contract_id
        )
        self.image(opp, opp.created, "Discovery", due(opp.created), boundary)
        for when, _ in changes:
            if opp.created < when < entered and due(when) != opp.images[-1][3]:
                self.image(opp, when, "Discovery", due(when), boundary)
        if outcome == "lost":
            self.image(opp, entered, "Closed Lost", due(entered), signed)
            return None
        seats = sum(n for _, n, _ in components)
        annual = self.annual_at(entered)
        start, end = term(self.win.signed, k + 1)
        if outcome == "fewer":
            kept = seats - r.seats
            if kept < 1:
                raise ValueError("a renewal for fewer seats keeps at least one")
            retained = (kept, seat_value(kept, annual, self.quantity))
        else:
            retained = (seats, due(entered))
        added = (
            (r.seats, seat_value(r.seats, annual, self.quantity))
            if outcome == "more"
            else None
        )
        total = retained[1] + (added[1] if added else 0)
        self.image(opp, entered, "Closed Won", total, signed)
        new_contract = self.contract(k + 1, start, end, contract_id, opp.id, entered)
        new_components = []
        for slot, movement, part in (
            (RENEWAL, "renewal", retained),
            (ADDED, "expansion", added),
        ):
            if part is None:
                continue
            n, value = part
            versions = [(entered, value)]
            line_id = self.line(
                (k + 1, slot), opp.id, movement, n, versions, None, start, end
            )
            new_components.append(
                self.subscription(
                    (k + 1, slot), new_contract, n, versions, start, end, line_id
                )
            )
        return new_contract, new_components


def build_customer(
    win: Win, quantity: int, fates: list[TermFate], owner, ids: Ids,
    grace: int = 30, upsell_after: int = 120,
) -> Book:  # fmt: skip
    """One customer's contracts, subscriptions, lines and opportunities from its scripted fates.
    `owner(day)` names the customer-success user who owns an opportunity opened that day."""
    return _Customer(win, quantity, owner, ids, grace, upsell_after).build(fates)


# ---- what an extract shows ----------------------------------------------------------------


def book_rows(book: Book, at: str) -> dict[str, list[dict]]:
    """The book as a Salesforce extract taken at `at` shows it: only what was recorded by then."""
    lines = []
    for versions in book.lines:
        shown = [
            v for v in versions if v["CreatedDate"] <= at and v["SystemModstamp"] <= at
        ]
        if shown:
            lines.append(shown[-1])
    opps, history = [], []
    for o in book.opps:
        shown = [i for i in o.images if i[1] <= at]
        if o.created > at or not shown:
            continue
        _, last, stage, cents, close = shown[-1]
        opps.append(
            {"Id": o.id, "AccountId": o.account_id, "OwnerId": o.owner, "CreatedById": o.owner,
             "Sourcing_User__c": None, "CampaignId": None, "LeadSource": None, "Type": o.type,
             "StageName": stage, "Amount": cents / 100, "CloseDate": close.isoformat(),
             "IsClosed": stage.startswith("Closed"), "IsWon": stage == "Closed Won",
             "CreatedDate": o.created, "SystemModstamp": last}
        )  # fmt: skip
        history += [
            {"Id": n, "OpportunityId": o.id, "StageName": st, "Amount": c / 100,
             "CloseDate": cl.isoformat(), "CreatedDate": when}
            for n, when, st, c, cl in shown
        ]  # fmt: skip
    return {
        "Contract": [c for c in book.contracts if c["CreatedDate"] <= at],
        "Subscription": [s for s in book.subscriptions if s["RecordedDate"] <= at],
        "OpportunityLineItem": lines,
        "Opportunity": opps,
        "OpportunityHistory": history,
    }


# ---- the generator ------------------------------------------------------------------------


def _between(lo_hi: tuple[int, int], u: float) -> int:
    lo, hi = lo_hi
    return lo + int(u * (hi - lo + 1)) if hi > lo else lo


def _entered(day: date, p: ContractParams, u_lag: float, u_days: float) -> str:
    lag = _between(p.entry_lag_days, u_days) if u_lag < p.p_entry_lag else 0
    return _at(day + timedelta(days=lag), DECIDED_AT)


def win_of(opp, account_id: str, opp_id: str) -> Win:
    """A won new-business opportunity's first Closed Won image and every amount it carried since."""
    images = opp.images
    first = next(i for i, im in enumerate(images) if im[2] == "Closed Won")
    _, recorded, _, cents, close_day = images[first]
    amounts = [(recorded, cents)]
    for _, when, _, c, _ in images[first + 1 :]:
        if c != amounts[-1][1]:
            amounts.append((when, c))
    return Win(
        account_id,
        opp_id,
        opp.seg,
        date.fromordinal(close_day),
        recorded,
        tuple(amounts),
    )


def _share(lo_hi: tuple[float, float], u: float) -> float:
    return lo_hi[0] + u * (lo_hi[1] - lo_hi[0])


def draw_fates(win: Win, seats: int, spec: ContractSegmentSpec, p: ContractParams,
               rng_for, horizon: date) -> list[TermFate]:  # fmt: skip
    """Each term's upsell and renewal, until a renewal is lost or the next renewal would open after
    `horizon` (nothing later can be recorded by then).

    `rng_for(k, event, day)` is the stream of one event of term k, keyed at a day no later than
    anything the event creates, so a fork re-draws only what happens after it. An earlier event
    never depends on a later one: a renewal that would be signed or entered before the term's
    upsell is entered waits for it (and is lost if that takes it past the grace)."""
    fates, k = [], 0
    lead = p.expansion_lead_days[1]
    while True:
        start, boundary = term(win.signed, k)
        upsell = None
        ru = rng_for(
            k, "upsell", start + timedelta(days=p.upsell_after_days - lead)
        ).random(6)
        window = (boundary - start).days - p.upsell_after_days
        if ru[0] < spec.p_upsell and window > 0:
            close = start + timedelta(days=p.upsell_after_days + int(ru[1] * window))
            created = close - timedelta(days=_between(p.expansion_lead_days, ru[2]))
            if created <= horizon:
                added = max(1, round(seats * _share(spec.upsell_share, ru[3])))
                upsell = Upsell(close, added, created, _entered(close, p, ru[4], ru[5]))
                seats += added
        rr = rng_for(
            k, "renewal", boundary - timedelta(days=p.renewal_open_days[1])
        ).random(8)
        opened = boundary - timedelta(days=_between(p.renewal_open_days, rr[0]))
        if opened > horizon:
            fates.append(TermFate(upsell, None))
            return fates
        u = rr[1]
        outcome = ("lost" if u < spec.p_churn else "fewer" if u < spec.p_churn + spec.p_fewer
                   else "more" if u < spec.p_churn + spec.p_fewer + spec.p_more else "flat")  # fmt: skip
        if rr[2] < p.p_late:
            signed = boundary + timedelta(days=_between(p.late_days, rr[3]))
        else:
            signed = boundary - timedelta(days=_between(p.signed_early_days, rr[3]))
        signed = max(signed, opened + timedelta(days=1))
        if upsell:
            signed = max(signed, upsell.close + timedelta(days=1))
        outcome, signed = resolve_renewal(boundary, outcome, signed, p.late_grace_days)
        entered = _entered(signed, p, rr[5], rr[6])
        if upsell and entered <= upsell.entered:
            entered = _at(
                date.fromisoformat(upsell.entered[:10]) + timedelta(days=1), DECIDED_AT
            )
        change = 0
        if outcome == "more":
            change = max(1, round(seats * _share(spec.more_share, rr[4])))
        elif outcome == "fewer":
            change = min(
                seats - 1, max(1, round(seats * _share(spec.fewer_share, rr[4])))
            )
            outcome = "fewer" if change >= 1 else "flat"
        fates.append(
            TermFate(upsell, Renewal(opened, outcome, change, signed, entered))
        )
        if outcome == "lost":
            return fates
        seats += change if outcome == "more" else -change if outcome == "fewer" else 0
        k += 1


def build_book(sim) -> Book:
    """The contract layer of a finished simulation: one chain per won new-business deal, from the
    contract streams of the simulation's seed. Reads `sim`; changes nothing in it."""
    from .sim import sfid  # the new-business ids the book refers to

    p, book = sim.p.contracts, Book()
    horizon = date.fromordinal(sim.d1)
    cs = sorted(sim.cs, key=lambda x: x.start)

    for o in sorted((o for o in sim.opps if o.status == "won"), key=lambda o: o.n):
        win = win_of(o, sfid("acct", o.account.n), sfid("opp", o.n))

        def owner(day: date, n=o.account.n) -> str:
            active = [x for x in cs if x.start <= day.toordinal()] or cs[:1]
            return active[n % len(active)].uid

        def rng_for(k: int, event: str, day: date, n=o.account.n):
            return sim.streams.rng("contract", n, k, event, day=day.toordinal())

        spec = p.segments[o.seg]
        seats = seats_for(
            win.amounts[0][1],
            spec,
            sim.streams.uniform(
                "contract", o.account.n, "seats", day=win.signed.toordinal()
            ),
        )
        fates = draw_fates(win, seats, spec, p, rng_for, horizon)
        book.extend(
            build_customer(
                win,
                seats,
                fates,
                owner,
                Ids(o.account.n),
                p.late_grace_days,
                p.upsell_after_days,
            )
        )
    return book

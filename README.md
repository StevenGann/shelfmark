<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/shelfmark-lockup-dark.svg">
    <img src="docs/brand/shelfmark-lockup.svg" width="380" alt="Shelfmark">
  </picture>
</p>

<p align="center">
  <strong>Parts inventory, BOMs and build tracking for people who assemble boards from KiCad.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="MIT licensed"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12-3776ab" alt="Python 3.11 and 3.12">
  <img src="https://img.shields.io/badge/docker-amd64%20%7C%20arm64-2496ed" alt="Docker amd64 and arm64">
  <img src="https://img.shields.io/badge/self--hosted-one%20container-2ea44f" alt="Self-hosted, one container">
</p>

<p align="center">
  <a href="#private-by-default">Private by default</a> ·
  <a href="#how-a-board-gets-built">How it works</a> ·
  <a href="#running-it">Run it</a> ·
  <a href="docs/USER-GUIDE.md">User guide</a> ·
  <a href="docs/API.md">API</a>
</p>

---

Shelfmark answers four questions in one place: **what parts do we have, where are they, do we
have enough for this board, and what goes in the machine.**

It runs on your own hardware, from one container, with your data in one file. No account, no
subscription, no telemetry, and nothing about your designs leaving the building.

![The parts list: search, filters, and on-hand counts in one table](docs/screenshots/parts.png)

## The problem

Small-batch electronics has four tools that do not talk to each other.

| Where it lives | What it knows | What it cannot tell you |
| --- | --- | --- |
| KiCad | What the board needs | Whether any of it is in the drawer |
| The drawers | What you own, roughly | Which MPN, which value, how many |
| The distributor's site | Price and stock, for them | What you already paid, or own |
| The pick-and-place | Where the parts go | Which parts you actually have |

The join between them is a spreadsheet that somebody updates after a build, if they remember.
Then a BOM revision lands, and nobody can say whether the last three boards consumed enough
resistors to matter.

**What that costs you is time, and it is paid every time.** Every build starts with the same
hunt: a part you half-remember, a bag you cannot place, a quantity you guess at, a datasheet
you search for twice because nobody wrote down the link. Then the build is short two lines, and
the order that would have fixed it went out yesterday.

Shelfmark is that spreadsheet, with a ledger underneath it.

## What you get

| The old way | With Shelfmark |
| --- | --- |
| Search the drawers for a part you know you own | Search once by MPN, internal part number, description or package; the row already shows the bin and the count |
| Read a bag, then type six fields into a spreadsheet | Photograph the bag on your phone; the MPN, quantity, lot, date code and PO arrive filled in |
| Diff two BOM exports by eye | Import the new CSV and read the added, removed, changed and unchanged lines |
| Discover the shortfall halfway through a build | The plan names the line, the quantity needed, what is on hand and the shortfall, before anything moves |
| Guess which reel is cheapest | Price ladders per packaging, totalled at the quantity you are actually buying |
| Copy coordinates into the pick-and-place by hand | Download a pick list and an OpenPnP board and job file generated from the committed build |

None of that requires a second tool, a browser tab per distributor, or anyone remembering to
update a sheet afterwards.

## What it does

### One identity per part

Every part gets an internal part number (`SK-00042` by default). The MPN, manufacturer, package,
datasheet and images hang off it, and any number of supplier part numbers point at it.
Manufacturer part numbers are normalised, so `RC0402FR-0710KL` and `rc0402fr-0710kl ` are the
same part.

### Scan the bag, not the keyboard

The stock page carries a **Scan a supplier label** control, and it is a web page — open it on the
phone already in your pocket. Photograph the DigiKey or Mouser bag and Shelfmark reads the Data
Matrix and the linear codes: it finds or creates the part, pulls the MPN, quantity, lot, date
code, country and purchase order off the label, and records the receipt. Mouser labels that carry
no manufacturer part number in the 2D symbol are recovered from the linear code. A label whose 2D
code will not read at all is still prefilled from the bars. Nothing is written until you confirm.

<img src="docs/screenshots/stock-mobile.png" width="360" align="right" alt="The stock page on a phone, with the scan control above the bins">

Scanning on a phone is the difference between a system that gets updated and a system that gets
abandoned. Reception takes two minutes at the bench, with the bag in one hand, instead of a
session at the desk that nobody starts.

<br clear="right">

### Prices that include the break you can buy

Record what a distributor charges at each quantity, or refresh it from DigiKey's Product
Information API when credentials are configured, against a daily call budget so a refresh loop
cannot burn the quota. The total column is calculated at the quantity you asked for, so a reel
with a lower unit price and an MOQ of 3000 does not win the comparison by accident. Money is
stored as integer micro-dollars; no floating-point pennies.

### BOMs that survive revisions

Drop in the KiCad CSV export. Headers are matched by alias (`Ref` / `Reference` / `Designator`,
and so on), DNP lines are respected, references are expanded, and every line is matched to a part
by manufacturer part number. A new revision produces a **diff** against the previous one: added,
removed, changed quantity, changed part. Unmatched and ambiguous lines are shown as such, with a
resolve action, rather than being quietly dropped.

That diff is the whole optimisation loop. It tells you what a design change actually costs in
stock you have already bought.

### A stock ledger, not a number

Every quantity change is a recorded move — receive, consume, scrap, adjust, move, build — with an
actor, a note and a resulting balance. Quantity is derived from the moves and can never go
negative. Correcting a mistake means recording a correction, which is what you want six months
later.

### Substitutes and shortages

Link a part to an equivalent, a form-fit alternative, or a different part entirely, with a note
that says why. Form-fit links require a note. Suggestions are drawn from the same package and
value, so a reel of 10 k 0402 can stand in for another, and the revision page shows which
substitutes would cover a shortage and which would not.

### Builds that cannot half-commit

Plan N boards against a revision and see, line by line, what is short and what could cover it.
Commit the build and stock is consumed atomically: if any line is short, nothing is written and
the message names the line, the required quantity and the shortfall. A committed build is
immutable.

### The OpenPnP handoff

Download a pick list (part, MPN, package, quantity, bin, substitutes) and an OpenPnP board file
built from a KiCad position export: one placement per reference, with real coordinates, part IDs
and rotation, plus a job file that names the board once. It removes the copying of coordinates by
hand.

### Access that suits a bench

Three roles — viewer, engineer, admin. Humans log in with a password and a session; machines use
API keys. On first run, if no account exists, the app sends you to a setup page to create the
first admin.

---

<img src="docs/screenshots/part-detail.png" width="620" align="right" alt="A part page showing supplier price ladders, stock by bin, substitutes and assets">

Every part page is the same story in one screen: the identity, the datasheet, the price ladder
at each packaging, the bins it is sitting in, what it can stand in for, and what can stand in for
it.

<br clear="right">

---

## Private by default

A BOM is a commercial document. It says what you are building, when, in what quantity, and what
you paid. For a small company it is closer to a business plan than to a shopping list.

Shelfmark is built on the assumption that it stays on your network.

- **No cloud account and no vendor.** One container and one SQLite file. There is no sign-up, no
  licence server, no subscription and no seat count.
- **No telemetry and no analytics.** The page loads nothing from a CDN: no webfonts, no scripts,
  no tracking pixel. Styling is a local stylesheet, fonts are the system's.
- **No outbound calls unless you ask for them.** The only network destination in the code is
  DigiKey's product API, for the optional price refresh, and it stays silent until you configure
  credentials. Everything else — parts, BOMs, stock, builds, exports — works with the internet
  unplugged.
- **Your backups are yours.** `shelfmark export` writes a zip with a manifest and a SHA-256 of the
  data; `shelfmark restore` verifies before it commits anything. There is no hosted copy to
  request, and nothing to delete from somebody's bucket.
- **Hardened by default.** The container runs as a non-root user (uid 10001) with a read-only root
  filesystem and one writable volume, `/data`.
- **Auth on, off by accident never.** Sessions are server-side tokens, stored only as SHA-256
  hashes; logging out deletes the row, so the cookie is worthless afterwards. API keys are stored
  the same way — the plaintext exists once, when it is issued. `SHELFMARK_AUTH=none` is refused
  outright when `SHELFMARK_ENV=production`.
- **Rate limited.** 600 requests per minute per API key by default, configurable, with a limiter
  that returns `429` rather than falling over.

That is the whole threat model: a single trusted network, one administrator who owns the box, and
no third party in the loop. If you need multi-tenant or internet-facing, put it behind your own
reverse proxy and an identity provider — it is a normal FastAPI app and it behaves like one.

## How a board gets built

The loop the whole tool is built around. Everything after the BOM is derived from stock that is
already on the shelf.

```mermaid
flowchart TD
  bom["KiCad BOM<br/>CSV export"] --> match["Import and match"]
  match --> q1{"Any line<br/>unmatched?"}
  q1 -->|yes| fix["Resolve the line,<br/>or create the part"]
  fix -->|re-import| match
  q1 -->|no| rev["Revision, with a diff"]
  rev --> plan["Plan N boards"]
  plan --> q2{"Stock covers<br/>every line?"}
  q2 -->|no| short["409 naming the line,<br/>need, have and shortfall"]
  short -->|receive, or link a substitute| plan
  q2 -->|yes| commit["Commit: draws stock<br/>in one transaction"]
  commit --> ledger["A ledger row<br/>for every draw"]
  commit --> pnp["Pick list, board.xml,<br/>job.xml"]
```

Nothing in the middle of that picture is a guess. An unmatched line stops the import until someone
resolves it. A short line stops the commit and names the numbers. The draws are written in one
transaction, and the OpenPnP files are generated from the committed build, so they describe the
stock that was actually taken.

## The shape of the data

The schema is small enough to hold in your head. The one relationship that matters is the ledger: a
stock item's quantity is the sum of its moves, and nothing else writes it.

```mermaid
erDiagram
  manufacturer ||--o{ part : makes
  distributor ||--o{ offer : quotes
  part ||--o{ offer : "priced by"
  offer ||--|{ price_break : "breaks into"
  part ||--o{ part_link : "supplier SKUs"
  part ||--o{ stock_item : "stored as"
  stock_item ||--o{ stock_move : "sums to quantity"
  part ||--o{ part_substitute : "may be replaced by"
  project ||--o{ bom_revision : has
  bom_revision ||--o{ bom_line : contains
  bom_line }o--o| part : "matched to"
  bom_revision ||--o{ build : "planned as"
  build ||--o{ build_line : draws
```

That shape is why a mistake is correctable six months later: the moves are still there, in order,
with the actor and the note.

## Why this rather than something else

**A spreadsheet** is free and infinitely flexible, and for fifty parts in a drawer it may be
enough. It cannot enforce a ledger, cannot match a BOM to stock, and breaks the moment two people
edit it. Shelfmark is the same idea with the arithmetic done for you.

**InvenTree or PartKeepr** are general parts databases with purchase orders, multi-warehouse
support and a wider inventory model. If you need those things, use them. Shelfmark is deliberately
narrower: it assumes one bench, one person or a small team, parts arriving in bags from two
distributors, and boards coming out of KiCad. That narrowness is why a BOM revision, a scanned bag
and a pick-and-place job are three clicks apart instead of three integrations.

**Distributor BOM tools** price a design. They do not know what is already in your drawers, what
you paid last time, or that a substitute arrived in a different package. They also want your
design on their servers.

**Hosted inventory SaaS** will do some of this for a monthly fee, and in exchange your BOM, your
costs and your supplier list live in somebody else's database under somebody else's terms.
Shelfmark is one container you can run on a NAS you already own, and back up to a disk you can
hold.

**One container, one file.** SQLite, no external services, no queue, no Redis, no Postgres. A backup
is one zip: `shelfmark export --out parts.zip`, and `shelfmark restore parts.zip` on an empty
instance brings it all back.

## Status

Working and in daily use on a real project. 252 tests at 84% coverage, ruff, ruff-format, mypy,
bandit and pip-audit clean on Python 3.11 and 3.12. CI gates all of it, builds and publishes the
image.

| Area | State |
| --- | --- |
| Parts, IPNs, MPN normalisation, datasheets, images | done |
| Users, sessions, API keys, roles, rate limiting | done |
| Supplier offers, price breaks, DigiKey refresh | done |
| BOM import, matching, revisions, diff | done |
| Stock ledger, locations, moves | done |
| Label scanning (DigiKey, Mouser) and receipt | done |
| Substitutions and shortfall coverage | done |
| Builds, atomic commit, OpenPnP export | done |
| Multi-arch image (amd64, arm64), push to GHCR | done |
| Export, restore, nightly backup with retention | done |

### What it does not do yet

No serial-number or lot traceability beyond the lot text on a scanned bag. No purchase orders
beyond storing the PO number from a label. No multi-tenant or multi-warehouse model. The OpenPnP
board file references parts by internal part number; OpenPnP still needs its own part definitions
for nozzle and feeder setup, which the pick list is there to help you create.

Ordering — turning a build's shortfall into a supplier cart — is the next milestone.

## Running it

### Container

```bash
docker compose up --build
```

Then open <http://localhost:8080>. With no accounts yet, you are sent to `/setup` to create the
first administrator.

Data lives in the `shelfmark-data` volume (`/data` inside the container): the SQLite database and
the asset directory. The compose file already runs the container read-only with a single writable
volume.

### Backup and restore

```bash
shelfmark export  --out parts.zip        # database as JSON rows plus every asset
shelfmark restore parts.zip              # into an empty instance; --force to overwrite
shelfmark backup  --dir /backups --keep 14
```

The bundle is a zip: `manifest.json` with row counts and a SHA-256 of the data, `data.json` with
every table, and `assets/` with the files. A restore checks the checksum first, loads everything in
one transaction, verifies foreign keys and row counts, and only then commits — a bundle that fails
any check leaves the previous data untouched. Admin accounts and API keys are inside the bundle
(they have to be, or the restored instance would have no way in), so treat the zip as a credential.

`GET /api/export` streams the same bundle to an admin.

### Development

```bash
uv venv
uv pip install -e ".[dev]"
uvicorn app.main:app --port 8080
```

### Checks

```bash
ruff check app tests
ruff format --check app tests
mypy app
pytest -q --cov=app --cov-report=term-missing --cov-fail-under=83
bandit -q -c pyproject.toml -r app -ll
pip-audit
```

The coverage gate fails the build below 83%; the suite sits at 84%, and the number ratchets up
rather than down. `bandit`'s three skips are documented in `pyproject.toml`.

### Break-glass CLI

The container ships a CLI for the cases the web UI cannot reach — creating an admin when nobody
can log in, revoking a key, importing a BOM in a script:

```bash
shelfmark key create --name ci --role engineer
shelfmark user create sydney --role admin
shelfmark build plan 2 --boards 10
```

## Configuration

Everything comes from the environment, prefixed `SHELFMARK_`. The defaults are sensible for a
single-user install.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SHELFMARK_DATA_DIR` | `./data` | SQLite database and job packages |
| `SHELFMARK_ASSET_DIR` | `/data/assets` | Hosted datasheets and images |
| `SHELFMARK_LISTEN_PORT` | `8080` | Listen port |
| `SHELFMARK_HOST` | `0.0.0.0` | Listen address |
| `SHELFMARK_LOG_LEVEL` | `info` | Log verbosity |
| `SHELFMARK_IPN_PREFIX` | `SK` | Prefix for generated internal part numbers |
| `SHELFMARK_AUTH` | `on` | `none` disables auth; refused when `SHELFMARK_ENV=production` |
| `SHELFMARK_ENV` | `development` | Environment name |
| `SHELFMARK_RATE_LIMIT` | `600` | Requests per minute per API key, `0` disables |
| `SHELFMARK_BOOTSTRAP_KEY` | *(generated)* | First admin key on an empty key table |
| `SHELFMARK_DIGIKEY_CLIENT_ID` | *(unset)* | DigiKey API v4 client id; enrichment stays queued without it |
| `SHELFMARK_DIGIKEY_CLIENT_SECRET` | *(unset)* | DigiKey API v4 client secret |
| `SHELFMARK_DIGIKEY_DAILY_BUDGET` | `1000` | Daily DigiKey product lookups |
| `SHELFMARK_QUEUE_TICK_SECONDS` | `900` | How often the app drains the enrichment queue; `0` disables |

## Documentation

- [User guide](docs/USER-GUIDE.md) — deploying, the first hour, and every screen explained
- [API reference](docs/API.md) — every route, its role and its response
- [CLI reference](docs/CLI.md) — every command the container ships
- [Design notes](docs/) — the milestone documents, including the decisions and the things that
  went wrong on the way

## Licence

MIT. See [LICENSE](LICENSE).

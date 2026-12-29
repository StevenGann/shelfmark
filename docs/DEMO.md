# Demo runbook

A ten-minute walkthrough that runs entirely on the demo laptop. No network calls, no home
connection, nothing to log into. Everything below uses the Windows package and the demo bundle
inside it.

## What to carry

`shelfmark-windows-demo-2026-12-29b.zip` (4.4 MB, also copied to `shelfmark-windows-demo.zip`) — the
app, the database and the parts photos. Unzip it anywhere; it contains:

- `start-shelfmark.bat` — one double-click, no install, no admin
- `demo-2026-12-29b.zip` — the database and assets of the sk-sensor project, plus the supply
  inventory
- `shelfmark-0.1.0-py3-none-any.whl` — the application itself
- `README.txt` — the same instructions, in the folder

It lives on Akasha at `/mnt/Media-Storage/Application-Storage/shelfmark-demo/`, reachable from the
workstation over SMB, or copy it with `scp`.

Built 2026-12-29 from shelfmark `32a87d2` (M9, the build-page package fix, merchant links), which is why part
numbers read `ELEC-PRT-000001` rather than the old `SK-00001`. Datasheets are most of a full
export's size, so this bundle keeps the parts photos and the one datasheet the walkthrough opens
(the ADS127L14IRSHT on `ELEC-PRT-000025`).

Two worlds live in one catalogue: the 87 parts of the sk-sensor project (`ELEC-PRT-…`) and 114
supply items (`SUPP-PAPR-…`, `SUPP-OFFC-…` and five more sequences), the second added from the
paper re-order checklist. 201 parts altogether.

Every supply line now carries a shopping link: 169 URLs over the 114 items, from Amazon,
Walmart, Vitacost, Meijer, Staples, Menards, Costco, Brother and a few grocers; 55 lines have two.
They sit under the part picture. The electronics parts have none yet.

## First run, at home, with the internet

1. Unzip anywhere — Desktop is fine.
2. Double-click `start-shelfmark.bat`. If Windows has marked it blocked, right-click it, Properties,
   tick "Unblock", OK — a .bat that arrived from another machine carries that flag.
3. If Windows says Python is missing, run this once and double-click again:
   `winget install -e --id Python.Python.3.12`
   A `python` that opens the Microsoft Store is a stub, not an interpreter; the script checks for
   that and says so.
4. The first start builds a private environment and loads the demo data. About a minute.
5. The browser opens at <http://127.0.0.1:8080> and asks you to create the first admin. Do it — this
   is the demo's first beat, not a setup problem.

On Monday, the same double-click starts in a few seconds. Keep the console window open; closing it
stops the app. No network is used or needed while demoing.

## If something goes wrong on the day

- **Browser did not open** — go to <http://127.0.0.1:8080> yourself. Use the numeric address, not
  `localhost`: the server binds IPv4, and a name that resolves to `::1` first gets refused.
- **Port 8080 already in use** — close whatever holds it, or change `--port 8080` to `--port 8081` on
  the last line of the `.bat` and open <http://127.0.0.1:8081>.
- **Setup failed halfway** — delete the `.venv` folder and double-click again; the demo data is
  untouched.
- **Start over from clean data** — close the window and delete the `data` folder. The next start
  reloads `demo-2026-12-29b.zip`, which is never modified.

## Showing it to another device

The start script binds `0.0.0.0`, so the meeting room can open the laptop's LAN address — the
console window prints it under "Other devices". Allow Python through Windows Firewall for Private
networks when Windows asks, or the other device times out while this laptop works fine. Create the
administrator account **before** sharing the address: until the first account exists, `/setup` is
open to whoever reaches it.

## Other machines

The same bundle runs in a container if Docker is available:

```bash
docker run -d --name shelfmark-demo -p 8080:8080 -v shelfmark-demo:/data -v "$PWD":/bundle:ro \
  ghcr.io/stevengann/shelfmark:sha-2a87f266325a8d051f0f70fb75a00a43002cbe93
docker exec shelfmark-demo shelfmark restore /bundle/demo-2026-12-29b.zip
```

Or from a plain Python install on Linux or macOS:

```bash
python3 -m venv .venv && .venv/bin/pip install shelfmark-0.1.0-py3-none-any.whl
SHELFMARK_DATA_DIR=./data SHELFMARK_ASSET_DIR=./data/assets .venv/bin/shelfmark restore demo-2026-12-29b.zip
SHELFMARK_DATA_DIR=./data SHELFMARK_ASSET_DIR=./data/assets .venv/bin/uvicorn app.main:app --port 8080
```

## The script

**1. Claim the instance** (30s). Create the admin account on the setup screen. One sentence: it is a
single container, one SQLite file, no cloud, nothing leaves the machine.

**2. The catalogue** (2 min). Parts. 201 parts — 87 electronics and 114 supplies — each with an
internal part number, an MPN, a package,
a photo and a datasheet where one exists. Filter by `0402`. Open ELEC-PRT-000001, show the prices
card, the stock card and the links. Mention the MPN normalisation: the same part entered four ways
is one part. The number is `DOMAIN-TYPE-NNNNNN` since M9 — `shelfmark ipn codes` (or
`GET /api/ipn/codes`) lists the pairs in use and the last sequence allocated for each.

**3. A real board** (3 min). Projects → `sk-sensor` → `rev B`. 54 lines, 325 placements, two
revisions, a diff between them. Point at the PACKAGE column and the match column: matched lines name
their internal part, unmatched lines are the ones the catalogue has never seen. 23 of those are
deliberate — the import does not invent parts.

**4. What do I need to build ten boards?** (2 min). Plan a build → 10 boards. Then read the shortfall:
every line that is short, with how many are missing. This is the slide: it is the answer to "can we
build this, and what do we buy". Commit draws the stock atomically with the ledger; planning reserves
nothing.

**5. Where the parts are** (1 min). Stock. Two bins, the ledger per part (received, consumed, counted,
moved), and a scanned label receipt if you have a photo. Show that consuming for a build is one
transaction: a shortage aborts the whole commit rather than half-drawing it.

Then close the loop: in Stock, receive 31 of ELEC-PRT-000001 into Bin 12, go back to `rev B`, and
watch that line's shortage disappear. Nothing about the demo data is staged — those are the two bins
that exist — so this is the honest version of "the shortfall is a to-do list, and it updates as
stock lands."


**6. The same app for office supplies** (3 min). Open a supply part first to show the shopping
links under its picture — the list is a re-order list, so the link is where the money goes. Then The second project, `Office Supply Inventory`, is a
re-order checklist: 114 lines, one per thing kept on site, each with a par quantity and a location
(bathroom, break room, fridge, cleaning closet, office cabinet). Open it and the categories do the
talking — paper, cleaning, drinks, snacks, office. Plan a build for it and the shortfall is the
shopping list: 64 lines below par, 574 units short, each one with the location to go and check.

Then show the loop closing: in Stock, receive a box of the item you just showed as short, and watch
its line leave the shortfall. The par levels and counts are illustrative — the checklist carries no
numbers — so this is the honest version of "the list is only as good as what you counted," and
stock lands exactly like it did for the boards.

**7. It is yours** (1 min). Account → the app is one container and one file. `shelfmark export`
produced the very zip the demo started from; `restore` on a new machine brings it back. There is an
admin-only HTTP equivalent, and a nightly job keeps a fortnight on the NAS.

## Scan a label (optional, 1 min)

Stock → **Scan a supplier label** → choose a photo of a DigiKey or Mouser bag → the label is decoded
into MPN, manufacturer, quantity and lot → receive into a bin. Print two labels beforehand if there is
no bag to hand; the decoder works on a clean photo of the label, not on the bag's shape.

## Reset between rehearsals

Close the console window and delete the `data` folder. The next start reloads
`demo-2026-12-29b.zip`, which is never modified.

## Do not show

The production instance, its address, the NAS layout, or the deployment pipeline. This demo is a local
copy on purpose: the laptop can be handed over, shut, and taken home with nothing exposed.

## Honest limits, if asked

No purchase orders beyond storing a PO number from a label. No serial or lot traceability past the lot
text on a bag. OpenPnP still needs its own feeder and nozzle definitions — the export gives it part
numbers and coordinates, not machine setup.

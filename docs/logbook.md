---
orphan: true
---

# Rewards suite logbook

Why the code in this repository is the way it is: the measurements, the
outages, the decisions taken and the ones reversed.

One section per module, under its path from the repository root. Inside it,
`## Module` holds notes about the file as a whole and a subsection per
function, method or constant carries the rest.

The code carries what a reader needs to *use* it correctly. This carries what
they would need to *change* it safely. Nothing here is required reading to work
in a module; it is here so that nobody has to reconstruct a decision from a
diff, and so that the decision survives the comment being edited away.

Entries are dated where the date is known, and append-only: a note that turned
out to be wrong gets a correction beneath it rather than an edit, because "we
believed X until 2026-09-19" is the useful part.

---

## deploy/roles/postgresql/templates/pg_backup_rotated.sh: weekly and monthly backups never ran (2026-11-09)

Same bug and same fix as frontend `b254a9c` (frontend `docs/logbook.md`, same
date), found by againer's restore drill. `HOUR_OF_DAY` comes from `date +%H`,
which is zero-padded ("04"), and the weekly and monthly checks compared it as a
string with `= 4` and `= 3`. Those never match, so those slots fell through to
an hourly dump; only the daily slot (19, two digits) worked. Retention was 24
hours of hourly dumps plus 8 daily ones, never the weekly (5 weeks) or monthly
copies. The comparisons are now `-eq`, and the file is identical to frontend's
fixed copy. Takes effect on the next provisioning run that copies the backup
files.

---

## rewardsweb/updaters/main.py: NullUpdater for platforms without an updater (2026-12-07)

Production 500 on `GET /contribution/1534/invalidate/wontfix`: the contribution
is on platform "GitHub", which has no entry in `UPDATER_PROVIDERS_REGISTRY`, so
`_get_updater_instance` called `None()` (`TypeError: 'NoneType' object is not
callable`). The same crash waited in every `UpdateProvider` caller for a GitHub
contribution: closing an issue (reactions loop in `core/views.py`), creating a
contribution (the "noted" reaction) and `issues/main.py` building an issue body.

Unregistered platforms now get `NullUpdater`:

- a reaction returns True, because there is nothing to react to and the action
  (wontfix, duplicate, noted, issue close) should go ahead;
- a reply returns False and logs a warning, because the text would otherwise be
  silently lost. In the invalidate form this shows "Failed to add reply …" and
  the contribution is not confirmed; leave the reply empty for GitHub ones.
  Posting the reply as a GitHub issue comment would be the real feature, if
  wanted;
- `message_from_url` returns the same `success: False` shape as a missing
  Mention, so the views show no original comment.

The fallback was chosen over a check in each of the five callers so a new
platform can't bring the crash back.

## rewardsweb/utils/helpers.py

### 2026-12-12: splice point 855 -> 919

`convert_and_clean_excel` moves the 2023-12-16 to 2024-01-12 block, which sits
at the bottom of the sheet, back to its place by row position. The position
counts data rows only (period headers and blank rows are dropped first).

64 rows for April to August 2022 were added to the sheet above that point, so
855 became 919. **This matches only an export made after those rows are in the
sheet**; an older `contributions.xlsx` needs 855.

Those 2022 rows were already paid (GitHub discussions #119, #157, #187, #205);
their Comment column says so, because the period headers are not imported.

---

## rewardsweb/walletauth/, rewardsweb/frontend/src/: wallet sign-in ported from the ASA Stats frontend (2026-12-12)

Done before the Mainnet deploy of the Rewards contract. The comparison that led
to it is in the planning workspace (`asastats_work/rewards-mainnet/WALLET-COMPARISON.md`).
The source of each piece is the ASA Stats frontend repository
(`wallet/src/walletAdapters.ts`, `wallet/src/binding.ts`,
`website/walletauth/verifiers.py`, `throttling.py`, `login_views.py`).

### Module `walletauth/verifiers.py`

The previous verify view checked the signature, sender = claimed address, and
"pay with amount 0". It did not check the network, the receiver, close-out,
rekey-to or grouping, and it refused every rekeyed account. The proof is a
real, submittable transaction, so a proof carrying `close_remainder_to` or
`rekey_to` that a wallet user approved without reading would have been accepted
and could later be broadcast by whoever holds it. The verifier now requires a
lone 0-ALGO self-payment with no close-out, rekey or group, a note exactly equal
to prefix + nonce (the old `split` check accepted a note that repeated the
prefix after the nonce), and the genesis id and hash of the session's network.

Rekeyed accounts are accepted when algod reports the sender's `auth-addr` equal
to the claimed authorizing address. The `authorizing_address` field (`sgnr`) is
the client's word; without the algod call it lets anyone sign for any account.
The algod client is the contract's one for that network (`contract/.env`,
`ALGOD_*_<NETWORK>`); if the lookup fails the proof is refused.

Not ported: Falcon (post-quantum, `pqsig`) signatures, which need algod's
simulate endpoint for verification, and the EVM/xChain verifier. No wallet the
site lists produces either.

### `walletauth/views.py`: `safe_next`

`next` from the verify body went straight into `redirect_url`, which the page
assigns to `window.location.href`: an open redirect, including `javascript:`
targets. It is now kept only when `url_has_allowed_host_and_scheme` accepts it
for this host.

### `WalletNonce.binding`

The nonce request carries a 32-byte random secret made by the page; its SHA-256
is stored on the nonce and the verify must present the same secret. Without it,
a nonce requested by a malicious page for a victim's address, signed by the
victim there, could be redeemed by the attacker's own browser session. Unlike
the frontend, the binding is required: the rewards bundle ships with the views,
so no client sends a nonce request without one.

### `walletauth/throttling.py`

Nonce and verify are anonymous and each nonce is a database row, so they are
limited per IP (`WALLETAUTH_LOGIN_RATE`, default `10/min`). Tests clear the
cache around each test; without that the limit fails unrelated tests with 429.

### `frontend/src/walletAdapters.ts`, `main.ts`, `ActiveNetwork.ts`

use-wallet 4 to 5, versions pinned to the frontend's. Version 5 takes adapter
objects from separate packages (`@txnlab/use-wallet-pera` and so on), not
wallet id strings; Kibisis is added. Pera and Defly are given the WalletConnect
chain id for testnet at construction, otherwise a testnet page asks the wallet
for no particular chain. Because the chain id is fixed at construction, the
network switch now stores the network in the session, disconnects the wallets
and reloads the page instead of calling `setActiveNetwork`. use-wallet 5 does
not persist the network itself (`persistNetwork` unset), and `main.ts` now
builds the manager on the network `/api/wallet/active-network/` returns; it
used to fetch that answer and always start on testnet.

Cleanup moved from `beforeunload` to `pagehide`, as in the frontend: opening a
wallet through a `wc:` link fires `beforeunload` while the page stays. The old
handler also called `resumeSessions()` while leaving the page.

`WALLET_CONNECT_DEFAULT_NETWORK` (default `testnet`) is the network of a session
that never chose one; set it to `mainnet` once the Mainnet app is live.

### `frontend/src/RewardsClient.ts`: app ids

The Mainnet app id was a hard-coded `0`. App ids are now read from the ARC-56
artifact's `networks` section (genesis hash to `appID`), which
`contract/deploy.py` writes on deploy, so the Mainnet id arrives with the
artifact commit and a rebuild of the bundle.

### `frontend/jest.config.cjs`

use-wallet 5 ships ES modules only, so ts-jest also transforms `.js`/`.mjs` from
the listed packages (same patterns as the frontend).

### Correction (2026-12-12, later the same day)

`WALLET_CONNECT_DEFAULT_NETWORK` now defaults to `mainnet`, and so does every
other network default (`contract/network.py` `ACTIVE_NETWORK`,
`reclaimable_addresses`, `deploy_app`, `is_admin_account_configured`, the
`deploy_dapp` command, `main.ts`'s fallback). Testnet is about to be dropped
altogether (user, 2026-12-12); until then it stays selectable. The
transparency report's indexer was the testnet one while its explorer links were
already Mainnet; it is the Mainnet indexer now.

### `walletauth/verifiers.py`: Falcon-1024 accounts (2026-12-12)

Post-quantum (`pqsig`) proofs are accepted after all; the user wants
post-quantum accounts to sign in. Algorand uses a deterministic Falcon variant
that no Python library implements, so the signature is checked by the node:
`simulate_raw_transactions` answers HTTP 200 only when every signature
verifies, even if the transaction itself would fail (an account that cannot
pay the fee can still prove its key). Any refusal or unreachable node is a
rejection. Before the node call, the key must derive the sender's address (or
the authorizing address of a rekey confirmed with algod), and the material must
have Falcon-1024 sizes: 1793-byte key, 64 to 1423-byte signature. Same design
as the frontend's `walletauth/crypto.py`, where the node's answers were
measured on Mainnet. Requires py-algorand-sdk 2.12.

## rewardsweb/core/linking.py: identifying contributors from connected accounts (2026-12-12)

From this cycle contributors collect their rewards themselves, so the site must
know which contributor a signed-in user is. Two ways in: a verified wallet
address (`Contributor.address`), and a connected social account matched to a
`Handle`.

### `Handle.uid`

The sheet's names are display names for Discord people, so they cannot be
matched to an account. Each handle gets the platform's stable account id, the
same value allauth stores as `SocialAccount.uid` (Discord user id, GitHub and
Twitter numeric ids, Reddit's account name). `Handle.handle` keeps the name:
the Discord bot, the trackers and `excel2db` all look people up by name with
trigram fuzzy matching, and an id there would break them. The uids are
filled from `asastats_work/rewards-mainnet/handles/` in the planning workspace.

### `contributor_for_social_account`

Discord matches only by uid. GitHub, Reddit and Twitter names in the sheet are
handles, so an exact, case-insensitive handle match is also accepted when it
is unique and the handle has no uid yet; the account's uid is then stored, so
a later rename on the platform still matches.

### `attach_contributor`

A profile holds one contributor (`Profile.contributor` is one-to-one). When a
second one is identified: an empty contributor (no contributions, no handles,
typically made by a wallet sign-in) is merged into the other and its address
kept; two contributors with history are never merged automatically, nor are two
with different addresses, nor a contributor that another profile holds. Those
cases are logged for an admin.

### Signals, `walletauth/views.py`, Linked Accounts page

Linking runs on every login and whenever allauth connects or updates a social
account. A wallet verify by a user who is already signed in (say through
Discord) now adds the address to that user; before, it logged them in as
whoever owned the address, or as a new user. The Linked Accounts page
(`socialaccount/connections.html`) offered its providers with
`process='login'`, which signs in as the social account's user instead of
connecting it; it passes `process="connect"` now, and carries the wallet cards.

## rewardsweb/frontend/jest.config.cjs: coverage enforced at 100% (2026-12-12)

Lines were 100% but functions 94%: six callbacks (two `subscribe` listeners,
a `DOMContentLoaded` listener, `destroy()`, the error message's 5-second
removal) were registered by tests but never run. Tests now run them, and the
config enforces 100% on all four measures, as the frontend's `wallet/` does,
so a new uncovered callback fails the run instead of lowering a number nobody
reads. Test files and `setupTests.ts` are excluded from collection by name.

## deploy/roles/projectsetup/files/molecule_users.py: placeholder user data in Molecule (2026-12-12)

Molecule failed in `excel2db`: "Can't locate a single contributor for
orad.algo" (Algo Coins, django.algo). Molecule downloads the live sheet but
skips `addresses.csv` and `users_without_addresses.csv`, so no name has an
exact handle and every row goes through `from_handle`'s trigram fallback. An
early `orad.algo` row merged into `django.algo`; once `Algo Coins` was in the
sheet, the later `orad.algo` rows matched two contributors and the import
stopped. Production is unaffected: its address files give every name an exact
handle (the contributions handoff's "add exact handles" rule).

The role now writes, in Molecule only, a `users_without_addresses.csv` with
one row per sheet name and a placeholder address (`MOLECULE000123AAA…`).
Names with the same bare handle (`moloch10`, `g@moloch10`) share an address,
because the exact lookup ignores the platform and two contributors under one
handle raise the same error. Checked against the workspace copy of the sheet
on a scratch PostgreSQL: the error is reproduced without the file, and with
it all 1556 contributions import. Production code is unchanged; the fuzzy
fallback itself is still the trap the handoff describes.

## rewardsweb/contract/helpers.py: no app on the session network is "no allocation" (2026-12-12)

2c61f93 made `ACTIVE_NETWORK` "mainnet", but `Rewards.arc56.json` records only
the testnet app (750934138). `atc_method_stub` and `is_admin_account_configured`
looked the app up as `networks[sp.gh]["appID"]`, so on a Mainnet node the
lookup raised `KeyError`. `ClaimView` catches only `ValueError`, so
`/rewards/claim/` returned 500 to every signed-in contributor with a valid
address; the superuser allocation pages and the open reclaim-list API failed
the same way. The tests mocked the lookup and did not notice.

`app_id_for_genesis` now raises `ValueError("No Rewards app on this network")`.
The claim page shows 0, `reclaimable_addresses` returns an empty list,
`is_admin_account_configured` returns False, and the admin paths report the
message. Once the Mainnet contract is deployed and its artifact committed,
the pages work without a further change. Found at the start of the contract
audit (asastats-rewards-audit).

## Audit fixes W1, W2, W4, W6 (2026-12-12)

From the audit in the workspace's `asastats-rewards-audit/` (findings there).

### rewardsweb/walletauth/views.py `ClaimSuccessfulAPIView` (W1)
It had no permission class: an anonymous POST with any address and any `txID`
archived that address's issues, and the 500 that followed (no profile on
`AnonymousUser`) came after the update. Now `IsAuthenticated`, and the address
must be the signed-in user's contributor address (403 otherwise). The txID is
still not checked on chain; with the next fix a user can archive only their own
allocated issues, which costs nobody anything.

### rewardsweb/core/models.py `user_has_claimed` (W2)
It archived every issue of the address, so a claim between two allocation runs
archived issues still `ADDRESSED`; they were never allocated, for the claimant or
for co-authors on shared issues. Now only `CLAIMABLE` issues are archived. On a
shared issue the first claimant still archives it, but the others' allocations
are already on chain and their claim page reads the chain, so nothing is lost.

### rewardsweb/api/views.py `IsLocalhostPermission` (W4)
It read the first `X-Forwarded-For` entry, which the client writes: nginx's
`$proxy_add_x_forwarded_for` appends the real address after it. Now it reads
`X-Real-IP`, which both nginx locations overwrite with `$remote_addr`, then
`REMOTE_ADDR` (runserver). The bot still passes: it reaches nginx on 127.0.0.1
through the hosts entry the `setuphost` role writes.

### rewardsweb/contract/network.py `fund_app` (W6)
The default amount was `env.get("dapp_minimum_algo", 100_000)`, but the key is
always present, so the value was the environment string or None, which algosdk
refuses. The first Mainnet allocation run would have crashed at its third batch.
Now `int(... or 100_000)`, as `process_allocations` already did.

### rewardsweb/walletauth/views.py `AddAllocationsAPIView`, `ReclaimAllocationsAPIView` (W5, 2026-12-12)
Both answered anonymous POSTs: the first listed every pending address and amount,
the second ran `reclaimable_addresses()` (one algod call per box, no throttle),
so anyone could spend the node provider's quota. Now `IsAdminUser`, like the
`*-successful` endpoints the same admin pages call; the frontend sends the same
headers to all four, so the admin session passes.

### rewardsweb/core/models.py `Contribution.allocated`, `update_issue_statuses_for_addresses` (W3, 2026-12-12)
Allocation state was the issue's status alone. After a successful batch, every
`ADDRESSED` issue with a contribution from that batch became `CLAIMABLE`, so when
a later batch failed, the unpaid co-contributors of a shared issue were never
selected again (only `ADDRESSED` issues are). Making the status all-or-nothing
alone was not enough: the contract's `add_allocations` adds to an existing box,
so a rerun would pay the contributors already allocated a second time.

Now each contribution has `allocated`. A successful transaction marks the
contributions its amounts were summed from (the same queryset, by address), and
an issue becomes `CLAIMABLE` once no contribution with a valid address and a
non-zero reward is left unallocated. `pending_allocation()` (ADDRESSED, not
allocated) feeds the add-allocations page, its API and the batch run. The
close-as-addressed path in `core/views.py` uses the same marking per batch
instead of setting `CLAIMABLE` at the end; before, a failure there left the
issue `ADDRESSED` with some addresses already paid, and the next run paid them again.

Migration `core/0003_contribution_allocated` marks the contributions of
`claimable` and `archived` issues allocated. A side effect: setting an issue back
to `ADDRESSED` no longer allocates its paid contributions again.

### rewardsweb/contract/contract.py `delete_application`, `add_allocations` (R1, R2, 2026-12-12)
R1: deletion checked only the sender. Deleting with allocations left stranded the
pool in an account no program can sign for again, and `deploy.py` ships
`delete_dapp`, a routine step on testnet. Now deletion is refused while the app
account holds any box ("Allocations remain"), and it closes the token holding and
the ALGO to the admin, so a stray transfer or the box deposits are not lost
either. The admin must be opted in to the token (it already must be, for
`reclaim_allocation`). `network.delete_app` pays 3000 microALGO (call plus two
inner transactions) and references the token read from global state.

R2: `add_allocations` summed every token transfer to the app across the whole
group, so two calls in one group counted the same funding and allocated twice
what was paid. Now the funding must be the transaction right before the call,
with exactly the summed amount. Both callers (`network._add_allocations` and
`RewardsClient.addAllocations`) already build the group in that order. The
alternative from the audit (only one app call per group) was not needed: with a
fixed position a second call sees the first call, not a transfer.

Artifacts recompiled with puyapy 5.9.0, now pinned in `contract/requirements.txt`
(the committed TEAL was 5.4.0; audit R4). The ARC-56 `networks` entry was kept:
testnet app 750934138 still runs the old program; Mainnet will run this one.
Tests: 182 contract tests (10 new, five of them integration tests on a node),
100% lines and branches; the audit's R1 and R2 weakness checks now fail.

### rewardsweb/core/linking.py `HANDLE_MATCH_PLATFORMS` (W7, 2026-12-12)
GitHub and Twitter/X give a name out again after a rename or deletion, and the
stored ids were all Discord, so whoever registered a contributor's old name and
signed in got that contributor, and with a wallet could set an empty payout
address. Name matching is now Reddit only (Reddit never reuses names; its
allauth uid is the name itself). GitHub and Twitter match only by `Handle.uid`.
Cost: a contributor known only by a GitHub or Twitter name links through their
wallet, if their address is on record, or an admin stores the id. The audit's
other option (a superuser confirming each name match before an address can be
set) was not taken: it needs a new state on Handle and still lets the stranger
occupy the contributor.

### rewardsweb/contract/contract.py `setup` claim period (audit R4, 2026-12-12)
`setup` runs once and accepted any period: 0 makes every allocation expire as it
is made, and one near 2^64 makes `latest_timestamp + period` overflow, so every
`add_allocations` fails. Now 0 < period <= ten years (`MAX_CLAIM_PERIOD`). No
lower bound beyond 0, because testnet runs with 120 s and the integration tests
with 2 s. Recompiled with puyapy 5.9.0, `networks` kept.

Running the integration tests on a long-lived dev-mode node: the 2-second
reclaim test failed three times in a row on a node that had run for a while and
passed on a fresh one (dev-mode block timestamps drift). Restart the node before
reading that failure as a regression.

## rewardsweb/contract/artifacts/Rewards.arc56.json (2026-12-12)

Mainnet app 3810537696 created by the user with deploy_and_setup at 74b1afb:
admin P7GHA5R5ONDSLCIBW2N7KJ6U44A5BBTCOVCODUCQ7KZ62CR6RRP7BW5GGE (cold, signs in a
wallet), token ASASTATS 393537671, claim period 31536000 (one year). Its approval
and clear programs on chain match this artifact byte for byte (checked against a
public node). The id was added under the Mainnet genesis hash and
static/js/bundle.js rebuilt; testnet 750934138 stays and still runs the older
program. The wallet path does not top up box deposits (0.0261 ALGO per
allocation), so the app is funded with spare ALGO by hand.

## deploy/roles/nginx/templates/ssl.conf (2026-12-12)

Pera Connect would not connect on production ("check connection"). It first
fetches https://wc.perawallet.app/config.json for its WalletConnect v1 bridge
list (wss://wallet-connect-a..h.perawallet.app); connect-src blocked that, so it
fell back to its built-in default wss://7.bridge.walletconnect.org, which no
longer resolves (ERR_NAME_NOT_RESOLVED). Defly does the same with
https://static.defly.app/wc-bridge-servers.json, which lists the same Pera
bridges. connect-src now allows https and wss *.perawallet.app and
static.defly.app, plus data: (a wallet icon is fetched as a data: URL).

## deploy/roles/nginx/templates/ssl.conf (2026-12-12, later)

With the bridges allowed, Pera connected, but "Send transaction" (and the
sign-in) failed: the browser calls algod directly through use-wallet's default
node, https://mainnet-api.4160.nodely.dev (testnet-api.4160.nodely.dev after a
network switch), for /v2/transactions/params. connect-src now allows
https://*.4160.nodely.dev. A grep of every built chunk (static/js and
static/assets) for https/wss hosts found no other fetch target that the policy
still blocks; the rest are links, store pages and Defly's sound file.

## core/templates/account/snippets/algorand_connect.html, rewards admin pages (2026-12-12)

The login/link wallet cards showed every button at once (Connect, Disconnect,
Send Tx, Auth, Set Active) in a grid until the bundle hid them, and "Send Tx"
was a leftover test: a real 0-ALGO self-payment, reported only in the console.
Rebuilt after the ASA Stats website's wallet cards (frontend
website/templates/snippets/wallet_cards.html): Connect first; Set active,
Disconnect and the sign-in button start hidden and appear by state; the sign-in
button reads "Sign in" or "Link address"; Send Tx and sendTransaction removed,
debug console.info lines dropped. The network switch became one small row.

The admin pages (Add/Reclaim Allocations) sign with whichever wallet account is
active in the browser, but had no card to connect one: on Mainnet (cold admin,
no ADMIN_MAINNET_MNEMONIC on the server) the user signed in on the login page
with the admin wallet, which created a plain user and a Contributor for the
admin address (walletauth verify creates both for an unknown address), so the
site showed a contributor, not the superuser. The admin pages now render the
same cards with method="Admin" when the admin account is not configured:
connect only, no sign-in button, no network switch. The admin signs in with the
superuser account and connects the admin wallet there.

## rewardsweb/frontend/src/RewardsClient.ts: claim opt-in only when needed (2026-12-12)

The first Mainnet claim (round 67821226, group V1mbRnyj...) came from an
account that already held ASASTATS, yet the group carried a 0-amount self
opt-in, and that opt-in used the claim's 2000 microALGO fee. claimRewards now
asks algod `accountAssetInformation` first and adds the opt-in only when the
lookup fails (any failure counts as "not opted in": an extra opt-in is
harmless, a missing one makes the inner transfer fail). The opt-in pays the
1000 minimum; the claim keeps 2000 for its inner transfer.

claimRewards used to return txIDs[0], the opt-in's id, which the claim-successful
notification stored. It now returns the last id, the claim call itself.

## rewardsweb/frontend/package.json, rewardsweb/core/package-lock.json: Dependabot alerts (2026-12-12)

50 open alerts, all npm: 45 in development scope (jest, vite, typedoc and their
trees), 5 runtime (ws, decode-uri-component, uuid, all inside the wallet
libraries). `npm audit fix` (no --force) in core/ and frontend/ cleared most.
Then vite pinned 8.0.16 -> 8.1.7 (the 8.0.0-8.1.5 range), and ws 7.5.3 under
@walletconnect/socket-transport (Defly's WalletConnect v1) overridden to 7.5.15,
same major. Vite 8.1 renamed the lazy chunks and added a rolldown-runtime
chunk; bundle.js imports it relatively like main.esm, all referenced chunks
checked present. Jest 208 (frontend) and 59 (core) pass, 100%.

Left on purpose:
- decode-uri-component 0.2.2 (query-string 6 under @walletconnect/utils 1.8):
  the patched 0.5.x is ESM-only with a default export, and query-string calls
  `require('decode-uri-component')(...)`, so an override would break Defly
  connect. The input is WalletConnect URIs in the user's own browser.
- uuid 9.0.1 (Kibisis's avm-web-provider): the bug needs v3/v5/v6 with a
  `buf` argument; the provider calls only `v4()`.
- glob and minimatch under jest 29: fixed only by jest 30; test tooling, never
  given untrusted patterns.
- elliptic (crypto-browserify via vite-plugin-node-polyfills): npm reports no
  patched version at all; not among Dependabot's alerts.

## rewardsweb/core/models.py: issues archived at allocation, not at claim (2026-12-13)

The user's rule (2026-12-13): an issue is archived the moment its allocations
are in the contract for the contributors to claim. Before this, a successful
add_allocations moved an issue ADDRESSED -> CLAIMABLE and a claim moved every
CLAIMABLE issue of the claimant to ARCHIVED (`user_has_claimed`, audit W2).
That archived shared issues on the first co-contributor's claim, so the others'
rewards read "Archived" before they claimed.

Now `update_issue_statuses_for_addresses` sets ARCHIVED under the same W3
condition (no payable contribution left unallocated; wallet-less shares do not
hold it). A claim changes no issue; `user_has_claimed` is removed. CLAIMABLE
stays in the choices (no schema change) but nothing sets it; migration
core/0004 moves existing CLAIMABLE issues to ARCHIVED.

`pending_allocation()` used to list only ADDRESSED issues. A wallet-less
co-contributor on an issue that went CLAIMABLE was then never offered after
linking a wallet. It now also lists unallocated contributions on ARCHIVED
issues, but only where some contribution on that issue is allocated. That
condition keeps out issues archived by hand or by a GitHub import (their
contributions arrive allocated=False with none allocated), which were paid by
direct transfer before the contract. Migration 0003 marked every contribution
on an archived issue allocated, so no older cycle reappears.

The contributor page's "Claimable Rewards" banner read CLAIMABLE issues; it now
reads the on-chain box (`claimable_amount_for_address`, as the claim page does)
for the signed-in contributor's own page only; a failed lookup shows no banner.

The first two Mainnet claims (V75HAM 140,000, round 67821226; UEP4E4 110,000,
round 67823819) ran under the old code, which archives all the claimant's
CLAIMABLE issues, shared ones included (not checked on production).

## rewardsweb/utils/mappers.py, utils/importers.py, rewardsbot/: open-ended cycles (2026-12-13)

The user wants the cycle after 2026-08-01..2026-12-12 to have no end date
(a year or more, ended by hand later). `Cycle.end` was already nullable and
`Cycle.__str__`/`info()` handled it, but four readers assumed a date:

- `_check_current_cycle` (excel2db) compared `now > end`: TypeError. It now skips
  an open cycle and is given `latest("start")`; `latest("end")` sorts NULL first
  on PostgreSQL and last on SQLite, so it was the wrong key either way.
- `_map_closed_addressed_issues` took `latest("end")` as the current cycle; now
  `latest("start")`, as the API and trackers already do.
- Archived issues are placed by closing date; `_cycle_for_date` accepts an open
  end, otherwise issues closed in the open cycle were skipped.
- The Discord bot's Cycle refused a missing end ("/rewards cycle current"
  failed) and "/rewards cycle date" printed "ends on: None"; the user summary
  falls back to the start month.

Cycle pages print "Open" instead of "None". Ending the cycle later is setting
`end` in the admin; the next one starts the day after.

## deploy/roles/projectsetup/templates/environment_file_bot (2026-12-13)

Since 337f9b2 (2026-01-08) the bot's .env had
`REWARDS_API_BASE_URL={{ site_name }}/api`, with no scheme, so every bot call to
the API failed with aiohttp `InvalidUrlClientError` ("rewards.asastats.com/api/
cycles/48"); the user saw it as "Failed to fetch cycle information" on
2026-12-13 for cycles 48 and 49. Unrelated to the open-ended cycle.

The bot now gets the same `REWARDS_API_BASE_URL` as the app's .env, which the
trackers use (they post contributions successfully), falling back to
`https://{{ site_name }}/api` when the env files do not set it (Molecule).

The API views allow only localhost (`IsLocalhostPermission`, X-Real-IP or
REMOTE_ADDR). A public https URL passes only if the server reaches its own
name through 127.0.0.1; check with a curl on the server before trusting it.

## rewardsweb/core/models.py: shares in totals, Contribution.invalidated (2026-12-13)

The Discord bot's cycle summary showed every amount 100 times too small
(Tishka 1,400 for an allocation of 140,000): `Cycle.contributor_rewards` summed
`amount * percentage / 100`, but `percentage` is a fraction everywhere it is
written (importer default 1, mappers 1, API 1, form initial 1) and the
allocations pay `amount * percentage`. The old tests used 100 for 100%, which
is why the division looked right. A null percentage now counts as 1 (the
model default), not 0. The contribution forms still allow values up to 100 in
the browser: a 50 typed there pays 50 times the reward.

All totals now use the share (`share_expression()` in queries,
`Contribution.share` in Python): cycle summary and total, cycle list and
detail pages, the index page, contributor pages and the bot's contribution
lists. Before, the totals ignored the percentage, so shared rewards counted in
full for each person.

Invalidating a contribution (ContributionInvalidateView) only set `confirmed`
and reacted to the message; a contribution without an issue then looked like
an ordinary confirmed one. Cycle 48 showed 1,500,000 instead of 1,110,000 and
136 contributions instead of 100: the 36 rejected Twitter tracker suggestions
(ids 1562-1597, 390,000 as parsed). `Contribution.invalidated` (core/0005) is
now set by the invalidate action; `counted_q()` (not invalidated, issue not
wontfix) filters every total and count, the contributor page files flagged
ones under Invalidated, `pending_allocation()` skips them, and the cycle page
lists them with an "Invalidated" badge. Counts now leave out wontfix too.

## rewardsweb/core/views.py: CycleDetailView ordering (2026-12-13)

The cycle page listed contributions by `-id` only, so the 36 invalidated
tracker rows of cycle 48 sat among the real ones. They are now ordered
`("invalidated", "-id")`: newest valid contributions first, invalidated ones
at the end, newest first among them (user's request). Wontfix-issue rows are
not moved; only the `invalidated` flag counts here.

## rewardsweb/core/views.py: close as addressed no longer allocates (2026-12-13)

`IssueDetailView._handle_close_submission` used to run
`process_allocations_for_contributions` after closing an issue as addressed:
server-side signing with the admin key from the environment. Since the
Mainnet app (3810537696) has a cold admin whose words never reach the server
(R3, 2026-12-12), that step could only fail. On the first real close (GitHub
#1486, FoggyFinder's Discord login report) it showed a red "Unknown error":
the contributor had no wallet, so there was nothing to allocate either way.
Closing now only closes the tracker issue, reacts to the messages and sets
ADDRESSED; the contributions stay unallocated and appear on Add Allocations
(`pending_allocation()`) once their contributor has an address. The
server-signed batch on that page (`rewards/views.py`) stays: it runs only
when `is_admin_account_configured()`.

## rewardsweb/core/templates/core/issue_detail.html: messages rendered once (2026-12-13)

The page rendered `{% messages_toast %}` itself and through base_generic.html,
so it held two `#django-messages` containers. site.js shows and removes the
first on load; the next htmx swap (opening a modal, saving labels) found the
second and showed the same toasts again. The page's own copy is removed.

## rewardsweb/core/views.py: closing comment is a reply to the reporter (2026-12-13)

The close modal's comment went to the tracker (`close_issue_with_labels(comment=...)`
creates a GitHub comment). That was never the intent (user, 2026-12-13): the
comment answers the person who reported, so it now goes as a reply to each
contribution's original message through the platform updater (Discord replies
with `message_reference`), and nothing is posted on the tracker. A reply that
fails, raises or has no message URL leaves the close intact and lists the URL
in one warning toast. The first real close (#1486) still has its comment on
GitHub, from before this change. The provider method keeps its `comment`
argument; the view no longer passes it.

## rewardsweb/rewards/helpers.py: tracker label `archived` at allocation (2026-12-13)

Until now the site never changed tracker labels when it allocated: the
database set the issue ARCHIVED (32542af) and the user swapped GitHub's
`addressed` for `archived` by hand (`gh issue edit`), as for cycle 48. After
#1486 was allocated (FoggyFinder, round 67848626) the user asked for this to
happen automatically: "from now on everything should be automated".
`update_issue_statuses_for_addresses` now returns the issues it archived and
`added_allocations_for_addresses` passes them to `archive_tracker_labels`,
which reads each issue's labels, drops `addressed` (any case), adds
`archived` and keeps the rest (`set_labels` replaces the whole set). Only
issues archived by this allocation are touched: a shared issue keeps
`addressed` until its last payable share is allocated, the same moment the
database archives it. A tracker failure never undoes the allocation (it is
already on chain); it lists the issue numbers in one warning toast, to be
swapped by hand. The labels agree with what a re-import from GitHub expects
(`archived` -> ARCHIVED).

## .github/workflows/build-contract.yml: `pull_request`, not `pull_request_target` (2026-12-14)

Every run failed before any job started: "GitHub restricts
`pull_request_target` on public repositories by default". GitHub rejects the
whole workflow file for it, so the push runs on main failed too. The trigger
never did what it seemed to: under `pull_request_target` `actions/checkout`
takes the base branch, so a PR's contract tests ran main's code, with the
Codecov secret available. `pull_request`, as in build.yml, molecule.yml and
ansible-lint.yml, runs the PR's own code without secrets (Codecov upload from
a fork PR goes tokenless or is skipped; the tests still run).

## rewardsweb/trackers/xapi.py: tweepy replaced; oauthlib 4 (2026-12-14)

Dependabot alerts 219, 220, 295, 300: oauthlib 3.3.1 (fixed in 4.0.0/4.0.1).
No Dependabot PR could be opened: tweepy (4.17.0 and master) requires
`oauthlib<4` (upstream PR tweepy#2245 open), while django-allauth 65.23.1
requires `oauthlib>=4.0.1`. tweepy blocked both upgrades. The four bugs are in
oauthlib's provider endpoints, which nothing here uses (allauth is a client,
the tracker reads with the bearer token); the user chose to remove tweepy
rather than dismiss the alerts (2026-12-14), so allauth's future fixes are not
held back either.

`XApiClient` covers the three calls the code made: `get_tweet` and
`get_users_mentions` with the app-only bearer token (tracker), `create_tweet`
signed with OAuth 1.0a user keys through `requests_oauthlib.OAuth1`, as tweepy
did (`TwitterUpdater`, the closing reply to the reporter since 937e8f1). Tweets
keep tweepy's types (int `id`/`author_id`, parsed `created_at`) so the ids
stored in `Mention` compare as before. A non-2xx answer raises
`requests.HTTPError` carrying X's error text, the updater catches
`requests.RequestException` (was `TweepyException`). requests-oauthlib is
now a direct requirement (also pulled by atlassian-python-api).

base.txt sets the floors `django-allauth>=65.23.1` and `oauthlib>=4.0.1`
because the normal deploy installs with `state: present`: without them the
server keeps 3.3.1. allauth 65.19-65.23 backwards-incompatible notes are IdP
only. oauthlib 4.0 breaking changes are provider side only. Not checked
against the live X API from here: the first mention and the first reply after
deploy are the check.

---

## rewardsweb/trackers/twitterapiio.py: Blipbird replaces TwitterAPI.io (2026-12-21)

TwitterAPI.io closed on 2026-12-19; every request answers 410
`service_discontinued` (checked 2026-12-21). `check_mentions` logs a failed
request as "Found 0 new mentions" in `MentionLog`, so the outage shows only in
the tracker's log file.

The change is GitHub PR #332, written by a Blipbird employee (disclosed there),
plus the deploy setting it lacked: `TRACKER_BLIPBIRD_API_KEY` in the
`projectsetup` role's `environment.yml`, without which the key never reaches
the server. With that key set both requests go to `api.blipbird.com`; without
it the old service is used. The module, tracker and platform name stay
`twitterapiio`, because the checkpoint and the processed mentions are stored
under that name.

Default poll interval 15 -> 30 minutes (user, 2026-12-21). Blipbird charges
$0.0003 even for an empty search, so polling is nearly the whole cost: about
$0.44 a month at 30 minutes, $0.87 at 15 (measured 95-96 polls a day; 36
mentions, 28 replies, saved in December). The smallest top-up is $20 and expires after 12
months.

A mention that is skipped (handle not in the text, case-sensitive) or fails is
not saved, so it is fetched and charged again on every poll until a newer one
is processed. Not checked against the live Blipbird API from here.

Correction (2026-12-31): Blipbird charges $0.30 per 1,000 tweets returned, with
$0.0003 as the minimum for a search, not $0.0003 for every search.

---

## rewardsweb/trackers/twitterapiio.py: changed start times, EveryInfra (2026-12-31)

Blipbird's search left out the three newest saved mentions (2026-12-08 07:52,
12-09 03:30, 12-12 17:47 UTC), and so did EveryInfra's with the same query. Both
find them only for some start times: with 40 different ones at each, Blipbird
found all three 3 times and EveryInfra 8 times. Every answer had either all
three or none, so an answer is a current or an out of date copy. The same query mostly
repeats its answer. The cause is probably X's own search; not proven.

The old tracker asked from one second after the newest saved mention, the same
query at every poll until something new was saved, so one bad start time could
hide everything, and a mention older than the newest saved one was lost. Now
every poll asks from a random moment 7 to 14 days before the newest saved
mention, and leaves out the saved ones. At 1 in 5, a day of 48 polls misses with
a chance of about 0.00002; at Blipbird's 3 in 40, about 0.02. This assumes that
polls are independent, which was measured over minutes, not days. The log says at
each poll whether the answer was current, that is, included the newest saved
mention.

Saved mentions, tweets without the handle and tweets older than asked are left
out before the parents are fetched, because each parent costs money at every
poll. The last kind is real: EveryInfra returned a tweet from before the start
time, and without the check an old mention could become a new contribution.

`TRACKER_X_PROVIDER` chooses blipbird or everyinfra; without it a Blipbird key
selects Blipbird, as before. EveryInfra is a POST with other field names,
converted in `_from_everyinfra`. Its search gives no parent's ID (0 of 83
replies), its lookup by ID does (10 of 10 the same as Blipbird's), so a reply is
looked up first. If the ID is still unknown the reply is left for a later poll:
saved without a parent it would credit the suggester for good. A page holds 20
posts; only a full page is followed by the next.

Cost at 30 minutes, now that answers are rarely empty: EveryInfra $0.000792 a page,
about $1.14 a month; Blipbird $0.0003 a tweet, about $1.30 to $2.60 with 3 to 6
tweets an answer. Not run against either live service from here; the read-only
check is in the deploy steps.

First run with a real key (2026-12-31, read only, by the user): the six saved
mentions it returned matched the database in all fields, parents included. It
also returned five from 2026-12-03 and 12-04 that were never saved, one of them
already paid in the closed cycle 48 by its GitHub issue (#1482): a restart would
have recorded it again. So `TRACKER_TWITTERAPIIO_STARTING_TIMESTAMP` is now also
the earliest time a mention may have, not only the start for an empty database.
Move it forward when older mentions must stay out, for example after a cycle is
closed or the database is recreated. An empty database now varies the start
time too; before, a bad one could have hidden everything without a word.

## rewardsweb/requirements/production.lock.txt - urllib3 2.8.1 (2027-01-01)

Moved ahead of the monthly round, alone. 2.8.1 closes four advisories; two of them let a server that answers us with a broken reply hold a request for
ever (CVE-2026-141413) or fill the memory (CVE-2026-141414). Both were reproduced with 2.8.0, also through `requests`, and are gone with 2.8.1. We ask
known services only, so nothing was urgent.

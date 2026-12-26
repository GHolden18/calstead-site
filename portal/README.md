# Client portal

Clients sign in at `/portal/` to see their AI employees, monthly reports and invoices.
Calstead's admin gets one more view, "Calstead admin", in the same portal (the View list in the account menu):
all clients, AI employees, requests and invoices. Clients never see it. `/portal/admin/` now forwards there.
Each client has its own company admins, who add and remove their team on the Account page (`0006_company_admins.sql`).

Rule: Calstead never holds client data. Agents send counts only (how many tasks, how many
catches, and catch labels from each agent's fixed list). The database rejects anything else.

## Files

| Path | What it is |
| --- | --- |
| `index.html`, `app.js` | The client pages (overview, each AI employee, reports, billing, account) |
| `admin/` | Calstead's admin view, loaded into the portal for an admin only: clients, people, AI employees and their keys, counts by hand, notes, reports, invoices, vendor costs, change requests |
| `data.js` | Data layer. Supabase when `config.js` is filled in, otherwise demo mode with made-up data |
| `config.js` | Supabase project URL and publishable key (both public by design) |
| `vendor/supabase.js` | supabase-js 2.120.0, served from here so the portal has no outside script dependency |
| `supabase/migrations/` | Tables, privacy rules (row-level security) and the `report_counts` endpoint |
| `supabase/functions/` | `stripe-webhook` (Stripe to portal invoices) and `billing-portal` (opens Stripe's page to change how a client pays) |
| `reader/` | The drawing reader's page. Its agent is `agent-kit/drawing_reader.py`. A finished read opens on one question at a time, most important first (`sorted()`, `nextStop()`), then one check of what was filled in for the shop (`ready()`), then Done; the full sheet is one tap away. Every question, parts-list mismatch and blank line can be answered on the page; `settle()` rebuilds the quote sheet, parts, route and checks from the untouched read plus the log of answers, with no AI call, until nothing is open and the sheet is final (tests: `agent-kit/test_answers.py`) |
| `planner/` | The production planner's page. Its agent is `agent-kit/planner.py` (tests: `agent-kit/test_planner.py`); made-up vendor emails are in `demo/planner/` |
| `visual.js`, `visual.css` | The Visual Center (`#visual/...`): the whole shop as block diagrams you tap into (plant, machine, part), plus flow charts for each AI employee (`#visual/<employee>/<chart>`, listed in `SUBS`; `chart()` draws one from a list of blocks and lines). Charts marked `off` are built but left out of the menus. **Sample data only**, labeled on the page. Its tab shows only when a client has a drawing reader, planner or steel buyer. A real shop needs shared job numbers, hours per step and finished counts first |
| `buyer/` | The steel buyer's page. Its agent is `agent-kit/buyer.py`; `agent-kit/won_order.py` works out where each step is done (our shop, another plant or an outside vendor) and the steel list, which the planner hands to it (tests: `agent-kit/test_buyer.py`). `agent-kit/steel_watch.py` is its daily check of public steel price indexes and tariff notices, run by cron with `buyer.py --watch`. Its catch types in the portal are `Late steel` and `Parts missing`. An optional free `BLS_KEY` in `.buyer.env` helps if the price index says its daily limit is used up |
| `agent-kit/report_counts.py` | Drop-in script an agent runs to send its daily counts |

`guard.js` runs first on every portal page: it moves http visitors to https and hides the page inside another site's frame. Each page
also has a Content-Security-Policy, so only scripts from this site run.

Demo mode: `/portal/?demo` (a client) and `/portal/?demo=admin` (Calstead's admin view) always use made-up data. With `config.js`
empty, the portal is in demo mode everywhere.

## Demo portals

A client whose name ends in "(demo)" is a demo of the portal for a company that hasn't signed (`demo-mode.js`). It stays out of
the admin's client list and counts, shows a demo line on every page, and its numbers are made up in the browser, never stored.
Set on its agents' `settings`: `app` (reader or planner), `on` (a Calstead agent to borrow until it has its own helper; only Calstead can open it then), `rate`
(`[tasks a day, share flagged]`) and `theme` (`{"brand":"#...","brandInk":"#..."}`). Open one from the View menu, or at
`/portal/?view=<client id>`. Sample drawings are in `demo/reader/`. `agent-kit/setup/orgo-demo.sh`
installs its own reader and planner, which anyone outside Calstead needs.

## Going live (about 10 minutes, once there is a paying client)

1. Make a Supabase project for the portal (the free plan allows 2 active projects; both are in use
   by Fatside-dev and ichnogram-dev as of Dec 16, 2026, so this needs Pro or a paused project).
2. Run `supabase/migrations/0001_portal.sql`, then `0002_admin_seed.sql` (Gabe's admin email).
3. Supabase dashboard, Authentication:
   - URL configuration: Site URL `https://calsteadstudios.com/portal/`; redirect URLs
     `https://calsteadstudios.com/portal/` and `https://calsteadstudios.com/portal/admin/`.
   - Emails: set up custom SMTP (for example from the calsteadstudios.com mail provider). The
     built-in sender only sends a few emails an hour and is for testing.
   - Edit the **Magic link or OTP** and **Confirm sign up** emails (both are used: returning people get the first, new people the second).
     Show the code as `{{ .Token }}`, and link the button to `https://calsteadstudios.com/portal/#signin={{ .TokenHash }}`.
     Don't use `{{ .ConfirmationURL }}`: mail scanners open it, which uses up the link and the code together.
   - Hooks: **Before User Created**, type Postgres, function `public.only_invited` (from `0007_sign_in_safety.sql`).
     Then only people on a client's team, or a Calstead admin, can get a login.
4. Put the project URL and publishable key in `config.js`.
5. Sign in at `/portal/` with founder@calsteadstudios.com, open the Calstead admin view and add the client, its people
   and its AI employees. "Make key" gives the three lines for the agent's environment file.
6. The site header's "Log in" button opens `/portal/`. Nobody can make their own account: only emails on a client's team get a login.
   The sign-in page gives every email the same answer. Don't set `shouldCreateUser: false`: a person added to a team has no login until
   their first code, so it would lock them out. The hook in step 3 is what refuses strangers.

## Backups and undo

See `ops/README.md`. Delete nothing by hand without reading it: `private.undo(tx)` puts back what one step deleted.

## Stripe (when the first paying client signs)

1. Open a Stripe account for Calstead Studios LLC (needs the business bank account and EIN).
2. Make a product "Managed AI employees" with a monthly price, a customer per client, and a
   subscription that sends invoices (Settings, Billing: turn on bank transfer (ACH) and card).
3. Put each client's `cus_...` id on the Clients tab of the admin page.
4. Deploy the two functions (`stripe-webhook` with JWT verification off; `billing-portal` with it
   on) and set secrets `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`.
5. In Stripe, add a webhook to `https://<project>.supabase.co/functions/v1/stripe-webhook` for
   `invoice.finalized`, `invoice.updated`, `invoice.paid`, `invoice.payment_failed`,
   `invoice.voided`, `invoice.marked_uncollectible`.
6. Turn on Stripe's customer portal (Settings, Billing, Customer portal) so "Change how you pay" works.

Until Stripe exists, invoices can be added by hand on the Invoices tab.

## How agents report

Orgo computer agents: copy `agent-kit/report_counts.py` next to the agent, add the three lines
from "Make key" to its environment, and call `report(done=..., caught=..., by_type={...})` once
a day (or on every run; the same day is overwritten, not added).

Copilot Studio agents: a Power Automate flow can POST the same JSON to
`/rest/v1/rpc/report_counts` (the HTTP action needs a premium license on the client's side).
Without that, Gabe types the monthly counts on the Counts tab from Copilot Studio's analytics.

## Tested (Dec 16, 2026)

On a local Supabase stack: sign-in by emailed link for admin, client, a person added before
they had a login, and a stranger (sees nothing); admin adds clients, people, AI employees,
keys, counts, notes and invoices; `report_counts.py` reports, and refuses an unknown key and a
catch label not on the agent's list; a signed Stripe `invoice.paid` event marks the invoice paid
and a bad signature is refused; a client cannot read another client's rows, draft reports,
agent keys or the admin list, and cannot make keys or add people.
Not tested: real Stripe calls (no Stripe account yet) and real email delivery.

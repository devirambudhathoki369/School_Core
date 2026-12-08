# Plans, subscriptions and free trials

The `licensing` app decides what a school can use and for how long. The
superadmin (the provider) sells **plans**. A school is put on a plan by a
**subscription**: a stretch of days at an agreed price, which is paid in one
or more **payments**. Whatever subscription is in effect today decides:

- which facilities the school has (exams, payroll, accounting, library,
  inventory, hostel, extra billing, canteen, PDF tools, mobile app);
- how many students and staff it can have;
- whether the school is open at all.

Everything else in SchoolCore is in every plan (`licensing/constants.py`,
`CORE_FEATURES`): admissions, attendance, fee billing, staff, notices and SMS,
ID cards, homework and routines, bus tracking, reports and the dashboard.

## What a plan is

| Field | Meaning |
|---|---|
| Facilities (`PlanModule`) | The modules a school on the plan has |
| Prices (`PlanPrice`) | One price per term: 1, 3, 6 or 12 BS months. A term with no price is not sold |
| `max_students`, `max_staff` | How many studying students (status 1) and employed staff (status 1) it is for. Empty means no limit |
| `trial_days` | The free trial the plan offers (0 to 365 days) |
| `is_public` | Shown to schools on their Plan & billing page, where they can ask for it |
| `is_active` | Off: retired. Schools already on it keep it until their subscription ends; nobody can choose it again |

A plan that no school has ever had can be deleted. Otherwise "delete" retires it.

A facility can also be sold on its own beside a plan, as an **add-on**, at a
yearly price (`AddonPrice`). For a shorter term the price is shared out: yearly ×
months ÷ 12, or × days ÷ 365 for a custom length, rounded to the rupee. The
price can be changed on each subscription.

Changing what a plan includes reaches every school on it at once. Changing a
price does not reach back: a subscription keeps the price it was agreed at
(`plan_amount` and each add-on's `amount` are stored on it).

`0002_default_catalog` seeds four plans (Starter, Standard, Premium, Enterprise)
and the add-on prices, but only on a database with no plans yet. They are a
starting point to edit, not fixed prices.

## Subscriptions

A subscription is one of:

- **Paid**: a plan for a term. It ends on the same BS day N months later,
  less a day (or the last day of the month, when that day does not exist).
  The price is the plan's list price unless one is typed, less a discount.
- **Free trial**: a plan for a number of days, at nothing. A school gets
  one free trial, ever (cancelled ones do not count).
- **Custom**: no plan. The facilities ticked, for the dates typed, at the
  price typed. Every school that existed before this app was put on a custom
  subscription (`0003_existing_schools`) that gives exactly the facilities it
  already had, up to its old renew date, at Rs. 0.

The database holds the rules, not only the code:

| Constraint | Rule |
|---|---|
| `licensing_sub_no_overlap` | A school's active subscriptions never overlap (a GiST exclusion on the school and the date range) |
| `licensing_sub_one_trial` | One active free trial per school |
| `licensing_sub_trial_free` | A trial is of a plan and costs nothing |
| `licensing_sub_dates`, `_term`, `_plan_amount`, `_discount` | Ends on or after it starts; a term is 1, 3, 6 or 12; no negative money |
| `licensing_payment_amount`, `_method` | A payment is more than nothing, made by cash, bank, cheque, wallet or other |
| `licensing_request_one_open` | One waiting request per school |

To renew, add a subscription that starts the day after the current one ends
(the form offers that date: `renew_from`). A chain of back-to-back
subscriptions counts as one paid-up stretch.

A subscription with payments cannot be cancelled: void the payments first
(each void keeps its reason). Cancelling keeps the row, with its reason.

## Where a licence stands

`licensing/services/licence.py` reads a school's licence from its
subscriptions. A school with none is read from its old `renew_date`.

| State | When | What the school sees |
|---|---|---|
| `current` | More than 30 days left | Nothing |
| `near` | 30 days or fewer left | A reminder every 5 minutes |
| `grace` | Ended, but within 15 days (0 for a trial) | A warning every 2 minutes; everything still works |
| `expired` | Past the grace days | Closed: every API answers `402 {"code": "licence_expired"}` and the portal goes to `/license_expired` |
| `not_started` | Its first subscription starts later | Closed, like `expired` |
| `unknown` | No subscription and no readable renew date | Nothing; nobody is locked out on a guess |

The lock is on the server (`SecuredAPIView.enforce_licence`). It covers the
school's admin, staff, canteen users and students, and the mobile app (sign-in
and every call). The admin's Plan & billing calls (`/licensing/mine*`) stay
open while the school is closed, so the admin can see what is owed and ask to
renew. Nothing is deleted while a school is closed.

## What a school has

`licensing/services/entitlements.py` writes the facilities of the subscription
in effect (its plan's, plus its add-ons) into `main.SchoolModule`. Every gate
in the system still reads only `SchoolModule`, as before. The sync runs:

- when a subscription or a plan's facilities change;
- once a day per school, on its first request (a cache key per school per day);
- from the scheduler every day at 00:10 Nepal time (`manage.py sync_licences`;
  `ENABLE_LICENCE_SYNC`), so a renewal that starts today takes effect even
  for a school nobody has opened.

`SchoolAdmin.renew_date` is kept as a mirror of the licence's last day, for the
older screens that read it. On a school with subscriptions, the school form
shows its renew date and facilities but does not change them: they are changed
under Subscriptions.

A facility that goes away is switched off, not deleted. It comes back with a
plan that includes it.

## Limits

Adding a student or a staff member past the plan's limit is refused with
`403 {"code": "plan_limit"}` and a message saying how many the plan allows
(`licensing/services/limits.py`, called from `StudentsView.post` and
`StaffView.post`). A bulk add counts every row. Nobody already enrolled is
touched when a school goes over its limit.

## Requests

A school admin can ask for a plan and a term from Plan & billing (or from the
`/license_expired` page). It shows on the superadmin's Subscriptions page.
"Make it" opens the subscription form filled in with what was asked; saving
marks the request done. Declining needs an answer, which the school sees. The
school can withdraw a request while it waits.

## API

Superadmin (`SuperAdminTokenAuthentication`, `UserTokenAuthentication`):

| Path | Methods |
|---|---|
| `/licensing/catalog` | GET plans (with how many schools are on each), facilities and add-on prices, terms, payment methods |
| `/licensing/plans` | POST add; PUT `{id, ...}` edit; DELETE `?id=` delete or retire |
| `/licensing/addon-prices` | PUT `{rows: [{module, yearly_amount, is_offered}]}` |
| `/licensing/schools` | GET one row per school; `?school=` one school in full |
| `/licensing/quote` | POST the terms of a subscription that is not saved: its dates and price |
| `/licensing/subscriptions` | POST add; PUT `{id, ...}` change |
| `/licensing/subscriptions/cancel` | POST `{id, reason}` |
| `/licensing/payments` | POST `{subscription, amount, method, paid_on, reference, note}` |
| `/licensing/payments/void` | POST `{id, reason}` |
| `/licensing/requests` | GET the waiting requests, or `?status=all` |
| `/licensing/requests/decline` | POST `{id, answer}` |

School admin (`AdminTokenAuthentication`, open while the school is closed):

| Path | Methods |
|---|---|
| `/licensing/mine` | GET the licence, usage, what the school has, the plans it can ask for, its subscriptions and payments |
| `/licensing/mine/requests` | POST `{plan, months, message}` |
| `/licensing/mine/requests/withdraw` | POST `{id}` |

A new school can start on a plan from the school form: `POST /api/admins` with
`licence: {plan, trial, months | trial_days, starts_on}`. Its renew date is then
the plan's last day. Without a plan (`licence.plan = "custom"` or no
`licence`), it starts on a custom subscription of the facilities ticked, up to
the renew date typed.

Dates go in and out as BS (`YYYY-MM-DD`) and are kept as AD.

## Screens

- Superadmin, **Subscriptions > Schools & billing**: every school's plan,
  state, paid-up date, students against the limit, and balance; the waiting
  requests; a school's subscriptions, payments and requests, with renew,
  change plan, free trial, record or void a payment, and cancel.
- Superadmin, **Subscriptions > Plans & prices**: plans, their facilities,
  prices, limits and trial; add-on prices.
- School admin, **Plan & billing**: the plan and days left, usage against the
  limits, what is and is not included, the plans with their prices, asking
  for one, and what has been billed and paid. Staff do not see it.

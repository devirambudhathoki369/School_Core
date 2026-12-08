"""The fixed rules of licensing. Prices, plans and what each includes are data
(the superadmin's Plans & pricing page); only what the code itself relies on
lives here. See backend/docs/LICENSING.md."""

# The terms a price can be quoted for, in BS months. A subscription of any
# other length is a custom one: its dates and amounts are typed in.
TERMS = (1, 3, 6, 12)
TERM_LABEL = {1: "1 month", 3: "3 months", 6: "6 months", 12: "1 year"}

# Days a PAID licence keeps working after its last day, with a warning on every
# screen, before the school is closed. The browser used to own this number
# (components/RenewAlert.jsx); the server does now, and sends it.
GRACE_DAYS = 15
# A free trial has none: the day after it ends the school chooses a plan.
TRIAL_GRACE_DAYS = 0
# From how many days before the end the school is reminded to renew.
NEAR_DAYS = 30

# The longest free trial the superadmin may give, in days.
TRIAL_MAX_DAYS = 365

# How a payment to the provider was made.
PAYMENT_METHODS = (
    ("cash", "Cash"),
    ("bank", "Bank transfer"),
    ("cheque", "Cheque"),
    ("wallet", "eSewa / Khalti / wallet"),
    ("other", "Other"),
)

# Licence states, as the API and the screens name them.
CURRENT, NEAR, GRACE, EXPIRED, NOT_STARTED, UNKNOWN = (
    "current", "near", "grace", "expired", "not_started", "unknown",
)
# States in which the school's people are refused (portal and app).
BLOCKING = frozenset({EXPIRED, NOT_STARTED})

# What every school has whatever its plan: the parts of the product that are not
# modules (main/constants/school_modules.py). Shown beside the plans so a school
# can see the whole of what it gets, not only what differs.
CORE_FEATURES = (
    "Student admissions, records, documents and promotions",
    "Attendance, with RFID and fingerprint devices",
    "Fee billing, collection, dues and receipts",
    "Staff records and per-person permissions",
    "Notices, SMS, birthday wishes and absence alerts",
    "ID cards for students and staff",
    "Homework, class routines and the timetable",
    "Bus tracking, where the school's buses carry a tracker",
    "Reports and the daily dashboard",
)

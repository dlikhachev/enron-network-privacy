from . import config

HOW_TESTED = (
    "**How we tested**\n\n"
    "The attacker has the public Enron emails and our public code, but not our key.\n\n"
    "1. Match exact sending times.\n"
    "2. Match each person's monthly email pattern.\n"
    "3. Rebuild the network from the public emails and look for people whose pattern of "
    "contacts is the same."
)
WHAT_THIS_MEANS = "**What this means**"

LIMITS_FIXED = (
    "- **Mailboxes are incomplete.** People deleted mail, and how much they kept changed during "
    "2001. So we count shares, not totals.",
    "- **The 150 mailboxes are mostly senior staff.** The finding describes this group, not all "
    "of Enron.",
)
LIMITS_LAST = (
    "- **Received mail is left out.** It says more about what people kept than about how they "
    "worked.",
    f'- **Some numbers are hidden.** "<{config.MIN_PEOPLE}" means fewer than {config.MIN_PEOPLE} '
    'people; "hidden" means fewer than '
    f"{config.MIN_PEOPLE} people stand behind the number, or it was withheld so a small number "
    "cannot be worked out by subtraction. No small group can be singled out.",
)

ASSUMPTIONS_TOP = (
    "Headers only: reading stops at the first blank line; subject, folders and message ID are "
    "dropped.",
    "Bcc is not read (it copies Cc).",
    "Inside Enron means enron.com, enron.net, enron.co.uk and internal address forms.",
    "One email means the same sender, the same second and the same recipients.",
    "Addresses are joined only by safe name rules; unclear names stay apart.",
    "Outside people are never in the network; outside organizations are only counted.",
    "The finding uses only sent mail, because received mail reflects what was kept.",
    f"The same people are compared with themselves, with Jan–Mar 2001 as the baseline; a person "
    f"counts in a month only with at least {config.MIN_SENT} sent emails.",
    "The attacker has the public emails and our code, not our key.",
    f"No published number describes fewer than {config.MIN_PEOPLE} people.",
)

INTRO = {
    ("ingest", "fields"): "How many files had each kind of header line.",
    ("ingest", "recipients_per_message"): "How many emails had each number of recipients, as "
    "written in the files, before bad addresses and repeated copies were removed.",
    ("ingest", "addresses"): "How many sender and recipient addresses were inside Enron, "
    "outside Enron, or bad.",
    ("ingest", "dates"): "How many dates could be read, and how many fell outside 1998–2002.",
    ("ingest", "reader"): "Unusual things the file reader met.",
    ("clean", "copies"): "How many copies of emails were read, left out and merged.",
    ("clean", "exclusions"): "Why emails were left out.",
    ("clean", "categories"): "Who the emails were sent to.",
    ("clean", "by_month"): "How many emails we kept in each month, mass emails included.",
    ("clean", "recipients"): "How many recipients emails have, from typical to the largest.",
    ("clean", "rates"): "Two shares: mass emails, and send times ending in :00 seconds.",
    ("identity", "joins"): "How addresses were joined into people, by rule.",
    ("identity", "unclear"): "Names we could not safely join, by reason.",
    ("identity", "group_sizes"): "How many addresses each person has.",
    ("identity", "owners"): "How each collected mailbox was linked to its owner.",
    ("analyze", "evidence"): "All 16 comparisons with Jan–Mar 2001, with units and ranges. "
    '"Owners compared" counts the people present in both Jan–Mar and that period (present '
    "means at least 10 sent emails in at least half of a period's months: 2 of 3, 1 of 2, "
    "1 of 1).",
    ("analyze", "owners_per_period"): "How many people were present in each period: at least "
    "10 sent emails in at least half of its months (2 of 3, 1 of 2, 1 of 1). Compared means "
    "present in both Jan–Mar and the period.",
    ("risk", "risk"): "Every attack against every fix: how many people were recognised, and "
    "how many candidate matches each had.",
    ("risk", "finding_check"): "Whether the December finding and the early result still hold "
    "after each fix.",
}

READABLE_COLUMNS = {
    "field": "Header line",
    "files": "Files",
    "recipients": "Recipients per email",
    "messages": "Messages",
    "class": "Address type",
    "senders": "As sender",
    "status": "Date check",
    "count": "Event",
    "name": "Item",
    "cell": "Count",
}
TABLE_COLUMNS = {
    ("ingest", "addresses"): {"recipients": "As recipient"},
}
FIX_ROWS = {
    "none": "none (no fix)",
    "hour": "times rounded to the hour",
    "day": "times rounded to the day",
    "week": "times rounded to the week",
    "month": "times rounded to the month",
    "suppress": "people with few emails hidden",
    "month+suppress": "month + hide few-email people",
}
TABLE_ROWS = {
    ("identity", "owners"): {
        "name": "matched by name",
        "activity": "matched by activity",
        "none": "no owner found",
    },
    ("risk", "risk"): FIX_ROWS
    | {
        "exact_time": "exact times",
        "monthly_pattern": "monthly pattern",
        "rebuild_match": "rebuild and match",
    },
    ("risk", "finding_check"): FIX_ROWS,
}
READABLE = {
    "inside": "inside Enron",
    "outside": "outside Enron",
    "invalid": "bad address (all kinds)",
    "invalid:no_at": "no @ sign",
    "invalid:no_dot": "no dot in the domain",
    "invalid:typo": "typo in an Enron domain",
    "invalid:group": "group or list name",
    "invalid:other_exchange": "other company's internal address",
    "invalid:other": "other bad form",
    "ok": "date read fine",
    "no_offset": "no time zone given",
    "out_of_range": "date outside 1998–2002 (all)",
    "unparsable": "date cannot be read",
    "missing": "no date",
    "out_of_range_before": "date before 1998",
    "out_of_range_after": "date after 2002",
    "capped": "header block cut at the size limit",
    "latin1": "read as latin-1 text",
    "duplicates": "header line repeated",
    "skipped_lines": "lines skipped",
    "no_sender": "no sender",
    "copies_read": "copies read",
    "copies_excluded": "copies left out",
    "copies_kept": "copies kept",
    "bad_recipients_dropped": "bad recipient addresses dropped",
    "copies_merged_away": "copies merged into another copy",
    "emails_after_merge": "different emails",
    "rule_b_candidates": "possible extra duplicates (only counted)",
    "bad_sender": "no usable sender",
    "date_out_of_range": "date outside 1998–2002",
    "no_recipients": "no recipients",
    "internal": "only inside Enron",
    "mixed": "inside and outside Enron",
    "outside_only": "to outsiders only",
    "emails_in_file": "emails in the file",
    "dropped_outside_sender": "outsider sender, left out",
    "outside_to_inside": "outsider writing to Enron, left out",
    "outside_to_outside": "outsider writing to outsiders, left out",
    "recipients_p50": "recipients: typical email",
    "recipients_p90": "recipients: 90th percentile",
    "recipients_p95": "recipients: 95th percentile",
    "recipients_p99": "recipients: 99th percentile",
    "recipients_p99_9": "recipients: 99.9th percentile",
    "recipients_max": "recipients: largest",
    "mass_share": "share of mass emails (fraction)",
    "share_seconds_zero": "share of send times ending in :00 seconds (fraction)",
    "same_name": "same name",
    "name_variant": "name variant",
    "first_last": "first and last name",
    "exchange": "internal Exchange form",
    "lotus": "internal Lotus form",
    "two_people": "could be two people",
    "same_email": "same email address twice",
    "chain": "chain of weak matches",
}

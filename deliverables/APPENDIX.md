# Technical appendix

Technical details behind [PRESENTATION.md](PRESENTATION.md).

## Data read

517,401 files read, <10 could not be read and were skipped.

How many files had each kind of header line.

| Header line | Files |
|---|---|
| message-id | 517,401 |
| date | 517,401 |
| from | 517,401 |
| to | 495,554 |
| subject | 517,401 |
| cc | 127,881 |
| bcc | 127,881 |
| mime-version | 517,398 |
| content-type | 517,398 |
| content-transfer-encoding | 517,398 |
| x-from | 517,398 |
| x-to | 517,362 |
| x-cc | 517,362 |
| x-bcc | 517,362 |
| x-folder | 517,362 |
| x-origin | 517,362 |
| x-filename | 517,362 |
| unknown | hidden |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

How many emails had each number of recipients, as written in the files, before bad addresses and repeated copies were removed.

| Recipients per email | Messages |
|---|---|
| 0 | 20,382 |
| 1 | 277,768 |
| 2-4 | 103,523 |
| 5-9 | 45,113 |
| 10-19 | 36,117 |
| 20-49 | 18,600 |
| 50+ | 15,898 |

How many sender and recipient addresses were inside Enron, outside Enron, or bad.

| Address type | As sender | As recipient |
|---|---|---|
| inside Enron | 429,833 | 3,165,758 |
| outside Enron | 87,567 | 527,186 |
| bad address (all kinds) | <10 | 155 |
| no @ sign | <10 | 69 |
| no dot in the domain | <10 | <10 |
| typo in an Enron domain | <10 | hidden |
| group or list name | <10 | <10 |
| other company's internal address | <10 | hidden |
| other bad form | <10 | 31 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

How many dates could be read, and how many fell outside 1998–2002.

| Date check | Messages |
|---|---|
| date read fine | 516,088 |
| no time zone given | <10 |
| date outside 1998–2002 (all) | 1,313 |
| date cannot be read | <10 |
| no date | <10 |
| date before 1998 | 1,232 |
| date after 2002 | 81 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

Unusual things the file reader met.

| Event | Files |
|---|---|
| header block cut at the size limit | 36 |
| read as latin-1 text | 90 |
| header line repeated | <10 |
| lines skipped | 69 |
| no sender | <10 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

## Noise found

How many copies of emails were read, left out and merged.

| Item | Count |
|---|---|
| copies read | 517,401 |
| copies left out | 21,071 |
| copies kept | 496,330 |
| bad recipient addresses dropped | 155 |
| copies merged into another copy | 253,138 |
| different emails | 243,192 |
| possible extra duplicates (only counted) | 1,796 |

Why emails were left out.

| Item | Count |
|---|---|
| no usable sender | <10 |
| date outside 1998–2002 | 1,313 |
| no recipients | 19,757 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

Who the emails were sent to.

| Item | Count |
|---|---|
| only inside Enron | 157,742 |
| inside and outside Enron | 9,427 |
| to outsiders only | 24,230 |
| emails in the file | 191,399 |
| outsider sender, left out | 51,793 |
| outsider writing to Enron, left out | 41,238 |
| outsider writing to outsiders, left out | 10,555 |

How many emails we kept in each month, mass emails included.

### Emails kept per month

| Item | Count |
|---|---|
| 1998-05 | <10 |
| 1998-09 | <10 |
| 1998-10 | hidden |
| 1998-11 | hidden |
| 1998-12 | hidden |
| 1999-01 | hidden |
| 1999-02 | hidden |
| 1999-03 | hidden |
| 1999-04 | hidden |
| 1999-05 | hidden |
| 1999-06 | 311 |
| 1999-07 | 414 |
| 1999-08 | 468 |
| 1999-09 | 527 |
| 1999-10 | 580 |
| 1999-11 | 501 |
| 1999-12 | 1,080 |
| 2000-01 | 1,965 |
| 2000-02 | 2,171 |
| 2000-03 | 2,654 |
| 2000-04 | 2,653 |
| 2000-05 | 3,282 |
| 2000-06 | 4,297 |
| 2000-07 | 4,044 |
| 2000-08 | 5,425 |
| 2000-09 | 5,776 |
| 2000-10 | 6,957 |
| 2000-11 | 8,277 |
| 2000-12 | 7,890 |
| 2001-01 | 7,015 |
| 2001-02 | 7,159 |
| 2001-03 | 8,806 |
| 2001-04 | 11,197 |
| 2001-05 | 12,510 |
| 2001-06 | 6,978 |
| 2001-07 | 5,557 |
| 2001-08 | 6,306 |
| 2001-09 | 6,774 |
| 2001-10 | 19,713 |
| 2001-11 | 15,203 |
| 2001-12 | 6,094 |
| 2002-01 | 10,104 |
| 2002-02 | 4,303 |
| 2002-03 | 1,973 |
| 2002-04 | hidden |
| 2002-05 | hidden |
| 2002-06 | hidden |
| 2002-07 | hidden |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

How many recipients emails have, from typical to the largest.

| Item | Count |
|---|---|
| recipients: typical email | 1 |
| recipients: 90th percentile | 11 |
| recipients: 95th percentile | 20 |
| recipients: 99th percentile | 88 |
| recipients: 99.9th percentile | 202 |
| recipients: largest | 891 |

Two shares: mass emails, and send times ending in :00 seconds.

| Item | Count |
|---|---|
| share of mass emails (fraction) | 0.0075 |
| share of send times ending in :00 seconds (fraction) | 0.56 |

## Identity

Inside addresses: 34,678; persons: 33,983; one-word names skipped: 127; self-links dropped: 12,807; persons linked to 2+ mailboxes: <10.

How addresses were joined into people, by rule.

| Rule | Joined addresses |
|---|---|
| same name | <10 |
| name variant | 480 |
| first and last name | 215 |
| internal Exchange form | <10 |
| internal Lotus form | <10 |
| Total | 695 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

Names we could not safely join, by reason.

| Reason | Unclear keys |
|---|---|
| could be two people | 105 |
| same email address twice | hidden |
| chain of weak matches | hidden |
| Total | 179 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

How many addresses each person has.

| Addresses per person | Persons | Addresses |
|---|---|---|
| 1 | 33,408 | 33,408 |
| 2 | 476 | 952 |
| 3-5 | hidden | hidden |
| 6+ | <10 | <10 |
| Total | 33,983 | 34,678 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

How each collected mailbox was linked to its owner.

| Link rule | Mailboxes |
|---|---|
| matched by name | 121 |
| matched by activity | 10 |
| no owner found | 19 |
| Total | 150 |

## Finding

We found no sign in owners' sent mail that anything changed before the bankruptcy. Apr–Jun 2001 showed no change; Jul–Sep 2001 could not be checked (fewer than 10 people were present in both periods); Oct–Nov 2001 showed no change. The only clear change came in Dec 2001. In Apr–Jun 2001, owners sent about 14 percent fewer emails (95% range 0.5 to 24). People's own mailboxes were less complete then (see the limits section of PRESENTATION.md), so we do not count this as a change. Emails sent in Oct–Nov 2001 may also be shaped by retention, in the opposite direction: more sent mail was kept then. In Dec 2001, after Enron filed for bankruptcy, owners sent about 68 percent fewer emails (95% range 60 to 75). They also sent 18 points more of their mail outside Enron (95% range 7 to 29). They also sent 13 points more of their mail to their top three colleagues (95% range 4 to 22).

How many people were present in each period: at least 10 sent emails in at least half of its months (2 of 3, 1 of 2, 1 of 1). Compared means present in both Jan–Mar and the period.

| Period | Owners present |
|---|---|
| Jan–Mar 2001 | 45 |
| Apr–Jun 2001 | 53 |
| Jul–Sep 2001 | 32 |
| Oct–Nov 2001 | 95 |
| Dec 2001 | 57 |

## Risk

No fix we tested makes the coded network safe. With the best fix that keeps the finding (times rounded to the month), 61.7% of the people left can still be recognised by the strongest test (80-100% of the most active). Rounding times reduces how many people can be recognised: 70.5% with no fix, 61.7% with month. Hiding people with few emails removes 79.1% of people and makes the rest easier to re-identify (92.3% of those left). We release only the aggregate tables in PRESENTATION.md and APPENDIX.md, where every number about people covers at least 10 people.

Whether the December finding and the early result still hold after each fix.

| fix | December: Emails sent | December: Colleagues per sent email | December: Sent mail going outside Enron | December: Sent mail to the three most-written colleagues | clear changes before October | finding holds |
|---|---|---|---|---|---|---|
| none (no fix) | down | none | up | up | 0 | yes |
| times rounded to the day | down | none | up | up | 0 | yes |
| times rounded to the month | down | none | up | up | 0 | yes |
| people with few emails hidden | down | none | up | up | 1 | no |
| month + hide few-email people | down | none | up | up | 1 | no |

These rates are a minimum: our attacks are not the strongest possible. We assume the attacker can rebuild our network from the public emails and knows which fix we used. If the key leaks, every code can be reversed, because addresses are easy to guess. A fix that treats everyone the same way cannot stop the rebuild attack; only removing or scrambling the individual records would. Ideas we describe but did not test: dropping not saying whether someone was in To or Cc, publishing only totals, adding random noise.


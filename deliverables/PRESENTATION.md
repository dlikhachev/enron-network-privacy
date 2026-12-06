# Results

## 1. In short

**Finding.** Enron's internal communication changed only after the bankruptcy. In the months we could check before December 2001 we found no sign of the collapse in it. In December 2001 the same people sent about two-thirds fewer emails, and more of what they sent went outside Enron and to their closest colleagues.

*The question we checked: Was there any internal sign of the collapse in network communication before December 2001?*

**What changed in December 2001.** Compared with Jan–Mar 2001, the same people:
- sent about two-thirds fewer emails;
- sent a bigger part of their emails to people outside Enron (+18 percentage points);
- wrote more to their few closest colleagues (+13 percentage points).

**What we looked at.** Only the emails each person sent: who they wrote to, how many people each email went to, and whether those people were inside or outside Enron. We left out received emails, because the collection kept them very unevenly.

**One gap.** For Jul–Sep 2001, the months when the CEO resigned, too few people had enough emails to compare, so we cannot say anything about those months.

**Privacy.** We replaced every person with a code. Our tests still show that about 6 in 10 people can be recognised from the coded email network, because the original Enron emails are public. So we publish only totals that cover at least 10 people.

## 2. The communication network in 2001

We look at who wrote to whom inside Enron, one calendar month at a time.

- A **person** is one individual inside Enron, however many email addresses they used.
- A **link** joins two people when one of them wrote to the other during the month.
- A **monthly network** is all the people and links of one calendar month.

Mass emails (sent to a very large number of people) are left out. The email collection is made of the mailboxes that were collected, so the number of people changes from month to month partly because of what was collected, not only because of what happened at Enron. The table and chart describe the mailboxes we have, not a change in behaviour; section 3 has the finding. The outside share in the last column covers all emails from Enron senders in the collection, not only the sent mail of the people in section 3, so it cannot be compared with the finding.

| Month | People active | Links | Emails | Different colleagues per person (average) | Share of all Enron emails sent outside, % (everyone in the collection; not comparable with the finding) |
|---|---|---|---|---|---|
| 2001-01 | 3,282 | 10,000 | 5,870 | 6.1 | 20.9 |
| 2001-02 | 3,280 | 10,133 | 5,919 | 6.2 | 21.6 |
| 2001-03 | 3,633 | 12,089 | 7,442 | 6.7 | 20.8 |
| 2001-04 | 4,193 | 14,282 | 9,307 | 6.8 | 21.7 |
| 2001-05 | 5,277 | 21,103 | 10,733 | 8.0 | 18.9 |
| 2001-06 | 4,246 | 14,238 | 6,154 | 6.7 | 15.5 |
| 2001-07 | 3,672 | 10,434 | 4,938 | 5.7 | 15.6 |
| 2001-08 | 4,149 | 12,228 | 5,491 | 5.9 | 13.6 |
| 2001-09 | 4,290 | 14,343 | 5,911 | 6.7 | 14.1 |
| 2001-10 | 6,507 | 27,876 | 17,450 | 8.6 | 12.0 |
| 2001-11 | 5,806 | 23,409 | 13,194 | 8.1 | 14.4 |
| 2001-12 | 3,140 | 10,308 | 5,169 | 6.6 | 16.4 |

![Colleagues per person (average)](figures/network.png)

Ups and downs follow which mailboxes were collected, not only what happened at Enron.

## 3. The 2001 finding

**Enron's internal communication changed only after the bankruptcy. In the months we could check before December 2001 we found no sign of the collapse in it.**

*The question we checked: Was there any internal sign of the collapse in network communication before December 2001?*

**How we measured**

- We compare the same people with themselves.
- January–March 2001 is the starting point.
- We look at four things in the emails they sent: how many emails, how many colleagues per email, how much went outside Enron, and how much went to their 3 closest colleagues.

**What we found**

| Measure | Apr–Jun 2001 | Jul–Sep 2001 | Oct–Nov 2001 | Dec 2001 |
|---|---|---|---|---|
| How many emails | −14% (−24 to −0.5) | can't check | no change | −68% (−75 to −60) |
| Colleagues per email | no change | can't check | no change | no change |
| Share sent outside Enron | no change | can't check | no change | +18 points (+7 to +29) |
| Share sent to the three closest colleagues | no change | can't check | no change | +13 points (+4 to +22) |

**How sure we are**

- **December 2001: sure.** The ranges are far from zero, and people's own mailboxes were about as complete in Dec 2001 as in Jan–Mar 2001: of the emails they sent that we can also see in a colleague's mailbox, 43 percent were still in their own mailbox in Dec 2001, against 40 percent in Jan–Mar 2001.
- **Before December 2001:** fairly sure of "no change" for Apr–Jun 2001 and Oct–Nov 2001; Jul–Sep 2001 unknown.
- **The dip in email numbers in Apr–Jun 2001** (about 14 percent fewer emails) is not counted as a change: people's own mailboxes were less complete then (29 percent of the emails they sent that we can see elsewhere were still in their own mailbox, against 40 percent in Jan–Mar 2001).

*How to read the numbers:* owners are the people whose mailboxes were collected (most of the 150 mailboxes could be linked to one person). A "95% range" is where the true change most likely lies; if it does not include zero, we call the change clear. "Points" are percentage points: from 20% to 38% is +18 points.

## 4. Can people be recognised?

**Result:** Codes alone do not protect people here. Even with the best fix that keeps the finding, about 6 in 10 people can still be recognised. So we publish only totals about at least 10 people, never the coded network.

**How we tested**

The attacker has the public Enron emails and our public code, but not our key.

1. Match exact sending times.
2. Match each person's monthly email pattern.
3. Rebuild the network from the public emails and look for people whose pattern of contacts is the same.

| Fix we tried | People removed (%) | People recognised (%, of those left, strongest test) | 2001 finding still holds? |
|---|---|---|---|
| None | 0 | 70 | yes |
| Times rounded to the day | 0 | 68 | yes |
| Times rounded to the month | 0 | 62 | yes |
| People with few emails hidden | 79 | 92 | no |
| Month + hide few-email people | 79 | 91 | no |

**What this means**

- Rounding times helps somewhat, but not enough.
- Hiding people with few emails removes about 8 in 10 people, and the rest are even easier to recognise.
- We expect that only publishing totals, or adding random noise, protects people; we did not test this.
- Our tests are not the strongest possible, so the real risk may be higher.
- If the key leaks, all codes can be reversed.

## 5. What we found in the raw data and what we did about it

| What we found | How much | What we did |
|---|---|---|
| The same email sat in many mailboxes | 517,401 copies became 243,192 different emails; 49% of all copies were repeats of another copy | Merged into one email each. |
| Impossible dates | 1,313 copies | Left out. |
| Emails with no recipients | 19,757 copies | Left out. |
| Bcc repeats Cc | 127,881 files had a Bcc line; an early check found it always repeats Cc | Bcc is not read. |
| Mass emails (very many recipients) | more than 100 recipients: 0.8% of emails | Marked; the finding is shown without them. |
| Send times rounded to the minute | 56% of send times end in :00 seconds | The duplicate check also needs the same sender and recipients. |
| One person with several addresses | 34,678 addresses became 33,983 people | Joined only by safe name rules. |
| Recipient name lists are unreliable | not counted | Not used. |
| Broken or mistyped addresses | 155 recipient addresses | Left out. |

## 6. Limits

- **Mailboxes are incomplete.** People deleted mail, and how much they kept changed during 2001. So we count shares, not totals.
- **The 150 mailboxes are mostly senior staff.** The finding describes this group, not all of Enron.
- **Small groups.** Each period is compared on 18 to 33 people (people with at least 10 sent emails in at least half of the months of both Jan–Mar and the period); for Jul–Sep 2001 there were too few to say anything.
- **Received mail is left out.** It says more about what people kept than about how they worked.
- **Some numbers are hidden.** "<10" means fewer than 10 people; "hidden" means fewer than 10 people stand behind the number, or it was withheld so a small number cannot be worked out by subtraction. No small group can be singled out.

Mailboxes hold only part of what was sent. Of the emails a person sent that we can see in a colleague's mailbox, how many did the sender still have in their own mailbox? Answer: 40 percent in Jan–Mar 2001, 29 percent in Apr–Jun 2001, 30 percent in Jul–Sep 2001, 68 percent in Oct–Nov 2001 and 43 percent in Dec 2001. So people's own mailboxes are incomplete, and less complete before October. How many emails and colleagues we count is partly shaped by what was kept. Shares are safer than counts: they stay about right when some emails are missing, as long as the missing ones are not special.

| Period | Senders | Sent emails also found in other mailboxes | Also in own mailbox (%) |
|---|---|---|---|
| Jan–Mar 2001 | 74 | 767 | 40.2 |
| Apr–Jun 2001 | 92 | 982 | 28.6 |
| Jul–Sep 2001 | 81 | 875 | 30.3 |
| Oct–Nov 2001 | 99 | 1,957 | 67.7 |
| Dec 2001 | 65 | 317 | 42.9 |

## 7. Evidence

All 16 comparisons with Jan–Mar 2001, with units and ranges. "Owners compared" counts the people present in both Jan–Mar and that period (present means at least 10 sent emails in at least half of a period's months: 2 of 3, 1 of 2, 1 of 1).

| Measure | Period | Unit | Change from Jan–Mar 2001 | Lower end of range | Upper end of range | Owners compared |
|---|---|---|---|---|---|---|
| Emails sent | Apr–Jun 2001 | % change | -13.7 | -23.9 | -0.5 | 33 |
| Emails sent | Jul–Sep 2001 | % change | hidden | hidden | hidden | <10 |
| Emails sent | Oct–Nov 2001 | % change | 1.4 | -18.2 | 24.5 | 29 |
| Emails sent | Dec 2001 | % change | -68.4 | -75.1 | -59.9 | 18 |
| Colleagues per sent email | Apr–Jun 2001 | colleagues | -0.26 | -0.95 | 0.15 | 33 |
| Colleagues per sent email | Jul–Sep 2001 | colleagues | hidden | hidden | hidden | <10 |
| Colleagues per sent email | Oct–Nov 2001 | colleagues | -0.3 | -1.57 | 0.42 | 29 |
| Colleagues per sent email | Dec 2001 | colleagues | -0.85 | -2.81 | 0.29 | 18 |
| Sent mail going outside Enron | Apr–Jun 2001 | points | -2.6 | -7.1 | 1.8 | 33 |
| Sent mail going outside Enron | Jul–Sep 2001 | points | hidden | hidden | hidden | <10 |
| Sent mail going outside Enron | Oct–Nov 2001 | points | -1.3 | -6.8 | 3.7 | 29 |
| Sent mail going outside Enron | Dec 2001 | points | 18.1 | 6.8 | 28.7 | 18 |
| Sent mail to the three most-written colleagues | Apr–Jun 2001 | points | -0.1 | -3.1 | 3 | 33 |
| Sent mail to the three most-written colleagues | Jul–Sep 2001 | points | hidden | hidden | hidden | <10 |
| Sent mail to the three most-written colleagues | Oct–Nov 2001 | points | -4.8 | -9.8 | 0.4 | 29 |
| Sent mail to the three most-written colleagues | Dec 2001 | points | 12.9 | 4.2 | 21.8 | 18 |

*<10: fewer than 10; hidden: fewer than 10 people stand behind the number, or it was withheld so a small number cannot be found by subtraction*

Every change is measured within the same owners, between 18 and 33 owners per comparison, always against Jan–Mar 2001. Jul–Sep 2001 could not be checked: fewer than 10 people were present in both periods. To see how much a result could move, we re-drew the group of owners 500 times and kept the middle 95% of the results: that is the range. The ranges are not adjusted for making 16 comparisons, so about one of the 16 ranges may miss zero by luck alone. People's own mailboxes were less complete before October and more complete in Oct–Nov 2001 (see the limits), so the number of emails is the least reliable measure, and sending fewer emails raises the share sent to the top three colleagues by itself. Retention in Dec 2001 (43 percent) was close to Jan–Mar 2001 (40 percent), which supports the December drop being real. Where fewer than 10 owners could be compared, the table shows hidden and we draw no conclusion. The retention share counts every email once, so people who send a lot weigh more, and it covers more senders than the people compared in the finding.

Every attack against every fix: how many people were recognised, and how many candidate matches each had.

| attack | fix | re-identified % | re-identified among people kept % | one candidate % | two to nine candidates % | ten or more candidates % | removed by fix % | median candidates | most active re-identified % | owners re-identified % | finding holds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| exact times | none (no fix) | 70.5 | 70.5 | 70.5 | 13.5 | 16.1 | 0 | 1 | 80-100% | 90-100% | yes |
| exact times | times rounded to the day | 67.9 | 67.9 | 67.9 | 16 | 16.2 | 0 | 1 | 80-100% | 90-100% | yes |
| exact times | times rounded to the month | 61.7 | 61.7 | 61.7 | 16.6 | 21.7 | 0 | 1 | 80-100% | 90-100% | yes |
| exact times | people with few emails hidden | 19.3 | 92.3 | 19.3 | 0.9 | 0.7 | 79.1 | 1 | 80-100% | 90-100% | no |
| exact times | month + hide few-email people | 19.1 | 91.4 | 19.1 | 1.1 | 0.7 | 79.1 | 1 | 80-100% | 90-100% | no |
| monthly pattern | none (no fix) | 46.2 | 46.2 | 46.2 | 9.3 | 44.5 | 0 | 3 | 80-100% | 90-100% | yes |
| monthly pattern | times rounded to the day | 46.2 | 46.2 | 46.2 | 9.3 | 44.5 | 0 | 3 | 80-100% | 90-100% | yes |
| monthly pattern | times rounded to the month | 46.2 | 46.2 | 46.2 | 9.3 | 44.5 | 0 | 3 | 80-100% | 90-100% | yes |
| monthly pattern | people with few emails hidden | 16.8 | 80.2 | 16.8 | 2.1 | 2.1 | 79.1 | 1 | 80-100% | 90-100% | no |
| monthly pattern | month + hide few-email people | 16.8 | 80.2 | 16.8 | 2.1 | 2.1 | 79.1 | 1 | 80-100% | 90-100% | no |
| rebuild and match | none (no fix) | 59.5 | 59.5 | 59.5 | 14 | 26.5 | 0 | 1 | 80-100% | 90-100% | yes |
| rebuild and match | times rounded to the day | 59.5 | 59.5 | 59.5 | 14 | 26.5 | 0 | 1 | 80-100% | 90-100% | yes |
| rebuild and match | times rounded to the month | 59.5 | 59.5 | 59.5 | 14 | 26.5 | 0 | 1 | 80-100% | 90-100% | yes |
| rebuild and match | people with few emails hidden | 18.2 | 86.8 | 18.2 | 0.8 | 1.9 | 79.1 | 1 | 80-100% | 90-100% | no |
| rebuild and match | month + hide few-email people | 18.2 | 86.8 | 18.2 | 0.8 | 1.9 | 79.1 | 1 | 80-100% | 90-100% | no |

### The 10 most important assumptions

1. Headers only: reading stops at the first blank line; subject, folders and message ID are dropped.
2. Bcc is not read (it copies Cc).
3. Inside Enron means enron.com, enron.net, enron.co.uk and internal address forms.
4. One email means the same sender, the same second and the same recipients.
5. Addresses are joined only by safe name rules; unclear names stay apart.
6. Outside people are never in the network; outside organizations are only counted.
7. The finding uses only sent mail, because received mail reflects what was kept.
8. The same people are compared with themselves, with Jan–Mar 2001 as the baseline; a person counts in a month only with at least 10 sent emails.
9. The attacker has the public emails and our code, not our key.
10. No published number describes fewer than 10 people.

All other details: [APPENDIX.md](APPENDIX.md)


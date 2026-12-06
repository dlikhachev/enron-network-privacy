# Decisions

## Architecture

```
 raw zone            private zone              work zone               deliverables zone
 data/raw/    -->    data/private/       -->   data/work/        -->   deliverables/
 archive             code <-> real identity    codes + dates only      aggregates only
 (stream read,       (the only place with      (no names, no           (no number about
  headers only)      real names/addresses)     addresses)              < 10 people)
          \__ people are coded as soon as data is read __/
```

The work zone has no names or addresses but is not anonymous: it can be linked back to the public emails. It stays private.

Only ingest reads the archive. Identity and risk also read `data/private/`.

## Header rule

Read `Date`, `From`, `To`, `Cc` and the mailbox owner. Stop at the first blank line. `X-From` goes only to the private lookup. `X-To`/`X-cc`, `Bcc` and the rest are dropped. Dates become UTC at once.
Why: the subject is content; the message ID and folder names can carry names or topics; `X-To`/`X-cc` repeat To/Cc as display names; `X-From` is needed only to join a person's addresses.

## Code scheme

Every address, mailbox, person and organization gets a keyed one-way code (HMAC-SHA256, 16 hex characters, one prefix per kind). A person's code comes from the resolved person, so all their addresses share it; the same key gives the same codes on every run. The key is a file outside the repo (`~/.config/enron_net/hmac.key`). Results do not depend on the key. Only Enron people get a person code.

## Analysis method

The finding uses **sent mail only**. Each person is compared with themselves: January–March 2001 against April–June, July–September, October–November and December. Twelve monthly networks show the picture over time.
Why sent mail: our first result ("circles grew and became tighter") came from received mail, which shows what people kept. We rebuilt the finding on sent mail: communication changed only after the bankruptcy; before December 2001 we found no sign of the collapse.

## Main trade-offs

| Choice | Gain | Cost |
|---|---|---|
| Sent mail only | Not changed by what people kept or deleted | Received mail is not used |
| Fixed periods, not a search for the best month | No cherry-picking of a change date | A change inside a period is blurred |
| Compare each person with themselves | Changes in the collection cannot fake a change | Nothing about people seen only before or after |
| Only people with >= 10 sent emails a month | Stable numbers | 18-33 people per comparison; Jul-Sep 2001 cannot be checked |
| No number about < 10 people | No single-out | Some "<10" or "hidden" cells |

## With real customer data we would change

- **Key in a key-management service**, with access control.
- **Code inside the customer's systems.** We receive only coded or aggregate output.
- **Noise on aggregates** (differential privacy), not only a "<10" rule.
- **Agents see only counts** and synthetic test mailboxes.
- Own review of legal basis and retention. The legal basis and retention rules were not assessed here.

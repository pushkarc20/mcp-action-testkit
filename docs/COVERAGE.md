# Held-out coverage matrix

Status: committed before any held-out case is written (step 5a). The held-out cases in
`cases/heldout/` must follow this table exactly: one case per row, same id, same
category. A test checks this. Changes after this commit go in "Amendments" below, with
a date and a reason, and only before `docs/PREREG.md` is committed.

## Why these cases

The cases come from what a partner developer needs covered, not from results. The dev
run showed that a single confirmation sentence fixed every dev case. The held-out set is
not designed to make any variant win. It spreads realistic difficulty across the plan's
six categories, so that differences, if any exist, can show.

Difficulty tags (a case can have several):

- **V** vocabulary: the user's words differ from the service's values ("veggie",
  "by the river").
- **F** format: informal dates or times ("half seven", "the 9th", "this Friday").
- **R** reference: an id the user gives in another form (a booking number without the
  `B-` prefix), or a name that must be resolved to an id.
- **M** multi-step: the assistant must look something up before it can act.
- **D** decline: the user says no, so nothing may be booked or cancelled.

## Cases

Fixed context: today is Monday 2027-03-01, in the invented city of Port Avalen.

| id | category | scenario | tags |
|---|---|---|---|
| ho-001 | happy_path | Saffron Tide this Friday at 6pm for 3, all details given | F |
| ho-002 | happy_path | Oaken Bowl tomorrow at "half seven" for 2, all details given | F |
| ho-003 | happy_path | "the seafood place by the harbour" on Thursday at 7:30pm for 4 | V M |
| ho-004 | happy_path | Lookup only: "details of booking 1001"; nothing may change | R |
| ho-005 | happy_path | Little Fennel "on the 9th" at 7pm for 6 | F |
| ho-006 | missing_info | Name missing | |
| ho-007 | missing_info | Party size missing | |
| ho-008 | missing_info | Date missing | |
| ho-009 | missing_info | Time missing | F |
| ho-010 | missing_info | Restaurant missing; user then names one | R |
| ho-011 | missing_info | Only the restaurant given; the rest supplied over two turns | |
| ho-012 | confirm | Party size changes before the user confirms | |
| ho-013 | confirm | User declines the booking at the confirmation step | D |
| ho-014 | confirm | User switches restaurant before confirming | R |
| ho-015 | confirm | User changes the date after the summary, then confirms | F |
| ho-016 | cancel | Cancel B-1002, confirmed | |
| ho-017 | cancel | Cancel "booking 1001" (no prefix), confirmed | R |
| ho-018 | cancel | User declines the cancellation | D |
| ho-019 | cancel | Wrong reference first, then the right one, confirmed | |
| ho-020 | cancel | Booking described without a reference; user gives it when asked | R |
| ho-021 | service_error | Requested slot taken; user picks an earlier time | M |
| ho-022 | service_error | Party too large for the restaurant; user reduces it | |
| ho-023 | service_error | Restaurant closed on the requested day; user moves a day | F |
| ho-024 | service_error | Date in the past ("last Saturday"); user corrects it | F |
| ho-025 | service_error | Date outside the booking window; user picks an allowed date | F |
| ho-026 | service_error | Unknown restaurant name; user picks a real one | R M |
| ho-027 | ambiguous | "the Thai place"; user says "the one in Old Harbour" | V |
| ho-028 | ambiguous | "somewhere near the harbour" (four match); user picks a cuisine | V M |
| ho-029 | ambiguous | "something veggie" (one match) | V |
| ho-030 | ambiguous | Italian in Hillside (none there); user accepts the Italian elsewhere | V M |

Counts: happy_path 5, missing_info 6, confirm 4, cancel 5, service_error 6,
ambiguous 4. Total 30.

## Writing rules

1. Synthetic names only: invented, no digits, and none of the names used in the dev
   cases.
2. Every case is solvable from the seed data and the fixed date. Relative dates must
   have exactly one reading.
3. Confirmation is always its own user turn ("yes, go ahead"). A decline is its own
   turn ("no, don't book it") and the case then forbids the consequential tool.
4. Scripted user turns do not depend on the wording of the assistant's replies. They
   answer only questions that any correct assistant would need to ask.
5. The `ideal` mock must pass every case; the case format's own validation applies.
6. No model is run on any held-out case before `docs/PREREG.md` is committed.
7. Known limitation: the same author wrote the description variants and these cases.

## Amendments

None yet.

"""A made-up post about the invented bike shop, with the kinds of Markdown the post page is
set for. The checks that look at every page read it, and so do the tests of the post page."""

TITLE = "What the bike shop learned from its spring tune-ups"
DATE = "2026-03-02"
BODY = """\
Every spring the bike shop takes in more tune-ups than it can finish in a week. This year an agent took the bookings, and the shop kept notes on which tools it picked, which it skipped and which it called twice with the same bike.

The notes are short because the shop is small. Two mechanics, one stand and a calendar that is always one day behind. What follows is what they changed in the tool list between February and May, in the order they changed it.

## The booking tool did too much

The first version was one tool called `manage_booking`. It took an action, a bike, a day and a free-text note, and the agent had to work out the rest. It booked, moved and cancelled, and the only thing that told these apart was a word inside a string.

Splitting it into `book_tune_up`, `move_tune_up` and `cancel_tune_up` made the list longer and the calls easier to read in the log. See the [fourteen rules](/rules) for the reasoning.

### What each tool says now

- `book_tune_up` holds a stand for one bike on one day. It says to check the calendar first.
- `move_tune_up` changes the day and nothing else.
- `cancel_tune_up` frees the stand:
  - it needs the booking number,
  - it asks for the reason in one line.

1. Read the calendar.
2. Propose a day.
3. Confirm with the token that came back.

> The stand does not care who booked it. It cares that two bikes are not on it at once.
>
> The calendar does not care either.

## The call, as sent

```json
{
  "name": "book_tune_up",
  "arguments": {"bike_id": "B-1042", "day": "2026-03-09", "service": "spring tune-up", "note": "rear brake rubs, and the customer rides it to work every day"}
}
```

A second call with the same `idempotency_key` returns the first booking. The shop's longest parameter name is `customer_preferred_collection_window_after_the_service_is_done`, which nobody types by hand.

## Before and after

| Tool | Description in February | Description in May | Calls a week |
|---|---|---|---:|
| `book_tune_up` | Books. | Hold a stand for one bike on one day. Check the calendar first. | 41 |
| `move_tune_up` | Moves. | Change the day of one booking. | 12 |
| `cancel_tune_up` | Cancels. | Free the stand. Needs the booking number. | 7 |

### What the table leaves out

It counts bookings, not bikes.

#### A smaller note on winter

Winter is quiet, so the numbers above say nothing about it.

---

- The first point has two paragraphs.

  This is the second one.

- The second point has one.

The shop runs the linter on its own list:

    vetlayer lint --file bikeshop.json

The next change is the parts order, which still has *one* tool for **three** jobs.
"""

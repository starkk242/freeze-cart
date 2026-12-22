# Design

## One app, two modules

Stock, snapshot and payment must change together, so they share one database transaction;
separate services would need sagas to get that back. `shop` and `returns` do not import each
other, so the model could be split out first if its load or its team required it. A release
runs migrations once, then replaces app containers one by one. There is no authentication,
so the API must stay private, and `EXPIRE_ENDPOINT=0` removes the endpoint that trusts the
caller's clock.

## The provider's webhook

A new view, `POST /api/webhooks/payments/`, would check the provider's signature over the
raw body and then call `complete_payment(attempt_id)`. The id is our `PaymentAttempt.id`,
stored in the provider's metadata when the charge is created. It is not the cart id: a
cart can have several attempts over time. Redelivered events are harmless, because a
replay returns the same order. If the customer has paid but the answer is `hold_expired`,
the view must trigger a refund and an alert, not a retry.

## Why two completions write one order

`complete_payment` is one transaction that starts with `select_for_update` on the attempt.
The second caller waits for the first to commit, then reads `completed` and returns the
existing order. Expiry locks the same row, so a hold is completed or expired, never both.
This is enough because every status change takes this lock, and the order commits together
with the status. The unique attempt id on `Order` is the backstop: without the lock, the
concurrency test fails on that constraint instead of writing a second order.

`begin_payment` locks the cart, then the products in sku order, which avoids deadlocks.
Behind it are a partial unique index (one pending attempt per cart) and `CHECK (stock >= 0)`.

## Monitoring the model

From `PredictionLog`, per version and day, I would compare each feature's distribution with
the training data (PSI), and watch the mean `probability` and the volume. `prior_orders`
only grows as customers age, so it will drift first.

Returns arrive weeks later, so "not returned" means nothing on a young order. I would score
only orders older than the return window (say 30 days), grouped by order week: AUC, and
predicted against actual return rate. **Gap:** the specified request has no order id, so
the log cannot be joined to returns reliably. I would add one before production.

## Retraining and the AUC gate

Retrain monthly on orders past the return window, and sooner on drift. The job runs
`train_return_model`; its non-zero exit raises the alert. To roll back, run
`activate_model` with an older version. The gate stops a model that ranks no better than chance, for example after
a broken feature. It does not protect against:

- **Noise:** the holdout is 23 rows with 7 returns, so the AUC of 0.67 has a standard error
  near 0.13. Accuracy (0.65) is below always guessing "not returned" (0.70).
- **A worse model than the active one:** the bar is fixed. Compare both on one recent holdout.
- **Bad calibration, or change over time:** AUC ignores the first, and a random split hides
  the second. A split by date would be more honest.

## At 100× the volume

- **Payments:** carts do not block each other, but buyers of one popular sku queue on its
  product row. I would then split stock over several rows. Holds already expire in batches of
  500, so a large sweep does not block buyers.
- **Import:** memory is flat (about 150 MB at both 100k and 1M rows) because ids already seen
  sit in a temporary table. For speed: `COPY` to a staging table, checks in SQL, partitions
  by month. Training loads every row, so it would need a sample or a recent window.
- **Serving:** a prediction is two indexed reads and one insert. I would batch the inserts,
  partition the log by month, and keep artifacts in storage all servers share.

## Indexes

| Index | Why |
|---|---|
| `HistoricalOrder (order_id)` unique | repeatable import through `ON CONFLICT` |
| `HistoricalOrder (email, created_at)` | counts `prior_orders` with an index-only scan |
| `PaymentAttempt (cart) WHERE pending` unique | finds the pending attempt, allows only one |
| `PaymentAttempt (hold_expires_at) WHERE pending` | the expiry sweep |
| `Order (attempt)` unique | one order per attempt, and the replay lookup |
| `CartLine (cart, sku)` unique | the upsert, and loading a cart |
| `ModelVersion (is_active) WHERE active` unique | at most one active version |

Nothing filters history by sku, channel or returned, so indexes there would only slow the import.

# Design

Stock, snapshot and payment change together, so they share one app and one transaction.
`shop` and `returns` do not import each other; the model could be split out first.

## The provider's webhook

A new view would check the provider's signature over the raw body, then call
`complete_payment` with our `PaymentAttempt.id`, stored in the charge's metadata. Not the
cart id: a cart can have several attempts. Redelivery is harmless, since a replay returns
the same order. `hold_expired` after a charge must trigger a refund and an alert.

## Why two completions write one order

`complete_payment` is one transaction that starts with `select_for_update` on the attempt.
The second caller waits, then reads `completed` and returns the same order. Expiry locks the
same row, so a hold is completed or expired, never both. That is enough because every status
change takes this lock and commits together with the order. The unique attempt id on `Order`
is the backstop if code ever skips the lock. `begin_payment` locks the cart, then products
in sku order, which avoids deadlocks.

## Monitoring

From `PredictionLog`, per version and day: feature distributions against the training data
(PSI), mean `probability`, and volume. Returns arrive weeks later, so I would score only
orders older than the return window (say 30 days), by order week: AUC, and predicted against
actual return rate. The log has no order id, because the specified request has none; I would
add one, or labels cannot be joined.

## Retraining and the AUC gate

Retrain monthly on orders past the return window, sooner on drift; `activate_model` rolls
back. The gate stops a model that ranks no better than chance. It does not catch:

- **Noise:** 23 holdout rows with 7 returns give the AUC of 0.67 a standard error near 0.13.
  Accuracy (0.65) is below always guessing "not returned" (0.70).
- **A model worse than the active one,** bad calibration, or change over time, which a random
  split hides.

## At 100× the volume

- **Payments:** buyers of one popular sku queue on its product row; split its stock over
  several rows. Holds already expire in batches.
- **Import:** memory is flat to 1M rows, the most I measured, as seen ids sit in a temporary
  table. Next: `COPY` to staging, checks in SQL, monthly partitions. Training must sample.
- **Serving:** batch the log inserts, partition the log, share artifact storage.

## Known weak spots

- **`prior_orders` goes stale.** It counts imported history only, and new orders have no
  email. Orders need one before the model can be trusted on live traffic.
- **A paid cart can be paid again.** Completing leaves the cart open, so a later begin takes a
  new hold. The brief allows it; I would close the cart on completion.
- **Begin can return a hold past its time,** as the brief says to return any pending attempt.
  The sweeper may expire it mid-payment. I would expire it and start a new one.

## Indexes

| Index | Why |
|---|---|
| `HistoricalOrder (order_id)` unique | repeatable import |
| `HistoricalOrder (email, created_at)` | counts `prior_orders` from the index alone |
| `PaymentAttempt (cart) WHERE pending` unique | one pending attempt per cart |
| `PaymentAttempt (hold_expires_at) WHERE pending` | the expiry sweep |
| `Order (attempt)` unique | one order per attempt, and replay |
| `CartLine (cart, sku)` unique | the upsert, and loading a cart |
| `ModelVersion (is_active) WHERE active` unique | one active version |

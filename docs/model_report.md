# Directional model baseline

The classifier estimates whether the next adjusted daily close rises. Its only feature is the five-session return available at the current close. Training learns a median momentum cutoff and the majority class in each of the resulting two groups.

The last 20% of labeled observations form the holdout. A training row is eligible only when its target date precedes the first holdout feature date. The comparison predictor always returns the training set's majority class. Both predictors are scored on the same holdout with directional accuracy. Symbols with fewer than 100 labels or a single training class return an explicit unavailable status.

Validation is exposed at `GET /api/stocks/{symbol}/model` and in the dashboard history panel. It is evaluated on demand against the local CSV. The model does not change technical rankings. Adjacent rows share market observations, and corporate-action-adjusted history can be revised by the provider. The holdout score is a historical diagnostic.

The API also returns a next-session direction for the latest cached close. This separate fit uses all labels observed through that close. The estimate is for the session after the reported cache date, which may already have passed.

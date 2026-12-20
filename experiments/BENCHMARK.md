# Next-session direction benchmark

Run from the repository root with Python 3.13 in PowerShell.

```powershell
py -3.13 -m venv .venv-benchmark
.\.venv-benchmark\Scripts\python.exe -m pip install -r experiments/requirements-benchmark.txt
.\.venv-benchmark\Scripts\python.exe -m experiments.download_research
.\.venv-benchmark\Scripts\python.exe -m experiments.benchmark --forecast
.\.venv-benchmark\Scripts\python.exe -m pytest experiments/test_benchmark.py
```

The download refreshes a rolling ten-year adjusted Yahoo Finance cache inside the ignored environment. Removing the environment removes that cache. Pass a directory of adjusted CSV files to the benchmark to use another snapshot. Omit --forecast to evaluate only.

Each prediction uses completed daily bars through the forecast date, including an equal-weight basket of available stocks. A positive next-session close change counts as up. The first half initializes training. Three expanding validation windows select by accuracy before scoring the last fifth. The ensemble averages the three up probabilities. The optional forecast refits on all labeled rows.

The December 21 rerun used the December 20 snapshot. Rows are sorted by date and symbol before training. The expanded forest uses market breadth, relative returns, volatility-adjusted moves and weekday alongside the original features. The blend averages its probabilities with the expanded boosted model.

The expanded forest won validation (52.414% across 14,460 predictions). Across 9,700 predictions from January 2, 2025 through the December 18, 2026 target, it scored 51.856% versus 51.979% for the original forest and 49.588% for the app classifier trained on the same extended history. Two runs reproduced these results. Earlier runs used a different order within dates, which affected tree sampling.

Resampling calendar weeks with replacement 5,000 times gives approximate 95% intervals for the expanded forest's accuracy difference of -0.96 to +0.69 percentage points versus the original forest and +0.52 to +4.01 versus the app classifier. This keeps same-week observations together but ignores dependence between weeks and model selection. The comparison period has been examined before. Use new dates for independent confirmation.

These stocks share market movements. The sample uses a fixed present-day universe and overlaps previously examined dates. Results are exploratory and do not estimate trading returns. The application and demo continue using the original model.

## Timing experiment

After downloading the Indian data, run the following from the same environment.

```powershell
.\.venv-benchmark\Scripts\python.exe -m experiments.download_etfs
.\.venv-benchmark\Scripts\python.exe -m experiments.timing
.\.venv-benchmark\Scripts\python.exe -m experiments.timing --session 2026-12-21
```

Replace the example date with the next scheduled Indian session. Check the printed cache dates against the exchange calendars. The command assumes completed US bars are available before the Indian open and does not verify exchange holidays. Refresh both caches before use. Use the last command only after the US session closes.

The pre-open model adds returns on INDA, SPY, QQQ and EPI between the last US closes strictly before the previous and next Indian session dates. The target remains the change between Indian closes, including the opening gap. This measures direction and cannot measure the return available after entering at the open.

On the same 9,700 historical cases, accuracy was 54.03% before the open and 51.86% at the previous close for the expanded forest. The pre-open command skips scores whose distance from 0.5 falls below the 75th percentile of earlier validation distances. That rule covered 2,201 cases (22.69%) at 58.97% accuracy, with a weekly bootstrap interval of 54.49% to 63.46%. Several cutoffs were examined. Verify on future sessions before relying on these estimates.
Run python -m experiments.timing --export to regenerate ml_engine/preopen.json. The exporter compares 500 scores with scikit-learn. The public demo uses synthetic stocks and zero ETF returns with these coefficients.

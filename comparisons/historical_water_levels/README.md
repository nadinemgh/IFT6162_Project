# Comparing simulator water levels with historical data

The gauge figure compares the third-party simulator with real water levels for every quarter-month of 2017 and 2019. It delivers the operators’ exact Lake Ontario releases, uses the simulator’s full historical inflow into Lake St. Louis from outside Lake Ontario, and uses each quarter-month’s Pointe-Claire roughness. The Lake Ontario balance starts at the measured January 1 level in each year. The lower panels show simulated minus measured level. [Open the gauge comparison](figures/simulated_vs_real_water_levels.png) · [Replay inputs and checksums](native_gauge_replay/manifest.json)

| Mean absolute difference over the full year | 2017 | 2019 |
|---|---:|---:|
| Lake Ontario, end of quarter-month | 1.90 cm | 0.79 cm |
| Pointe-Claire, quarter-month mean | 1.47 cm | 0.24 cm |

These values measure a historical reconstruction. During April–June the mean absolute difference at Pointe-Claire was 0.26 cm in 2017 and 0.28 cm in 2019. The earlier reconstruction with the project’s Ottawa model had full-year errors of 20.45 cm and 21.94 cm. Changing only the non–Lake Ontario inflow in that earlier replay reduced the errors to 3.22 cm and 2.21 cm. [Earlier Ottawa-model figure](diagnostics/coupled_ottawa_vs_real_water_levels.png) · [One-input comparison](diagnostics/pointe_claire_inflow_check.json)

## The 20-year policy comparison

In the policy figures the Plan 2014 baseline, forecast-based MPC, Stackelberg MPC and the operators’ recorded release requests go through the same coupled Lake Ontario–Ottawa model. Its ice and minimum-head rules apply to all four. The simulator delivered 931 of the 960 real requests in full. Ice reduced 28 and the minimum-head rule reduced one. The stage penalties are soft in this benchmark. [Release adjustments](diagnostics/real_release_adjustments.png) · [Benchmark settings](../../final_plots/README.md)

| Benchmark | Flood years |
|---|---|
| [Benchmark aggregate](figures/benchmark_aggregate.png) | [2017 spring replay](figures/spring_flood_replay_2017.png) |
| [Operating cost and components](figures/cost.png) | [2019 spring replay](figures/spring_flood_replay_2019.png) |
| [Annual scores by policy](figures/annual_scores.csv) | [Real and modeled releases](figures/lake_ontario_release_comparison.png) |

The gallery also contains the annual and quarter-month coastal, boating and hydropower figures. The sensitivity table includes scores for exact historical releases, for releases subject to the common limits, and for releases scored with gauge levels. [All 19 figures](figures/) · [Cohort means](diagnostics/cohort_means.csv) · [Figure and input hashes](figures/figure_manifest.json)

## Reproducing the figures

The model is the team’s `d61fb105` revision. Its pinned Lake Ontario–St. Lawrence River simulator is `8b8de9e8`. The gauge replay calls the upstream simulation and checks both the delivered release and the native stage calculation. It uses pandas 2.3.3. The plots use the project’s study environment. The raw gauge records, simulator forcing, policy trajectories and training checkpoints live in the local study archive. The full paired water-level CSV named in the figure manifest is written beside the regenerated gauge figure. [Gauge replay](reproduction/replay_native_gauges.py) · [Figure generator](reproduction/plot_shared_limits.py)

Run the following from this branch’s worktree root in Daniel’s project workspace. Each input path can also be supplied to the Python launcher on another machine.

```powershell
$tool = 'comparisons/historical_water_levels/reproduction/run.py'
$work = '../../work'
$nativePython = '../../.venv/Scripts/python.exe'
$studyPython = "$work/website-first-pass/replay/study/.venv/Scripts/python.exe"
$archive = "$work/runs/real-releases-on-main-2026-12-01"
$out = "$work/runs/historical-water-levels-local"
$inputs = @(
    '--history', "$work/runs/observed-operating-cost-2026-11-30/observed_quarter_months.csv",
    '--simulator', '../IFT6162_Project-cost-contributions/external/loslr_regulation_optimization',
    '--carillon', "$work/data/carillon-storage-2026-11-30/board-monthly.html",
    '--reference-run', "$work/runs/carillon-benchmark-2026-11-30"
)

& $nativePython -B $tool --run-dir $out @inputs native-gauges
& $studyPython -B $tool --run-dir $out @inputs figures --gauges-only
& $studyPython -B $tool --run-dir $archive @inputs figures --output "$out/figures"
```

The first two commands reproduce the gauge figure independently of all policy trajectories. The last one renders the 19-figure gallery from the verified 20-year archive. To repeat the inflow diagnostic, use `check-inflows --output` with a fresh output directory and the same archive. The `exact-flow-figures` and `sensitivity-figures` tasks reproduce the earlier galleries from that archive. [Sensitivity figure hashes](diagnostics/sensitivity_checksums.json)

To rebuild the policy data in a fresh directory, start with the two `study` calls below. The original five checkpoints are required to reproduce the benchmark input hashes. Then run the historical-release replay, score the trajectories and render the gallery.

```powershell
$training = "$work/runs/carillon-benchmark-2026-11-30/training"
& $studyPython -B $tool --run-dir $out @inputs study --mode development --event-only --recovery peak_protected --training-root $training --output "$out/evaluation/events"
& $studyPython -B $tool --run-dir $out @inputs study --mode reserved --recovery peak_protected --training-root $training --output "$out/evaluation/reserved"
& $studyPython -B $tool --run-dir $out @inputs real-releases
& $studyPython -B $tool --run-dir $out @inputs real-releases --folder shared_limits_check
& $studyPython -B $tool --run-dir $out @inputs summarize
& $studyPython -B $tool --run-dir $out @inputs figures
```

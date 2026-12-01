# Lake Ontario releases under physical limits

The 16 benchmark figures and the supplementary flood-year release comparison show the Plan 2014 baseline and the two MPCs on the same 2001–2020 annual starts. Figures with a matching record also show real operations. The website’s interactive replays and scorecard include PPO. Both MPCs test 81 adjustments to the next Lake Ontario release, from −4,000 to +4,000 m³/s around the current Plan 2014 request in 100 m³/s steps. At Lake St. Louis, the replay adds the Lake Ontario release, 45% of the previous quarter-month’s modeled Ottawa outlet release and 4.5% of the simulator’s non-Ontario inflow.

The benchmark uses the native simulator’s `onlyPhysicalLimits` option. It enforces ice stability and a 22.5 m minimum head at the dam, with the simulator’s rounding and tolerance. The 12,000 m³/s combined-flow ceiling and the Plan 2014 F-limit are switched off. Both shoreline targets still contribute to the operating cost when water rises above them. The controlled Ottawa reservoir retains its storage, outlet and routing constraints. [Native limit equations](https://github.com/ksemmendinger/loslr_regulation_optimization/blob/8b8de9e89487552f8590f4d42d87484e5edc6872/functions/limits/onlyPhysicalLimits.py)

The Plan 2014 baseline follows the rule-curve release request under the same physical limits as the MPCs and PPO. All four share the annual Lake Ontario starting states and the same Carillon storage initialization. Decisions use the issued forecast. At execution, the simulator may reduce the first announced release if the realized water supply makes it physically infeasible. The replay logs the announcement, delivers the physically allowed flow to the confluence and uses the delivered flow in both water balance and cost. [Execution code](../src/reservoir_control/experiments/fixed_schedule_replay.py)

| Measure | Annual totals | Quarter-months alongside reservoir releases |
| --- | --- | --- |
| Operating cost | [Cost and contributions in the flood years](cost.png) | [Operating reward](macro_operating_reward.png) |
| Lake Ontario coastal impacts | [Annual](upstream_coastal.png) | [Quarter-months](macro_upstream_coastal.png) |
| Downstream coastal impacts | [Annual](downstream_coastal.png) | [Quarter-months](macro_downstream_coastal.png) |
| Hydropower value | [Annual](hydropower_value.png) | [Quarter-months](macro_hydropower_value.png) |
| Recreational boating cost | [Annual](recreational_boating.png) | [Quarter-months](macro_recreational_boating.png) |

- The annual operating cost figure compares the three simulated policies, real operations and Vincent’s earlier baseline with the 12,000 m³/s ceiling and Plan 2014 rules. The lower panels show the contribution of each term in the flood years. The benchmark aggregate also includes the cost of real operations. The quarter-month operating reward is the negative of that quarter-month’s cost.
- The [benchmark aggregate](benchmark_aggregate.png) and [Stackelberg scorecard](ontario_stackelberg_aggregate_performance.png) compare cohort means with the physical-only Plan 2014 baseline. The [2017 spring](spring_flood_replay_2017.png) and [2019 spring](spring_flood_replay_2019.png) show real and simulated Lake Ontario releases and water levels at both shorelines. The model pools the 13 principal reservoirs and tracks the volume stored.
- [Completion](hard_limit_completion.png) counts completed annual replays. [Flood target exceedance](flood_case_headroom.png) measures the greatest realized difference between each water level and its own target. These files replace Vincent’s hard-stage feasibility and hypothetical earlier-release figures for this soft-target experiment.

We score real operations from the real Lake Ontario release and the water levels recorded on Lake Ontario and at Pointe-Claire, using all 48 quarter-months and the same weights as the simulations. The Lake Ontario discharge series comes from USGS at Cornwall through September 2019 and from the International Lake Ontario–St. Lawrence River Board’s outflow log thereafter. The real water level series has full Pointe-Claire gauge coverage in both flood years. Across 2001–2020, 18 quarter-months average the available days because 24 daily observations are missing. Buildings, boating and hydropower are simulator estimates. Real operations and simulated policies have different annual starting states and Ottawa inflows.

Sources for real releases and water levels include the Canadian Hydrographic Service, NOAA, Water Survey of Canada, the binational Coordinating Committee on Great Lakes Basic Hydraulic and Hydrologic Data, USGS and the International Lake Ontario–St. Lawrence River Board. [Pointe-Claire gauge archive](https://www.meds-sdmm.dfo-mpo.gc.ca/isdm-gdsi/twl-mne/inventory-inventaire/sd-ds-eng.asp?no=15330&region=LAU&user=isdm-gdsi) · [Lake Ontario monthly levels](https://zenodo.org/records/21908292) · [Cornwall discharge](https://waterdata.usgs.gov/monitoring-location/04264331/) · [2019 Board outflows](https://www.ijc.org/sites/default/files/2020-01/FlowChanges2019.pdf) · [2020 Board outflows](https://www.ijc.org/sites/default/files/2021-02/FlowChanges2020.pdf)

## What operators actually released in the flood years

The [release comparison](lake_ontario_release_comparison.png) shows the official Plan 2014 prescription and the real weekly mean release in the top row. The three rows below compare the Plan 2014 baseline, forecast-based MPC and Stackelberg MPC with the real quarter-month release. Each panel reports the mean absolute difference between its two lines. The benchmark cost scores water levels and release changes. The gap in this figure measures agreement with the operators’ releases.

The [weekly data](plot_inputs/board_weekly_outflows.csv) contain the 51 complete Plan 2014 reporting weeks ending in 2017 and all 52 reporting weeks ending in 2019. Plan 2014 took effect on 7 January 2017. For January through August 2017, Board report 128 lists actual flow and the signed weekly deviation. Subtracting the deviation from actual flow gives the prescribed flow after operating adjustments. The other reports list both flows directly. The overlapping reporting weeks agree. [Report 128, table 4a](https://www.ijc.org/sites/default/files/2018-10/LOSLRB-Final_128_ILOSLRB_Oct2017.pdf#page=20) · [Report 129, table 3a](https://ijc.org/sites/default/files/2018-11/ILOSLRB-Semi-Annual_Progress_Report-2018-02-28.pdf#page=18) · [Report 131, table 3a](https://ijc.org/sites/default/files/2019-09/ILOSLRB-SAR_131_Final_signed.pdf#page=17) · [Report 132, table 3a](https://ijc.org/sites/default/files/LOSLRB-SAR_132_Final_11OCT.pdf#page=20) · [Report 133, table 2a](https://ijc.org/sites/default/files/ILOSLRB-SAR_133_Final.pdf#page=17)

## Reproduce the physical-only figures

Use a project environment with the Ontario dependency group and the pinned upstream simulator checkout. Set `CARILLON_MONTHLY_HTML` to a local copy of the Board’s monthly table. From the repository root, replace `RUN` with a fresh local output directory and `HISTORY.csv` with the verified `observed_quarter_months.csv`. Execute the training command for each of seeds 123, 124, 125, 126 and 127, changing both the seed and its destination. Each endpoint contains 16,384 training decisions from the available Carillon years, 1969–1980.

```sh
python -m reservoir_control.experiments.final_coupled_study --mode train --seed 123 --output RUN/training/seed_123
python -m reservoir_control.experiments.final_coupled_study --mode development --event-only --recovery peak_protected --training-root RUN/training --output RUN/evaluation/events
python -m reservoir_control.experiments.final_coupled_study --mode reserved --recovery peak_protected --training-root RUN/training --output RUN/evaluation/reserved
python final_plots/reproduction/physical_plots.py --results RUN/evaluation --historical HISTORY.csv --output final_plots
```

The renderer checks the actual operating configuration, every executed cost component, both water balances, and all five PPO seeds. It records hashes for the input tables, 16 benchmark figures and flood-year release comparison in the [figure manifest](physical_limits_manifest.json). Run directories, PPO weights and the gauge series are stored separately.

### Carillon storage and flow

The [Board’s 13-reservoir capacity table](https://www.ottawariver.ca/about-us/what-we-do/the-ottawa-river-basin-and-its-reservoirs/) sums to 12.515 billion m³. January storage is 7.7 billion m³ in 2017, 8.8 billion in 2019 and 8 billion otherwise. The monthly storage target follows rounded readings from the historical median curve. The 1 billion m³ minimum is a study assumption. [2017, Figure 5A](https://www.ottawariver.ca/wp-content/uploads/2019/02/2017-Spring-Flood-Summary.pdf#page=10) · [2019 and median storage, slide 12](https://www.ottawariver.ca/wp-content/uploads/2025/09/2024-Water-Management-Ottawa-River-website.pdf#page=12)

Pass a private local copy of the [Board’s monthly Carillon table](https://www.ottawariver.ca/information/historical-data-summaries-water-levels-and-flows/ottawa-river-at-carillon/) with `--carillon-monthly` or set `CARILLON_MONTHLY_HTML` to its path. Each quarter-month uses that month’s recorded outlet flow as reservoir inflow at execution. The forecast and release reference average earlier years for that calendar month. The prior December’s measured mean initializes the outlet and water in transit. Records start in 1964. PPO trains on 1969–1980 after five years of forecast history. The 1963–2021 median storage curve and the 2019 observed outlet peak are retrospective study parameters.

The 9,217 m³/s ceiling is the largest daily mean total discharge in the 2019 Carillon row. The model spills enough to stay at maximum storage or retains enough water to stay above minimum storage. The total release, including any spill, enters the routing queue. The observed discharge record gives no turbine/spillway split. [Carillon powerhouse and spillway](https://www.hydroquebec.com/facility-tours/tours-general-public/carillon-laurentides.html)

### Non-Ontario inflows

Every policy uses 4.5% of the issued `slonFlow_QM1..4` forecasts for background inflow and repeats the fourth forecast for Ottawa’s fifth lead. Execution uses 4.5% of the archived `stlouisontOut`. Two annual water budgets put the Châteauguay and Saint-Louis rivers at about 4.1–4.3% of the listed tributary inflow to the lake. Applying 4.5% to the simulator series is an approximation. The full modeled Ottawa release leaves storage, and 45% reaches the lake one quarter-month later. The Carillon proxy already includes runoff that bypasses some upstream reservoirs. [Tributary water budget, Table 1](https://publications.gc.ca/collections/collection_2020/eccc/en40/En40-429-1992-fra.pdf#page=28) · [Annual flows, Table 2.1](https://publications.gc.ca/collections/collection_2024/eccc/en154/En154-244-1992-1-fra.pdf#page=21) · [Environment Canada’s Ottawa flow split, section 3.1.1](https://publications.gc.ca/collections/collection_2016/eccc/En40-216-57-1998-eng.pdf#page=30)

Holding the real Lake Ontario releases fixed, the Carillon model gives April–June Pointe-Claire peaks of 22.63 m in 2017 and 22.66 m in 2019. The gauge recorded 22.50 m and 22.52 m. Using the simulator’s full archived non-Ontario inflow gives 22.50 m and 22.51 m. These peaks use quarter-month means. The timing and magnitude of modeled Ottawa flow affect the comparison with real water levels. [Operating cost figure](cost.png)

## Reproduce Vincent’s original figures

The two earlier 12,000 m³/s diagnostics and their generator are archived at investigation revision `6833f0c`. [Inflow versus outflow](https://github.com/vdandenault/IFT6162_Project/blob/6833f0c0c979d44107f23e1e134de8a27efea65d/final_plots/lake_ontario_inflow_vs_outflow.png) · [Release limits](https://github.com/vdandenault/IFT6162_Project/blob/6833f0c0c979d44107f23e1e134de8a27efea65d/final_plots/lake_ontario_release_limits.png) · [Diagnostic script](https://github.com/vdandenault/IFT6162_Project/blob/6833f0c0c979d44107f23e1e134de8a27efea65d/src/reservoir_control/experiments/lake_ontario_flooding.py)

Use a separate output directory to regenerate Vincent’s original 16 figures from his archived simulations.

```sh
uv run --locked python final_plots/reproduction/regenerate.py --output /tmp/ift6162_figures
```

- [Ottawa frozen history](ottawa_frozen_history_v1/) contains the full 20-year hard-limit comparison, trajectories, decisions, and study plan.
- [Flood-case early release](flood_case_early_release_v2/) contains the 2017 and 2019 replay results and headroom diagnostics.
- [Additional figure inputs](plot_inputs/) contains the plotting columns from the four-controller benchmark and the aggregate values for the original Stackelberg scorecard. The benchmark CSVs keep all five PPO seeds.

The two run folders are copies of the original outputs under `results/loslr/`. The plotting code reads the copies here. Regenerating the figures requires the project’s Python dependencies and the files in this folder.

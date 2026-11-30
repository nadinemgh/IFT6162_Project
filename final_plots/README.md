# Lake Ontario releases under physical limits

The 16 PNGs in this folder compare Vincent’s four release policies on the same 2001–2020 annual starts. The benchmark uses the native simulator’s `onlyPhysicalLimits` option. It enforces ice stability and a 22.5 m minimum head at the dam, with the simulator’s rounding and tolerance. The 12,000 m³/s combined-flow ceiling and the Plan 2014 F-limit are switched off. Both shoreline targets still contribute to the operating cost when water rises above them. The controlled Ottawa reservoir retains its storage, outlet and routing constraints. [Native limit equations](https://github.com/ksemmendinger/loslr_regulation_optimization/blob/8b8de9e89487552f8590f4d42d87484e5edc6872/functions/limits/onlyPhysicalLimits.py)

The Plan 2014 baseline follows the rule-curve release request under the same physical limits as the MPCs and PPO. All four use Vincent’s original annual starting states. Decisions use the issued forecast. At execution, the simulator may reduce the first announced release if the realized water supply makes it physically infeasible. The replay logs the announcement, delivers the physically allowed flow to the confluence and uses the delivered flow in both water balance and cost. [Execution code](../src/reservoir_control/experiments/fixed_schedule_replay.py)

- [Operating cost](cost.png) shows annual scores, including Vincent’s original baseline with the 12,000 m³/s ceiling and Plan 2014 rules. The lower panels show the contribution of each cost term in the two flood years. Lower scores are better.
- [Benchmark aggregate](benchmark_aggregate.png) compares cohort means with the physical-only Plan 2014 baseline. [2017 spring](spring_flood_replay_2017.png) and [2019 spring](spring_flood_replay_2019.png) show observed and simulated Lake Ontario releases and levels and Pointe-Claire levels. One regulated Ottawa reservoir represents a synthetic part of the river.
- [Completion](hard_limit_completion.png) counts completed annual replays. [Flood target exceedance](flood_case_headroom.png) measures the greatest realized difference between each water level and its own target. These files replace Vincent’s hard-stage feasibility and hypothetical earlier-release figures for this soft-target experiment.

Historical operations are scored from observed Lake Ontario and Pointe-Claire water levels and recorded Lake Ontario discharges, using all 48 quarter-months and the same weights as the simulations. The Lake Ontario discharge series comes from USGS at Cornwall through September 2019 and from the International Lake Ontario–St. Lawrence River Board’s outflow log thereafter. The historical series has full Pointe-Claire gauge coverage in both flood years. Across 2001–2020, 18 quarter-months average the available days because 24 daily observations are missing. Buildings, boating and hydropower are simulator estimates. Historical and modeled operations have different annual starting states and Ottawa inflows.

The historical figures credit the Canadian Hydrographic Service, NOAA, Water Survey of Canada, the binational Coordinating Committee on Great Lakes Basic Hydraulic and Hydrologic Data, USGS and the International Lake Ontario–St. Lawrence River Board. [Pointe-Claire gauge archive](https://www.meds-sdmm.dfo-mpo.gc.ca/isdm-gdsi/twl-mne/inventory-inventaire/sd-ds-eng.asp?no=15330&region=LAU&user=isdm-gdsi) · [Lake Ontario monthly levels](https://zenodo.org/records/21908292) · [Cornwall discharge](https://waterdata.usgs.gov/monitoring-location/04264331/) · [2019 Board outflows](https://www.ijc.org/sites/default/files/2020-01/FlowChanges2019.pdf) · [2020 Board outflows](https://www.ijc.org/sites/default/files/2021-02/FlowChanges2020.pdf)

## Reproduce the physical-only figures

Use a project environment with the Ontario dependency group and the pinned upstream simulator checkout. From the repository root, replace `RUN` with a local output directory and `HISTORY.csv` with the verified `observed_quarter_months.csv`. The study requires fresh output directories. Execute the training command for each of seeds 123, 124, 125, 126 and 127, changing both the seed and its destination. Each endpoint contains 16,384 training decisions from 1901–1980.

```sh
python -m reservoir_control.experiments.final_coupled_study --mode train --seed 123 --output RUN/training/seed_123
python -m reservoir_control.experiments.final_coupled_study --mode development --event-only --recovery peak_protected --training-root RUN/training --output RUN/evaluation/events
python -m reservoir_control.experiments.final_coupled_study --mode reserved --recovery peak_protected --training-root RUN/training --output RUN/evaluation/reserved
python final_plots/reproduction/physical_plots.py --results RUN/evaluation --historical HISTORY.csv --output final_plots
```

The renderer checks the actual operating configuration, every executed cost component, both water balances, and all five PPO seeds. It writes the identities of the input tables and all 16 outputs to the [figure manifest](physical_limits_manifest.json). Run directories, PPO weights and the gauge series are stored separately.

## Reproduce Vincent’s original figures

The investigation branch also retains two earlier diagnostics of the 12,000 m³/s ceiling and Bv7 operating rules. Their generator selects those original settings explicitly. [Inflow versus outflow](lake_ontario_inflow_vs_outflow.png) · [Release limits](lake_ontario_release_limits.png) · [Diagnostic script](../src/reservoir_control/experiments/lake_ontario_flooding.py)

Use a separate output directory to regenerate Vincent’s original 16 figures from his archived simulations.

```sh
uv run --locked python final_plots/reproduction/regenerate.py --output /tmp/ift6162_figures
```

- [Ottawa frozen history](ottawa_frozen_history_v1/) contains the full 20-year hard-limit comparison, trajectories, decisions, and study plan.
- [Flood-case early release](flood_case_early_release_v2/) contains the 2017 and 2019 replay results and headroom diagnostics.
- [Additional figure inputs](plot_inputs/) contains the plotting columns from the four-controller benchmark and the aggregate values for the original Stackelberg scorecard. The benchmark CSVs keep all five PPO seeds.

The two run folders are copies of the original outputs under `results/loslr/`. The plotting code reads the copies here. Regenerating the figures requires the project’s Python dependencies and the files in this folder.

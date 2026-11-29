# Lake Ontario–Ottawa results summary

## Did Stackelberg improve on Plan 2014?

**Yes on operating cost in the shared benchmark, with mixed flood results.** Stackelberg averaged **2.1% lower operating cost** than filtered Plan 2014 across 20 historical years and **1.0% lower** across the original 18 evaluation years. Mean Ontario shoreline exposure rose slightly in both groups. In the 2017 and 2019 flood cases taken together, cost fell **3.1%** and Ontario exposure fell **1.4%**. Modeled Lake St. Louis exposure was zero for both controllers throughout the shared benchmark.

External-ranked MPC achieved the same releases and results in that benchmark, so the cost improvement over Plan 2014 was shared by both MPCs.

## When did Stackelberg beat External-ranked MPC?

Stackelberg can help when Ottawa responds differently to different Ontario release schedules and that response changes **which schedule is feasible or ranks first**. For example, the timing of Ottawa arrivals can make an Ontario release feasible under the Lake St. Louis flood limit. When the Ottawa response leaves the feasible options and their ranking unchanged, both planners choose the same release, as they did in the shared benchmark.

**What a stop means.** At the next decision, the planner found no Ontario release that had a feasible continuation in all five forecast scenarios under the native release rules and hard flood limits. The simulation ended before issuing a release for that period. A **stop at decision 13** therefore means **12 of 48 quarter-months were completed**. A stop records a planning failure. Reported flood exposure covers the periods actually simulated, and the stopped run has no full-year cost.

- **More completed years under the final hard limits.** Stackelberg finished **15 of 20** years versus **14** for External-ranked MPC. The difference was **2011**, when Stackelberg finished all 48 periods and External-ranked MPC stopped after 19. Stackelberg’s mean cost was **1.9% higher** across the 14 years both finished.
- **Lower cost in the earlier joint-headroom experiment.** Both planners finished the same **11 of 18** years. Stackelberg’s mean cost on those years was **3.1% lower**. That advantage held under the earlier settings.

## System and evaluation

The quarter-month simulator couples historical Lake Ontario supplies and native Plan 2014 release rules with a synthetic Ottawa reservoir. Each MPC replans after executing its first release. External-ranked MPC scores Ontario schedules using a fixed Ottawa flow forecast. Stackelberg MPC evaluates Ottawa’s optimized response to each candidate schedule. Filtered Plan 2014 is the operator baseline. PPO learns an adjustment to the rule-curve release and is averaged across five seeds per year. [Controller details](README.md#controllers)

Annual operating cost sums squared flood exceedance at both lakes, Ontario low-water and release-change penalties, and a terminal level penalty for completed years. PPO uses negative cost and an early-stop penalty. Flood exposure sums metres above the threshold across periods. The Ontario threshold is 75.50 m. The Lake St. Louis threshold at Pointe-Claire follows the Plan 2014 stage tier. Coastal impacts, hydropower value, and boating cost are reported as additional indicators.

The original benchmark used 18 matched years from 2001–2020 and separate development replays for 2017 and 2019. The combined 20-year set describes historical coverage. Later MPC development used some of these years. An independent evaluation set remains open.

## Shared four-controller benchmark

Values are annual means. Ontario exposure is in m·periods. All 160 rollouts completed, including 100 PPO rollouts. Modeled Lake St. Louis exposure was zero, and no storage or downstream flow violations exceeded numerical tolerances. Ontario flood exposure enters the score as a penalty under this protocol.

| Controller           | Cost, 18 years | Ontario exposure, 18 years | Cost, 20 years | Ontario exposure, 20 years |
| -------------------- | -------------: | -------------------------: | -------------: | -------------------------: |
| Filtered Plan 2014   |         0.4625 |                     0.8144 |         0.8513 |                     1.5687 |
| External-ranked MPC  |         0.4581 |                     0.8334 |         0.8338 |                     1.5738 |
| Stackelberg MPC      |         0.4581 |                     0.8334 |         0.8338 |                     1.5738 |
| PPO, five-seed mean  |         0.4768 |                     0.8105 |         0.8535 |                     1.5614 |

In the two flood years, annual mean cost was **4.3506** for Plan 2014, **4.2150** for both MPCs, and **4.2436** for PPO. Mean Ontario exposure was **8.3574**, **8.2373**, and **8.3196** m·periods, respectively.

The two MPCs executed identical Ontario and Ottawa releases in the shared benchmark. Anticipating the follower changed some predicted Pointe-Claire stages, but all 2,307 eligible schedules in the ranking audit stayed below or at the modeled threshold under both flow assumptions. The downstream penalty stayed zero, so the schedule ranking held.

Across all 20 years, the MPCs reduced downstream coastal impacts by **0.6%** and boating cost by **1.6%** versus Plan 2014. Upstream coastal impacts rose **0.8%**, and hydropower value was nearly flat. PPO reduced upstream coastal impacts by **7.2%**, with **27.9%** higher boating cost. The coastal impact indicators count modeled building-period impacts. Flood exposure above a stage threshold is a separate measure. [Aggregate scorecard](final_plots/benchmark_aggregate.png)

## Hard-limit MPC

Both variants used the same five causal forecast scenarios. Each candidate needed a common first Ontario release across those scenarios and a feasible continuation under the native release rules and forecast flood limits. The final settings added an early spring release preference, a lower spring Ottawa storage target, and a check for feasible releases at the start of navigation season.

| Controller          | Completed, 18 years | Completed, 20 years | Cost on 14 jointly completed years |
| ------------------- | ------------------: | ------------------: | ---------------------------------: |
| External-ranked MPC |               14/18 |               14/20 |                            0.08782 |
| Stackelberg MPC     |               15/18 |               15/20 |                            0.08947 |

The navigation-season check recovered 2001, 2010, and 2013 for both planners versus the same settings without it. In 2011, External-ranked MPC stopped after 19 periods while Stackelberg finished all 48. Both stopped in 2005, 2017, 2018, 2019, and 2020. Zero modeled flood exposure and physical violations were recorded over the periods executed. Full-year costs exclude incomplete runs. [Completion and matched cost](final_plots/hard_limit_completion.png)

An earlier experiment isolated the joint headroom score. It lifted completion from **7 to 11** years for External-ranked MPC and **6 to 11** for Stackelberg on the 18-year cohort. Stackelberg cost **3.1% less** on the 11 joint completions under those earlier settings. The final frozen settings produced the completion and cost trade-off above.

### Spring flood cases

| Case | First missed decision | Earlier-release replay | Diagnosis |
| ---- | --------------------: | ---------------------- | --------- |
| 2017 |                    13 | Gained 5.1 cm of Ontario headroom. Both planners still stopped. | The native 6,230 m³/s ice cap bound the forecast. An optimistic bound allowed 12.4 cm more room before the stop, below the issued forecast’s 22.4 cm requirement. |
| 2019 |                    16 | Gained about 1.5 cm. Both planners still stopped. | With Ottawa’s archived releases fixed and Ontario levels at or below the archived path, the optimistic bound was 2.2 cm, below the issued forecast’s 7.2–7.3 cm requirement across the two inherited states. Four relaxed joint candidates failed the native checks. A coordinated recovery remains open. |

[Spring 2017 replay](final_plots/spring_flood_replay_2017.png) · [Spring 2019 replay](final_plots/spring_flood_replay_2019.png) · [Headroom bounds](final_plots/flood_case_headroom.png)

## Data limits and reference decision

On 363 matched spring gauge days, adding Britannia flow reduced Pointe-Claire stage mean absolute error from **26.4 cm to 10.4 cm**. Error near the study threshold remained **11 cm**, with **12 false indications of room** for an additional 200 m³/s when observed stage was already at or above the threshold. The gauges support downstream model checks. The controlled Ottawa storage, release response, and routing remain synthetic. The seasonal SLON forecast and earlier warning experiments did not pass the agreed tests for replacing the research reference.

Keep **filtered Plan 2014** as the operator baseline and **peak-protected External-ranked MPC** as the research reference. Stackelberg’s additional completion is the strongest result under the frozen hard-limit settings. The comparison provides historical evidence for a completion benefit under those settings, with a cost trade-off and unresolved flood cases.

## Annual figures and verification

[Operating cost](final_plots/cost.png) · [Upstream coastal impacts](final_plots/upstream_coastal.png) · [Downstream coastal impacts](final_plots/downstream_coastal.png) · [Hydropower value](final_plots/hydropower_value.png) · [Recreational boating cost](final_plots/recreational_boating.png)

### Quarter-month measures and releases

Each figure aligns a performance measure with Ontario and Ottawa releases over all 960 quarter-months of the shared benchmark. The MPC traces overlap exactly. PPO shows the five-seed mean. Line breaks mark annual resets, and shading marks the 2017 and 2019 flood years.

[Operating reward](final_plots/macro_operating_reward.png) · [Upstream coastal impacts](final_plots/macro_upstream_coastal.png) · [Downstream coastal impacts](final_plots/macro_downstream_coastal.png) · [Hydropower value](final_plots/macro_hydropower_value.png) · [Recreational boating cost](final_plots/macro_recreational_boating.png)

The local verification outputs are under `results/loslr/ottawa_frozen_history_v1/` and `results/loslr/flood_case_early_release_v2/`. The local gauge report is under `results/ottawa/reach_validation_verified_v1/`. Use these commands from the repository root to check the saved runs and regenerate the summary and quarter-month figures.

```sh
.venv-ontario/bin/python results/loslr/summarize_frozen_ottawa_history.py \
  --batch results/loslr/ottawa_frozen_history_v1

.venv-ontario/bin/python results/loslr/plot_results_summary.py \
  --output final_plots

.venv-ontario/bin/python results/loslr/plot_quarter_month_benchmark.py \
  --output final_plots
```

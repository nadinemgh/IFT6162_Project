# Next steps

- [x] Compare earlier Ontario releases and the lower Ottawa storage target separately on 2001 and 2011. Earlier releases helped Stackelberg in 2011 and lost completion in 2001. A lower Ottawa target alone preserved completion in 2001 and shortened the 2011 run.
- [x] Test the navigation-season check in closed loop. Both MPC planners recovered completion in 2001, 2010, and 2013. Stackelberg preserved its 2011 completion. The four tests recorded zero modeled flood exposure and physical violations over executed periods.
- [x] Freeze the hard-limit MPC settings using data through 2016. Report the 2017 and 2019 flood cases and 20 years of historical coverage. Stackelberg completed 15 years and External-ranked MPC completed 14. Both stopped early in 2017 and 2019.
- [x] Verify the four-controller comparison on the same 18 evaluation years with filtered Plan 2014 as the baseline. All 144 annual rollouts, including five PPO seeds per year, reproduced the archived costs, flood exposure, and physical-violation metrics under the shared benchmark rules.
- [x] Plot spring 2017 and 2019. The presentation figures show Ontario releases, Ottawa’s response, and both water levels against the flood thresholds. The README explains why the two MPCs chose the same releases in the shared benchmark.
- [x] Diagnose both hard-limit stops. In 2017, the native ice cap made the shoreline limit infeasible at decision 13. In 2019, with Ottawa's inherited state fixed, the relaxed five-forecast problem required about 14.3 cm more Ontario headroom at decision 16.
- [x] Replay the flood cases with the largest admissible release preferred from January. This created 5.1 cm more room in 2017 and about 1.5 cm in 2019. Both planners still stopped at the original decisions.
- [ ] Prepare the poster and interactive project page. Label the Ottawa inputs as synthetic and explain the uncertainty in downstream flood headroom.

## Next Controller Experiment

Ontario remains the leader. It proposes a release schedule, and Ottawa optimizes its own releases under its existing objective and constraints. An offline search that can choose both schedules relaxes this requirement. It can show which joint releases are physically possible under the modeled rules. To establish Stackelberg feasibility, the same Ontario schedule must also work when Ottawa is free to choose its own best response.

- [x] **Test 2019 feasibility offline.** Tightening the relaxation with the level-dependent downstream stage tiers and native upward ramp bounds ruled out the joint high-inflow forecast on its own, even with both operators' releases free within the modeled constraints. The all-five requirement is therefore infeasible in this historical screen. Under the issued forecast alone, a tighter grid candidate still failed the native prefix and Ottawa best-response replay.
- [x] **Test Plan 2014 as a shoreline safeguard.** The four-period check removed the 2018 Ontario regression and lowered total Ontario exposure relative to Plan 2014. The 2011 and 2020 regressions remained. Triggering earlier with 5–35 cm buffers did not resolve them.
- [x] **Test a one-period Ottawa arrival check.** In 2020, it freed downstream flow room at decision 30 but sent the Ottawa release pulse one period later. Annual Ontario exposure rose. All tested variants retained full completion and zero Lake St. Louis exposure in the shared benchmark.
- [x] **Check two successive Ottawa arrivals.** The two-replan guard rejected both one-period switches for each MPC and reproduced the frozen trajectories' annual outcomes. In 2020, the issued forecast showed 700 m³/s more Ontario release room at the first replan and 700 m³/s less at the second. A 2–4% Pointe-Claire roughness sensitivity gave Plan 2014 positive downstream exposure. The two-replan guard matched the frozen MPCs under both perturbations.
- [x] **Rank several release schedules through two replans.** Both MPCs selected the same alternative in 2020, which gave Ontario 39 m³/s more release room at decision 30. Across the matched 20-year replay, cost fell 0.06% relative to the frozen MPC, and the same three years still had more Ontario exposure than Plan 2014. The candidate did not change downstream exposure in either roughness sensitivity. Keep the frozen controller as the reference.
- [ ] **Run a matched comparison if the causal change helps.** Freeze the settings before comparing completion, flood exposure at both lakes, and physical violations. Compare annual cost on jointly completed years. Keep the current frozen results as the reference for this hard-limit experiment.

The 2017 ice cap puts this case on a separate track. A follow-up would test whether the system could have entered winter with more room.

### Supply-aware terminal cost

Use `forNTS` to make the cost of ending a planning horizon at a given Lake Ontario level depend on expected water supply. In the coupled replay, `forNTS` is the mean net total supply over the previous 48 quarter-months and is available at decision time.

- [ ] **Isolate the effect in both coupled MPCs.** Compare the frozen policy, a fixed-target penalty at each planning horizon's end, and a supply-aware penalty at that same point. Choose the weight and target rule on development years. Keep the search, native release rules, forecasts, and Ottawa's follower objective fixed.
- [ ] **Evaluate the frozen candidate under the common benchmark score.** Report completion, operating cost, flood exposure at both lakes, physical violations, and boating cost. Keep the evaluation score fixed across controllers.

Reproduce the historical shoreline and 2019 sensitivity diagnostics with fresh output directories.

```sh
.venv-ontario/bin/python results/loslr/study_baseline_shoreline_guard.py \
  --output results/loslr/plan2014_shoreline_guard_rerun

.venv-ontario/bin/python results/loslr/audit_2019_joint_feasibility_sensitivity.py \
  --output results/loslr/ottawa_2019_joint_sensitivity_rerun

.venv-ontario/bin/python results/loslr/study_two_replan_arrival_guard.py \
  --output results/loslr/plan2014_two_replan_guard_rerun

.venv-ontario/bin/python results/loslr/replay_two_replan_candidate_ranking.py \
  --output results/loslr/plan2014_candidate_ranking_history_rerun
```

Before changing the research reference, validate downstream headroom with observed reach and branch flows. Keep peak-protected External-ranked MPC as the reference until a candidate reduces Lake St. Louis exposure, adds zero Ontario exposure in every matched year, preserves completion, and adds no physical violations.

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

- [ ] **Test 2019 feasibility offline.** Look for releases before decision 16 that create enough room to continue. Keep the native limits, routing delay, and both flood thresholds. Require one first Ontario release at decision 16 across the five forecasts. Check any proposed schedule in the simulator, then re-solve Ottawa’s existing follower problem and check the resulting releases again.
- [ ] **Test a causal change if a best-response schedule works.** Identify whether it helped by freeing Ontario storage, freeing Ottawa storage, or changing arrival timing at Lake St. Louis. Give both MPC variants the same change to the Ontario candidate search and use only forecasts available at each decision. Stackelberg continues to rank candidates using the follower’s best response.
- [ ] **Run a matched comparison if the causal change helps.** Freeze the settings before comparing completion, flood exposure at both lakes, and physical violations. Compare annual cost on jointly completed years. Keep the current frozen results as the reference for this hard-limit experiment.

The 2017 ice cap puts this case on a separate track. A follow-up would test whether the system could have entered winter with more room.

Reproduce the current 2019 relaxation and native-limit checks before extending them:

```sh
.venv-ontario/bin/python results/loslr/bound_2019_joint_recovery.py \
  --output results/loslr/flood_case_early_release_v2/2019_joint_recovery_rerun.json
```

Before changing the research reference, validate downstream headroom with observed reach and branch flows. Keep peak-protected External-ranked MPC as the reference until a candidate reduces Lake St. Louis exposure, adds zero Ontario exposure in every matched year, preserves completion, and adds no physical violations.

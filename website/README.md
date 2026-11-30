# Lake Ontario–Ottawa website

One Hugo Story page for the 2017 and 2019 flood-year replays. Python exports the checked results, Hugo builds the page, and the browser draws the river figures with Chart.js.

## Preview

Use Node.js 24 LTS. After cloning the repository or pulling a changed `package-lock.json`, open macOS Terminal or Windows Command Prompt in the project repository and run

```sh
cd website
npm ci
```

In VS Code, open the project repository, select **04 - Website: preview Hugo Story** in Run and Debug, and press **F5**. Open the same address in every browser. Edits reload automatically. [Local website](http://127.0.0.1:1313/)

Profile 04 runs the package’s `dev` script on port 1313. If the preview is already running, reuse it. The red Stop button in VS Code ends the server. If another application owns port 1313, the Debug Console reports the conflict.

If your browser requests reduced motion, select **Animate section transitions** below the opening arrows to see the fades. The choice applies to that browser tab.

## Edit

| To change | Edit |
| --- | --- |
| Banner, spotlight introductions and next-section links | [data/story.yaml](data/story.yaml) |
| Opening finding and basin map | [banner.html](themes/hugo-story/layouts/_partials/banner.html) and [river-map.html](layouts/_partials/river-map.html) |
| Arrow scrolling and section fades | [story-motion.js](assets/js/story-motion.js) and [site.css](assets/css/site.css) |
| Flood context, Plan 2014, simulator links and study constraints | [overview.html](layouts/_partials/overview.html) |
| River and MPC equations, symbol lists and code links | [data/equations.yaml](data/equations.yaml) |
| Common river dynamics, release schedules and operating limits | [river-dynamics.html](layouts/_partials/river-dynamics.html) |
| Shared Ottawa optimization and the three Lake Ontario decision rules | [planning-section.html](layouts/_partials/planning-section.html) and [controller-math.html](layouts/_partials/controller-math.html) |
| Hard flood limits, executed levels and rejected April forecasts | [flood-limits.html](layouts/_partials/flood-limits.html), [hard-flood-replay.js](assets/js/hard-flood-replay.js) and [export_flood_limits.py](tools/export_flood_limits.py) |
| May 2017 figure data and captions | [river-figure.html](layouts/_partials/river-figure.html) |
| Historical four-policy figures, coastal impacts, hydropower and boating | [study-figures.html](layouts/_partials/study-figures.html) and [Vincent’s plots](../final_plots) |
| Diagram of the two flows entering Lake St. Louis | [confluence-figure.html](layouts/_partials/confluence-figure.html) |
| River charts and their pointer and keyboard controls | [river-figures.js](assets/js/river-figures.js) |
| All page, map and chart colors | [assets/css/theme.css](assets/css/theme.css) |
| River chart placement and shared controls | [river-replay.html](layouts/_partials/river-replay.html) and [replay-controls.html](layouts/_partials/replay-controls.html) |
| Performance versus Plan 2014, tradeoffs and verification | [scorecard.yaml](data/scorecard.yaml), [study-scorecard.html](layouts/_partials/study-scorecard.html) and [replay.html](layouts/_partials/replay.html) |
| Full-year replay charts and interactions | [charts.js](assets/js/charts.js) and [replay.js](assets/js/replay.js) |
| Four-interval inflow editor, charts and simulation lookup | [peak-blocks.js](assets/js/peak-blocks.js), [peak-input.js](assets/js/peak-input.js) and [inflow-match.js](assets/js/inflow-match.js) |
| Precomputed spring curves and their flow steps | [spring_profiles.py](tools/spring_profiles.py) |
| Scenario selection, response charts and constraint lines | [peak-explorer.html](layouts/_partials/peak-explorer.html), [peak-explorer.js](assets/js/peak-explorer.js) and [peak-results.js](assets/js/peak-results.js) |
| Simulation and website technologies | [technology.html](layouts/_partials/technology.html) |

Hugo typesets the LaTeX at build time using its built-in KaTeX renderer. Edit an equation as you would in Overleaf, without the surrounding display delimiters. Each topic takes its heading, equation and symbol list from one entry in `equations.yaml`. Each river’s stage and terminal costs appear with its model. All four policies are evaluated with the same Lake Ontario operating costs. The Plan 2014 baseline selects the feasible schedule whose first release is closest to the official rule request. Forecast-based and Stackelberg MPC minimize predicted operating costs. PPO learns from realized costs. The MPC section opens with the Ottawa optimization that all four policies use. Each policy then shows Lake Ontario’s own decision rule. The two cost-based methods display the same stage and terminal objective with their respective Ottawa arrival forecasts. Their common symbol key is defined once in the YAML. The two adapted Story templates are under [themes/hugo-story](themes/hugo-story/LICENSE.md). The map and photographs credit their sources in their captions. The Technology section groups the theme attribution with the font and chart licenses.

The baseline graphs show Lake Ontario release and level, then Ottawa release and end storage. Forecast-based MPC, Stackelberg MPC and PPO each have a five-chart replay against that same baseline. They use the same fields, axes, year and quarter-month cursor. The Ottawa reservoir model reports stored volume in billion m³. The May 2017 water-balance examples appear under **How we checked the numbers**. Play draws one quarter-month every 150 ms, starting in January.

**Hard flood constraints** replays the two MPCs up to their first missed release. At that decision the Lake Ontario chart shows a rejected forecast, and the water-balance check explains why the planners ran out of options. **Model outcomes** then compares the full-year reference runs.

Beside the confluence equation, arrows show Lake Ontario’s current release and the arriving Ottawa release entering Lake St. Louis. The caption accounts for the remaining inflow. After the forecast-based MPC equations, the two May 2017 figures compare Lake Ontario rise and Ottawa storage side by side. They stack on narrow screens.

Each equation header groups its source links on the right. **View code** opens the calculation. **Parameters** opens the configuration lines for the displayed weights or bounds. Other links name the step they implement, such as the year-end check. Team links use `params.equationCodeBranch` in [hugo.toml](hugo.toml). After Vincent’s work is merged, change that setting to `main` and check the highlighted lines. The rule curve and Pointe-Claire gauge equation link to the original simulator. The replay records the exact commits used for its numbers.

## Check and build

```sh
node --run lint
node --test tests/inflow-drawing.test.js
node --run build
```

Lint runs ESLint and Stylelint. Hugo writes the static page and assets to `public/`.

## GitHub Pages

Build the reviewed `website` source with the project URL.

```sh
node --run lint
node --test tests/inflow-drawing.test.js
node --run build -- --panicOnWarning --baseURL https://vdandenault.github.io/IFT6162_Project/
```

The rendered files go at the root of `website_pages` with an empty `.nojekyll`. They consist of one HTML page, the bundled CSS and JavaScript, the licensed photographs and fonts, their credits, `replay.json` and the two spring `.json.gz` files. The fifteen published study figures are named individually in [hugo.toml](hugo.toml). GitHub Pages publishes this branch. [Live website](https://vdandenault.github.io/IFT6162_Project/)

## Reproduce the two flood springs

The website reads precomputed closed-loop trajectories. Each Python run uses the current model state and available forecasts to choose a release, executes one quarter-month with realized inflows, then plans again. The year selector changes the matched disturbance scenario. The performance figure compares historical groups against the team’s archived Plan 2014 baseline. The river plots keep the Plan 2014 baseline beside each method.

Use a separate simulator checkout at [the revision used here](https://github.com/vdandenault/IFT6162_Project/tree/9cc82675ef5c95661b4973c38832d4fcbec010a0), with the simulator’s input data available. From that checkout’s root, in macOS Terminal or Git Bash, run the following with [uv](https://docs.astral.sh/uv/). Choose a fresh output directory outside the repository.

```sh
git -c core.autocrlf=false submodule update --init --recursive
uv sync --locked --group ontario
for arm in rule_curve external_mpc stackelberg_mpc; do
  uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
    --mode development --event-only --recovery peak_protected \
    --controller "$arm" --output "../flood-year-runs/${arm}_events"
done
```

From the **website repository root**, run the exporter with Python 3.11 or newer. Set the first path to the run directory above and the repository argument to the simulator checkout.

```sh
python website/tools/export_replay.py ../flood-year-runs ../flood-year-runs/reference-replay.json \
  --repository ../IFT6162_Project-vincent --revision 9cc82675ef5c95661b4973c38832d4fcbec010a0
```

This writes the three original reference policies to the run directory. The [inflow export](#reproduce-the-inflow-experiment) adds the checked PPO annual trajectories to the public replay. The exporter checks source hashes, matched forcing and initial state, all 48 executed steps per year, and annual metrics. It checks each Ottawa arrival against the prior release (including the initial queue) and the three flow contributions against the simulator’s total. Forecast-based and Stackelberg MPC matched on **48/48 Lake Ontario releases in 2017 and 48/48 in 2019**, before rounding. Spring metrics use April through June (quarter-months 13–24). The Ottawa storage comparison uses the last step of the year. Only derived values go into the website.

Hugo reads the 2017 replay into a small HTML table for each worked example. Chart.js plots those cells in the browser. Hover or tap a mark to read its value, or tab to the chart and use the left and right arrow keys. Screen readers can navigate the table, and the worked examples show it when JavaScript is unavailable. Review the May captions when replacing the runs.

**Model outcomes → Releases and impacts over 20 years** shows Vincent’s original quarter-month figures from [e971aed](https://github.com/vdandenault/IFT6162_Project/tree/e971aed0a66da7c4427cb3fc32f4a52f1c43d03c/final_plots), with a link to each annual breakdown. Each compares all four policies. PPO is the five-seed mean. The coastal indicators count a building in every quarter-month in which it was affected.

### Reproduce the hard flood limits

Use a simulator checkout at [3bf89a6](https://github.com/vdandenault/IFT6162_Project/tree/3bf89a62a8987033b5a5f2d402cb713dfcb24de8). From that checkout, repeat the three reference runs above in a fresh directory named `../stage-runs`. All three reference trajectory files matched the originals byte for byte at this revision. Then run both MPCs with the forecast limits enabled.

```sh
uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
  --mode development --event-only --recovery peak_protected --hard-flood-checks \
  --output ../stage-runs/hard
```

The solid lines use the executed rows in `hard/trajectories.csv`. For the dashed lines, use the team's archived April decision diagnostics in `hard-flood-limits-2026-11-27`. Its `manifest.json` identifies a rejected schedule for each year and MPC. The original forecast paths and matching trajectories are in `events/{external_mpc,stackelberg_mpc}/`. The website builds from the checked export in `data/hard_flood.json`. To regenerate it, run this from the website repository root with the paths to those inputs.

```sh
python website/tools/export_flood_limits.py ../stage-runs website/data/hard_flood.json \
  --repository ../IFT6162_Project-vincent --revision 3bf89a62a8987033b5a5f2d402cb713dfcb24de8 \
  --diagnostics ../hard-flood-limits-2026-11-27
```

The exporter verifies the archive hashes, checks the physical trajectory through each stop against the earlier diagnostic run, and matches the plotted forecast to a rejected schedule in each MPC's log. It checks every forecast step against the lake water balance and independently recalculates the bounds using the issued supply, the ice or downstream flow limit, and the model's rounding tolerance. These runs use the standard schedule search.

In 2017 both MPCs executed 12 releases. At the first April decision the rejected forecast crossed 75.50 m on step two, when the ice limit also ruled out every allowable schedule. In 2019 both executed 15 releases. At the fourth April decision the illustrated schedule crossed on step three. The downstream flow limit rules out every schedule by step four. These bounds apply from the specific states and forecasts at those two decisions.

To reproduce the earlier-release sensitivity check, repeat the hard-limit command with `--early-release-buffer-m 0.15 --wider-search` and a separate `--output ../stage-runs/earlier-and-wider`. Compare `executed_periods` in the two `runs.csv` files.

### Check the historical comparison

From the same `3bf89a6` checkout, reproduce the website’s 18-year comparison with the three release policies:

```sh
for policy in rule_curve external_mpc stackelberg_mpc; do
  uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study \
    --mode reserved --recovery peak_protected --controller "$policy" --output "../stage-runs/reserved_$policy"
done
```

From the website repository root, generate the means and trajectory hashes used on the page.

```sh
python website/tools/export_benchmark.py ../stage-runs website/data/shared_benchmark.json \
  --repository ../IFT6162_Project-vincent --revision 3bf89a62a8987033b5a5f2d402cb713dfcb24de8
```

The exporter checks the year sets, model settings, forcing, initial states and every executed release. It averages the 18 values in the `full_cost` and `upstream_exposure_m_periods` columns of each `runs.csv`. Both MPCs gave 0.4581 and 0.8334. The Plan 2014 baseline gave 0.5097 and 0.8615, while the team’s results summary gives 0.4625 and 0.8144. The baseline difference is open. The benchmark excludes 2017 and 2019. Each year has 48 executed quarter-months.

The heatmap in Model outcomes shows all 30 percentages printed in Vincent’s [original performance figure](../final_plots/benchmark_aggregate.png). The values and their precision are recorded in [scorecard.yaml](data/scorecard.yaml). The [team summary](../SUMMARY_OF_RESULTS.MD) describes the 18 evaluation years, two development years and the combined 20 years. The learned policy averages five seeds. Raw outputs for that policy and the archived Plan 2014 baseline are needed to independently reproduce the published percentages.

Hugo serves fifteen original PNGs from [Vincent’s figures](../final_plots) through an explicit file list in [hugo.toml](hugo.toml). The spring figures overlay the shared benchmark and the team’s five-forecast hard-limit experiment, which used a seasonal Ottawa target and required a common first release across all five forecasts. The latter’s run configuration and trajectories are needed to regenerate those paths. The playable hard-limit figure uses the standard, reproducible experiment above.

### Reproduce the inflow experiment

In **Model outcomes → Change the spring inflows**, draw four bars for each river. Each bar holds the same change for three consecutive quarter-months. Lake Ontario supply can change by −500, 0 or +500 m³/s. Synthetic Ottawa inflow can change by −200, 0 or +200 m³/s. The operators make a fresh decision in each of the twelve April–June quarter-months.

Click a block to change just that interval, or drag across the ones you want to change. Left and right move between intervals, up and down adjust the height, and Home and End select the two extremes. Reset restores the reference forcing on both rivers. The Lake Ontario input chart shows changes from the historical supply. Ottawa’s chart also shows the absolute synthetic inflows.

Three levels across four intervals give 81 possible inflow curves per river. The complete grid contains 81 × 81 = 6,561 pairs in 2017 and the same 6,561 pairs in 2019. Every drawing identifies one exact pair. Its four policy traces give the April–June response up to the last jointly valid quarter-month.

Dotted red lines show hard operating limits. Ottawa’s outlet and storage bounds come from the follower configuration. The combined flow graph uses the smaller of the case capacity and the selected plan’s downstream flow cap at each decision. Subtracting the arriving Ottawa and background flows gives the allowance shown on the Lake Ontario release graph. Native release rules also apply. Dashed brown lines on the water-level graphs show the shoreline flood threshold and the Pointe-Claire stage target. Each graph’s data table includes its limits in the same units as the trajectory.

First reproduce the reference event runs above. From the **pinned simulator checkout**, with the website source in the sibling `IFT6162_Project` checkout, generate the reference grid, train the first declared seed, then run that frozen network on the same grid. Set `--workers` to the number of CPU workers to use. Repeating a grid command with the same output directory checks and reuses finished cases. The annual CSVs, readable spring JSON and verification receipt belong in the private output directory.

```sh
uv run --locked --group ontario python ../IFT6162_Project/website/tools/simulate_peaks.py . ../flood-year-runs ../four-interval-runs --workers 4
uv run --locked --group ontario python -m reservoir_control.experiments.final_coupled_study --mode train --seed 123 --recovery original --output ../ppo-training/seed_123
uv run --locked --group ontario python ../IFT6162_Project/website/tools/simulate_peaks.py . ../flood-year-runs ../ppo-grid --ppo-training ../ppo-training/seed_123 --workers 4
uv run --locked --group ontario python ../IFT6162_Project/website/tools/export_peaks.py . ../flood-year-runs ../four-interval-runs ../IFT6162_Project/website/static/experiments --ppo-runs ../ppo-grid --replay-output ../IFT6162_Project/website/static/replay.json
```

The generator checks the simulator and input hashes, reproduces the six reference policy trajectories, and adds each selected change to the three corresponding realized quarter-month inflows. Each decision sees only observations available at the time. Workers reuse the pinned Ottawa solver’s result when its entire problem and tolerances are byte-identical. The exporter independently checks water balances, routing, operating bounds, issued forecasts and downstream gauge levels. Flow and storage use the simulator’s tolerances of 0.00001 m³/s and 0.01 m³. It also checks the decisions before the edited inflow was observed and reconciles full-year costs and exposure totals for complete runs.

The browser loads one gzip file for the selected year, `static/experiments/peaks-2017.json.gz` or `peaks-2019.json.gz`. To inspect the JSON directly, open `spring-json/peaks-2017.json` or `spring-json/peaks-2019.json` in the PPO grid directory. Each scenario lists both input profile IDs, four policy trace IDs and the two source CSV checksums. The file also records the PPO training seed, budget and checkpoint checksum. Identical displayed traces share storage. Counts of matching releases use the original precision. The annual event replays elsewhere on the page use the original reference inflows.

### Reproduce the MPC scoring comparison

From the pinned simulator checkout, point the command below at the website source. It replays the two events with the planner’s candidate diagnostics enabled and compares both rankings to the saved first releases.

```sh
uv run --locked --group ontario python ../IFT6162_Project/website/tools/audit_mpc.py \
  --output ../IFT6162_Project/website/data/mpc_audit.json
```

In 2017, 122 of 176 eligible schedules changed predicted Pointe-Claire stage under Ottawa’s best response. In 2019 it was 22 of 117. Every downstream penalty was zero under both forecasts and every Lake Ontario schedule kept its score. Hugo checks that the audit and replay identify the same revision and trajectory hashes before showing these results.

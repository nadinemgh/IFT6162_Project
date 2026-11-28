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
| River and MPC equations and their symbol lists | [data/equations.yaml](data/equations.yaml) |
| Each river’s model, operator optimization and replay | [river-dynamics.html](layouts/_partials/river-dynamics.html) |
| Fixed Ottawa forecast and plan-dependent best response in the two scoring rules | [controller-math.html](layouts/_partials/controller-math.html) |
| May 2017 figure data and captions | [river-figure.html](layouts/_partials/river-figure.html) |
| Diagram of the two flows entering Lake St. Louis | [confluence-figure.html](layouts/_partials/confluence-figure.html) |
| River chart styles, tooltips and PNG export | [river-figures.js](assets/js/river-figures.js) |
| All page, map and chart colors | [assets/css/theme.css](assets/css/theme.css) |
| River chart placement and shared controls | [river-replay.html](layouts/_partials/river-replay.html) and [replay-controls.html](layouts/_partials/replay-controls.html) |
| Spring comparison, tradeoffs and verification | [spring-comparison.html](layouts/_partials/spring-comparison.html) and [replay.html](layouts/_partials/replay.html) |
| Full-year replay charts and interactions | [charts.js](assets/js/charts.js) and [replay.js](assets/js/replay.js) |
| Quarter-month brush, inflow charts and matching to a saved run | [peak-blocks.js](assets/js/peak-blocks.js), [peak-input.js](assets/js/peak-input.js) and [inflow-match.js](assets/js/inflow-match.js) |
| Precomputed spring curves and their flow steps | [spring_profiles.py](tools/spring_profiles.py) |
| Scenario selection, response charts and constraint lines | [peak-explorer.html](layouts/_partials/peak-explorer.html), [peak-explorer.js](assets/js/peak-explorer.js) and [peak-results.js](assets/js/peak-results.js) |
| Simulation and website technologies | [technology.html](layouts/_partials/technology.html) |

Hugo typesets the LaTeX at build time using its built-in KaTeX renderer. Edit an equation as you would in Overleaf, without the surrounding display delimiters. Each topic takes its heading, equation and symbol list from one entry in `equations.yaml`. The river sections define the operators’ problems. The two MPC sections show how each method uses Ottawa arrivals to score a Lake Ontario plan. The two adapted Story templates are under [themes/hugo-story](themes/hugo-story/LICENSE.md). Credits appear below the map and each photograph.

Both rivers and Model outcomes share the selected year and MPC. The river plots follow one quarter-month cursor. Play advances every 300 ms. Beside the confluence equation, arrows show Lake Ontario’s current release and the arriving Ottawa release entering Lake St. Louis. The caption accounts for the remaining inflow. After the forecast-based MPC equations, the two May 2017 figures compare Lake Ontario rise and Ottawa storage side by side. They stack on narrow screens.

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

The rendered files go at the root of `website_pages` with an empty `.nojekyll`. They consist of one HTML page, the bundled CSS and JavaScript, the licensed photographs and fonts, their credits, `replay.json` and the two spring `.json.gz` files. GitHub Pages publishes this branch. [Live website](https://vdandenault.github.io/IFT6162_Project/)

## Reproduce the two flood springs

The website reads precomputed closed-loop trajectories. Each Python run uses the current model state and available forecasts to choose a release, executes one quarter-month with realized inflows, then plans again. The year selector changes the matched disturbance scenario. The spring flood exposure figure in Results compares all three policies. The river plots keep filtered Plan 2014 beside the selected MPC.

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
python website/tools/export_replay.py ../flood-year-runs website/static/replay.json \
  --repository ../IFT6162_Project-vincent --revision 9cc82675ef5c95661b4973c38832d4fcbec010a0
```

The exporter checks source hashes, matched forcing and initial state, all 48 executed steps per year, and annual metrics. It checks each Ottawa arrival against the prior release (including the initial queue) and the three flow contributions against the simulator’s total. Forecast-based and Stackelberg MPC matched on **48/48 Lake Ontario releases in 2017 and 48/48 in 2019**, before rounding. Spring metrics use April through June (quarter-months 13–24). The Ottawa storage comparison uses the last step of the year. Only derived values go into the website.

Hugo reads the 2017 replay into a small HTML table for each worked example. Chart.js plots those cells in the browser. **View chart data** opens the values, and **Download figure (PNG)** exports a 2400 × 960 image with the year, units and policy labels. Review the May captions when replacing the runs.

### Reproduce the inflow experiment

In **Model outcomes → Change the spring inflows**, draw an adjustment to the reference supply in each quarter-month from April to June. Lake Ontario changes in 250 m³/s steps and synthetic Ottawa inflow in 100 m³/s steps. A block is available when a verified run has that value and agrees with every quarter already painted and with the other river. The other bars show the rest of that saved input curve.

Each year contains 633 pairs. The available inputs include a single changed quarter, spring pulses and sustained changes. Use the arrow keys to move between quarters and adjust a value. Reset both inflows to draw another curve from the reference. The Lake Ontario chart shows the supply adjustment. The Ottawa chart also shows the absolute synthetic inflows. The response includes the three policies up to their last jointly valid spring step.

Dotted red lines show hard operating limits. Ottawa’s outlet and storage bounds come from the follower configuration. The combined flow graph uses the smaller of the case capacity and the selected plan’s downstream flow cap at each decision. Subtracting the arriving Ottawa and background flows gives the allowance shown on the Lake Ontario release graph. Native release rules also apply. Dashed brown lines on the water-level graphs show the shoreline flood threshold and the Pointe-Claire stage target. Each graph’s data table includes its limits in the same units as the trajectory.

First reproduce the reference event runs above. From the **pinned simulator checkout**, with the website source in the sibling `IFT6162_Project` checkout, run the two commands below. Set `--workers` to the number of CPU workers to use. Repeating the first command with the same output directory checks and reuses finished cases. The annual CSVs, readable spring JSON and verification receipt belong in the private output directory.

```sh
uv run --locked --group ontario python ../IFT6162_Project/website/tools/simulate_peaks.py . ../flood-year-runs ../spring-inflow-runs --workers 4
uv run --locked --group ontario python ../IFT6162_Project/website/tools/export_peaks.py . ../flood-year-runs ../spring-inflow-runs ../IFT6162_Project/website/static/experiments
```

The generator checks the simulator and input hashes, reproduces the six reference policy trajectories, and adds each selected change to the corresponding realized quarter-month inflow. Each decision sees only observations available at the time. The exporter independently checks water balances, routing, operating bounds, issued forecasts and downstream gauge levels. Flow and storage use the simulator’s tolerances of 0.00001 m³/s and 0.01 m³. It also checks the decisions before the edited inflow was observed and reconciles full-year costs and exposure totals for complete runs.

The browser loads one gzip file for the selected year, `static/experiments/peaks-2017.json.gz` or `peaks-2019.json.gz`. To inspect the JSON directly, open `spring-json/peaks-2017.json` or `spring-json/peaks-2019.json` in the run directory. Each scenario lists both input profile IDs, its three policy trace IDs and the SHA-256 of its source CSV. Identical displayed traces share storage. Counts of matching releases use the original precision. The annual event replays elsewhere on the page use the original reference inflows.

### Reproduce the MPC scoring comparison

From the pinned simulator checkout, point the command below at the website source. It replays the two events with the planner’s candidate diagnostics enabled and compares both rankings to the saved first releases.

```sh
uv run --locked --group ontario python ../IFT6162_Project/website/tools/audit_mpc.py \
  --output ../IFT6162_Project/website/data/mpc_audit.json
```

In 2017, 122 of 176 eligible schedules changed predicted Pointe-Claire stage under Ottawa’s best response. In 2019 it was 22 of 117. Every downstream penalty was zero under both forecasts and every Lake Ontario schedule kept its score. Hugo checks that the audit and replay identify the same revision and trajectory hashes before showing these results.

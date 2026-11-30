# Figure data and reproduction

Run this from the repository root to regenerate all 16 figures from the saved simulations.

```sh
uv run --locked python final_plots/reproduction/regenerate.py --output /tmp/ift6162_figures
```

- [Ottawa frozen history](ottawa_frozen_history_v1/) contains the full 20-year hard-limit comparison, trajectories, decisions, and study plan.
- [Flood-case early release](flood_case_early_release_v2/) contains the 2017 and 2019 replay results and headroom diagnostics.
- [Additional figure inputs](plot_inputs/) contains the plotting columns from the four-controller benchmark and the aggregate values for the original Stackelberg scorecard. The benchmark CSVs keep all five PPO seeds.

The two run folders are copies of the original outputs under `results/loslr/`. The plotting code reads the copies here. Regenerating the figures requires the project’s Python dependencies and the files in this folder.

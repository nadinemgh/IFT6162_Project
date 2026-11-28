---
name: lake-ontario-website
description: Edit or review the IFT-6162 Lake Ontario–Ottawa project website, including its narrative, math, interactive figures and GitHub Pages build.
---

# Lake Ontario–Ottawa website

## Course requirements

Publish one page from the project repository and give the poster its team-approved URL for the QR code. Let a visitor change a disturbance, prediction horizon or cost weight and see the closed-loop response beside the baseline. The course accepts precomputed trajectories from real runs. Show how the numbers were checked, keep the scope to a few days of work and make every displayed value explainable. The book’s thermoacoustic and aircraft demos illustrate the genre. The October 26 lecture recommends a clear pipeline diagram and explanatory visuals that can also serve the poster. [Fall 2026 website brief](https://pierrelucbacon.com/rlbook/interactive/projects.html#brief) · [October 26 lecture, 9:19–11:21](https://pierrelucbacon.com/rlbook/interactive/lectures.html#2026-10-26)

Introduce the original simulator and Plan 2014. Compare the filtered baseline, forecast-based MPC and Stackelberg MPC in spring 2017 and spring 2019. Show flooding on the Lake Ontario shoreline and at Lake St. Louis, alongside boating, hydropower and other measured impacts in their original units. Explain Ottawa’s own objective, what the Lake Ontario forecast assumes, and how the Stackelberg controller anticipates Ottawa’s response. The project calls for hard stage limits at both sites. State the limits each displayed run actually enforced and identify synthetic Ottawa inputs and routing beside its results. PPO is optional. [Original simulator](https://github.com/ksemmendinger/loslr_regulation_optimization) · [Website reproduction instructions](../../../website/README.md)

## Page and figures

- Build the presentation in scroll order. Open with the blue basin map and the research question. Introduce the flood problem, the confluence, the quarter-month clock and the competing objectives. Give each river and controller a prominent title and a smaller subtitle. Put a result beside the figure that establishes it. Credit maps and photographs at the image, and use plain sentences without em dashes. [Story content](../../../website/data/story.yaml)
- Put each river’s replay beside its model. Put a worked comparison beside the method it demonstrates. The two May 2017 examples pair the Lake Ontario rise with Ottawa storage under forecast-based MPC and filtered Plan 2014. Reserve the spring exposure comparison for Model outcomes. Credit Vincent Dandenault, Nadine Mohamed and Daniel Martineau in that order.
- Keep Plan 2014 visible when the visitor changes the MPC. Use the same year, disturbance and time cursor across linked panels. Offer parameter settings backed by matched, checked runs. Explain stopped runs through their last valid step. Label quantities, units, thresholds and time windows directly. Keep chart data accessible, use keyboard-operable controls and retain PNG export for poster figures. Put reproduction commands in the website README and link verification evidence beside the result.

## Visual and math conventions

- Change the five blue palette swatches and their semantic roles in `theme.css`. Use its CSS custom properties for page elements and read the same properties in chart code. The website and poster share the palette. Spectral is the heading face and DM Sans the body face. Section arrows scroll smoothly, section entrances fade, and motion follows the visitor’s preference. [Theme](../../../website/assets/css/theme.css)
- Write display LaTeX in `data/equations.yaml`. Hugo renders it at build time. Keep each river’s dynamics, cost, controls, constraints, horizon and optimization together in one full-width column. Use a small bold topic label, the shared pale-blue equation panel with its blue left rule, then the symbol definitions and units on the page background. Use short underbraces to identify cost terms. Keep a single expression on one line where practical and make long expressions scroll inside their panels on phones. Group distinct relations, such as Ottawa’s running and terminal costs, across lines. [Equations](../../../website/data/equations.yaml) · [Renderer](../../../website/layouts/_partials/equation.html) · [Panel styles](../../../website/assets/css/rivers.css)
- Follow the course book’s notation for a finite-horizon objective with terminal cost, running costs, dynamics and constraints. Introduce the operators’ problems in the river sections. In the method sections show what changes when scoring a Lake Ontario plan with a fixed Ottawa forecast or with Ottawa’s response to that plan. [Receding Horizon Principle](https://github.com/pierrelux/rlbook/blob/fe139e6794c668cf0882345228990d3a518d94ed/receding-horizon-control.md#the-receding-horizon-principle)

## Preview and release

Python exports checked results to `replay.json`. The Hugo Story templates and JavaScript read those results, and Chart.js draws the worked examples from their data tables. Keep the code and reproduction instructions short enough for a teammate to explain. [Replay exporter](../../../website/tools/export_replay.py)

Reuse VS Code profile 04 for the single local preview on port 1313. Keep the launcher and README commands usable on Windows and macOS. From `website/`, run `node --run lint` and `node --run build -- --panicOnWarning`. Check edited figures or formulas at desktop and phone widths. For an authorized release, build the reviewed `website` source for the repository’s Pages URL and put the built public assets on `website_pages`. Keep restricted inputs, correspondence, private transcripts and raw run directories out of the published files. Verify the live change before handing the URL to the poster team. [Website README](../../../website/README.md)

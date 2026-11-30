"""Read-only dashboard checkpoints, separate from controller decisions."""

import json
import io
import math
from pathlib import Path
import numpy as np
import pandas as pd


def atomic_json(path, obj):
    def clean(x):
        if isinstance(x, dict):
            return {str(k): clean(v) for k, v in x.items()}
        if isinstance(x, (tuple, list)):
            return [clean(v) for v in x]
        if isinstance(x, np.generic):
            return clean(x.item())
        if isinstance(x, float) and not math.isfinite(x):
            return None
        return x

    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(clean(obj), allow_nan=False, default=str))
    tmp.replace(path)


def atomic_csv(path, rows):
    path = Path(path)
    tmp = path.with_suffix(".tmp.csv")
    pd.DataFrame(rows).to_csv(tmp, index=False)
    tmp.replace(path)


class LiveAudit:
    def __init__(self, root, names, weights, costs, settings, audit_fn):
        self.root = Path(root)
        self.names = list(names)
        self.weights = np.asarray(weights)
        self.costs = costs
        self.settings = settings
        self.audit_fn = audit_fn
        self.year = None
        self.state = {}

    def status(self, **kwargs):
        atomic_json(self.root / "live_status.json", {"year": self.year, **kwargs})

    def stages(self, rows):
        rows = pd.DataFrame(rows).sort_values("QM").copy()
        if rows.empty:
            return []
        rows["Year"] = rows["Year"].astype(int)
        rows["QM"] = rows["QM"].astype(int)
        rows["Month"] = (rows.QM - 1) // 4 + 1
        c = self.costs({k: rows[k].to_numpy() for k in rows})
        if c.shape != (len(rows), len(self.names)) or not np.isfinite(c).all():
            raise ValueError("Invalid native PI evaluation")
        records = []
        prev = None
        for i, (_, r) in enumerate(rows.iterrows()):

            def pick(*keys):
                for k in keys:
                    if k in r and pd.notna(r[k]):
                        return r[k]
                return None

            q = float(r.ontFlow) * 10
            p = pick("previous_release_m3_s") if prev is None else prev
            prev = q
            h = pick("ontario_end_m", "ontLevelEOQ")
            pc = pick("pointe_claire_m", "ptclaireLevel")
            rec = {
                "qm": int(r.QM),
                "raw": dict(zip(self.names, c[i])),
                "weighted": dict(zip(self.names, c[i] * self.weights)),
                "total": float(c[i] @ self.weights),
                "level": h,
                "pc": pc,
                "release": q,
                "release_change": abs(q - p) if p is not None else None,
                "ontario_excess": max(0.0, h - self.settings.ontario_max_m)
                if h is not None
                else None,
                "pc_excess": max(0.0, pc - self.settings.pointe_claire_max_m)
                if pc is not None
                else None,
            }
            for key in (
                "ontario_start_m",
                "planned_release_m3_s",
                "execution_correction_m3_s",
                "forecast_nts_m3_s",
                "forecast_annual_nts_m3_s",
                "forecast_nts_qm2_m3_s",
                "forecast_nts_qm3_m3_s",
                "forecast_nts_qm4_m3_s",
                "realized_nts_m3_s",
                "forecast_slon_m3_s",
                "realized_slon_m3_s",
                "plan_seconds",
                "plan_feasible",
                "terminal_cost",
                "value_samples",
                "value_condition",
                "value_raw_condition",
                "value_feature_count",
                "value_ridge",
                "value_forecast_nts",
                "value_last_index",
                "decision_index",
                "value_slope",
                "value_curvature",
                "flow_regime",
                "min_native_margin",
                "min_tightened_margin",
                "max_rollout_level_error",
                "max_rollout_release_error",
                "solver_iterations",
                "trace_rows",
                "causal_ok",
                "realized_min_margin",
                "realized_margin_check",
                "native_violation_count",
                "realized_native_violation_count",
                "trace_audit_error",
                "solver_success",
                "solver_message",
                "fallback_used",
                "plan_source",
                "forecast_projection_count",
                "max_forecast_projection_m3_s",
                "unprojected_objective",
                "projected_objective",
            ):
                rec[key] = pick(key)
            for key in (
                "value_coefficients",
                "value_full_coefficients",
                "realized_native_margins",
                "forecast_native_margins",
                "forecast_analytical_margins",
                "forecast_buffer",
                "forecast_tightened_margins",
                "analytical_failed_margins",
                "forecast_projection_m3_s",
            ):
                v = pick(key)
                if v is not None:
                    try:
                        rec[key] = json.loads(v) if isinstance(v, str) else v
                    except (ValueError, TypeError):
                        rec[key] = None
            for lead in range(1, 5):
                for key in ("ontario", "pointe_claire"):
                    col = f"{key}_margin_qm{lead}_m"
                    rec[col] = pick(col)
            records.append(rec)
        return records

    def init_year(self, year, base, vd, native):
        self.year = year
        self.state = {
            "year": year,
            "status": "running",
            "methods": {},
            "audit": {},
            "errors": {},
            "failure": None,
        }
        self.state["methods"]["plan2014_causal"] = self.stages(base)
        self.state["audit"]["plan2014_causal"] = "matched initial state (annual reset)"
        for policy, method in [("mpc", "vd_mpc"), ("rule_curve", "vd_rule_curve")]:
            rows = vd.loc[(vd.Year == year) & (vd.policy == policy)]
            self.state["audit"][method] = self.audit_fn(pd.DataFrame(base), rows)
            try:
                if len(rows) == 48 and list(rows.sort_values("QM").QM) == list(range(1, 49)):
                    self.state["methods"][method] = self.stages(rows)
            except Exception as exc:
                self.state["errors"][method] = str(exc)
        if native is not None:
            rows = native.loc[native.Year == year]
            self.state["audit"]["plan2014_archived"] = (
                "archived reference; information not fully matched"
            )
            try:
                if len(rows) == 48 and list(rows.sort_values("QM").QM) == list(range(1, 49)):
                    for c in ("ontNTS", "stlouisontOut"):
                        np.testing.assert_allclose(
                            pd.DataFrame(base).sort_values("QM")[c],
                            rows.sort_values("QM")[c],
                            atol=1e-8,
                            rtol=0,
                        )
                    self.state["methods"]["plan2014_archived"] = self.stages(rows)
            except Exception as exc:
                self.state["errors"]["plan2014_archived"] = str(exc)
        self.state["methods"]["galerkin"] = []
        self.write()

    def write(self):
        atomic_json(self.root / str(self.year) / "dashboard.json", self.state)

    def step(self, row, records):
        self.state["methods"]["galerkin"].extend(self.stages([row]))
        # Native PI evaluator should equal the online learner's observed cost.
        actual = self.state["methods"]["galerkin"][-1]["total"]
        np.testing.assert_allclose(actual, row["realized_weighted_cost"], rtol=1e-9, atol=1e-7)
        atomic_csv(self.root / str(self.year) / "partial.csv", records)
        self.write()
        self.status(
            phase="executed",
            qm=int(row["quarter_month"]),
            completed_qms=len(records),
            cost=sum(x["total"] for x in self.state["methods"]["galerkin"]),
        )

    def finish(self, status, failure=None):
        self.state.update(status=status, failure=failure)
        self.write()
        self.status(phase=status, completed_qms=len(self.state["methods"]["galerkin"]))

    def trace_start(self, year):
        path = Path("results/debug/constraint_trace") / f"{year}.csv"
        return path, path.stat().st_size if path.exists() else 0

    def trace_end(self, checkpoint, year, qm):
        path, offset = checkpoint
        if not path.exists() or path.stat().st_size <= offset:
            return {}
        with path.open("rb") as f:
            header = f.readline().decode()
            f.seek(offset)
            chunk = f.read().decode()
        df = pd.read_csv(io.StringIO((header if offset else "") + chunk))
        df = df.loc[(df.year == year) & (df.qm == qm)]
        if df.empty:
            return {}
        dest = self.root / str(year) / f"constraint_qm{qm:02d}.csv"
        atomic_csv(dest, df)
        fields = {
            "min_native_margin": float(df.native.min()),
            "min_tightened_margin": float(df.tightened_margin.min()),
            "max_rollout_level_error": float(df.level_error.abs().max()),
            "max_rollout_release_error": float(df.release_error.abs().max()),
            "solver_iterations": int(df.solver_iterations.iloc[0]),
            "trace_rows": len(df),
            "native_violation_count": int((df.native < -1e-5).sum()),
        }
        for name, col in [
            ("forecast_native_margins", "native"),
            ("forecast_analytical_margins", "analytical"),
            ("forecast_buffer", "buffer"),
            ("forecast_tightened_margins", "tightened_margin"),
        ]:
            fields[name] = json.dumps(
                {f"{int(r.lead)}:{r.constraint}": float(r[col]) for _, r in df.iterrows()}
            )
        return fields

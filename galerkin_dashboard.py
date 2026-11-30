"""Read-only local dashboard server. No simulation imports or third-party dependencies."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def load(path, default=None):
    try: return json.loads(path.read_text())
    except (OSError, ValueError): return default


def summarize(d):
    methods={}
    for name, rows in d.get('methods',{}).items():
        if not rows: continue
        def vals(k): return [r[k] for r in rows if isinstance(r.get(k),(int,float))]
        def mean(k):
            v=vals(k);return sum(v)/len(v) if v else None
        def maxv(k):
            v=vals(k);return max(v) if v else None
        def minv(k):
            v=vals(k);return min(v) if v else None
        def sumv(k):
            v=vals(k);return sum(v) if v else None
        methods[name]={'n':len(rows),'fallback_qms':sum(x is True for x in vals('fallback_used')) if vals('fallback_used') else None,'projected_qms':sum(x>0 for x in vals('forecast_projection_count')) if vals('forecast_projection_count') else None,'max_forecast_projection':maxv('max_forecast_projection_m3_s'),'total':sum(r['total'] for r in rows),'weighted':{k:sum(r['weighted'][k] for r in rows) for k in rows[0]['weighted']},'raw':{k:sum(r['raw'][k] for r in rows) for k in rows[0]['raw']},'peak_level':maxv('level'),'peak_pc':maxv('pc'),'end_level':rows[-1].get('level'),'mean_release':mean('release'),'mean_release_change':mean('release_change'),'release_change_count':len(vals('release_change')),'max_execution_correction':max([abs(x) for x in vals('execution_correction_m3_s')],default=None),'ontario_exceedances':sum(x>1e-9 for x in vals('ontario_excess')),'pc_exceedances':sum(x>1e-9 for x in vals('pc_excess')),'ontario_excess':sumv('ontario_excess'),'pc_excess':sumv('pc_excess'),'native_min':minv('min_native_margin'),'tightened_min':minv('min_tightened_margin'),'native_violations':sumv('native_violation_count'),'execution_reported_violations':sumv('realized_native_violation_count'),'trace_coverage':len(vals('trace_rows')),'plan_infeasible':sum(x is False for x in vals('plan_feasible')) if vals('plan_feasible') else None,'mean_plan_seconds':mean('plan_seconds'),'max_condition':maxv('value_condition'),'causal_failures':sum(x is False for x in vals('causal_ok')) if vals('causal_ok') else None,'causal_coverage':len(vals('causal_ok'))}
    return {k:d.get(k) for k in ('year','status','audit','errors','failure')}|{'methods':methods}


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--port',type=int,default=8765);args=p.parse_args();root=args.output.resolve();page=Path(__file__).with_name('galerkin_dashboard.html').read_bytes();cache={}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a): pass
        def send(self,data,kind='application/json',code=200):
            self.send_response(code);self.send_header('Content-Type',kind);self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        def do_GET(self):
            path=urlsplit(self.path).path
            if path=='/': return self.send(page,'text/html; charset=utf-8')
            if path=='/api/summary':
                years=[]
                for f in sorted(root.glob('[0-9][0-9][0-9][0-9]/dashboard.json')):
                    try: stamp=f.stat().st_mtime_ns
                    except OSError: continue
                    if f not in cache or cache[f][0]!=stamp:
                        d=load(f)
                        if d is not None: cache[f]=(stamp,summarize(d))
                    if f in cache: years.append(cache[f][1])
                return self.send(json.dumps({'manifest':load(root/'manifest.json',{}),'status':load(root/'live_status.json',{}),'years':years},allow_nan=False).encode())
            if path.startswith('/api/year/') and path.split('/')[-1].isdigit():
                year=int(path.split('/')[-1]);d=load(root/str(year)/'dashboard.json',{})
                return self.send(json.dumps(d,allow_nan=False).encode())
            if path.startswith('/api/trace/'):
                bits=path.split('/')
                if len(bits)==5 and all(x.isdigit() for x in bits[-2:]):
                    y,q=map(int,bits[-2:]);f=root/str(y)/f'constraint_qm{q:02d}.csv'
                    if f.exists():return self.send(f.read_bytes(),'text/plain; charset=utf-8')
            return self.send(b'Not found','text/plain',404)
    print(f'Dashboard: http://127.0.0.1:{args.port} (read-only, {root})',flush=True)
    ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()
if __name__=='__main__':main()

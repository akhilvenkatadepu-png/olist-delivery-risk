r"""Local Olist MLflow backfill. Save this file in the project's scripts folder.

py -3.12 .\scripts\run_stage7a.py --setup  (one-time install in an isolated venv, then import)
py -3.12 .\scripts\run_stage7a.py          (verify or resume, no installation)
py -3.12 .\scripts\run_stage7a.py --ui     (optional local browser UI on 127.0.0.1:5055)

No training, model registration, network tracking or order-level records.
"""
import argparse
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parents[1]
REPORTS=ROOT/'reports'
OUT=REPORTS/'stage7a_tracking.txt'
WORK=ROOT/'.olist-tracking'
ENV=WORK/'venv'
PY=ENV/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
DB=WORK/'runs.db'
ART=WORK/'artifacts'
PIN='3.19.0'
URI='sqlite:///'+DB.as_posix()
os.environ.update(MLFLOW_ENABLE_TELEMETRY='false',MLFLOW_DISABLE_AGENT_HINT='1',
                  MLFLOW_TRACKING_URI=URI,MLFLOW_REGISTRY_URI=URI)
FROZEN=ROOT/'models'/'stage5f_frozen.json'
MODEL_SHA='34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee'
# These checks pin this import to the three reviewed reports, ignoring line endings.
SOURCES={
 '5G': ('stage5g_holdout.txt','9de9c80f067629fcf1b0df41a237dc89ed1d12fc9ef8c047e52bfab5e0832e6a',
        'V1 frozen holdout',('Geo','Timing','Prior'),
        ('precision_lower','precision_upper','known_late_found','pending_selected')),
 '6C': ('stage6c_promise_study.txt','505ae60ad243d5c4cf0f1a7b1593f9ec801c67cb03c31d997c717ad402931677',
        'Development six months',('Timing','Timing+days','Geo','Geo+days'),
        ('precision_lower','precision_upper','average_precision','brier','known_late_found','pending_selected')),
 '6D': ('stage6d_june_replay.txt','29875598a87ca4c96d78ce5a9dae5d09d32940de69c676fa3cae602105bdab27',
        'Development June replay',('Prior','Geo','Geo+days'),
        ('known_late_found','pending_selected','precision_lower','precision_upper','recall',
         'average_precision','brier','mean_prediction'))
}


def check(condition,message):
    if not condition:
        raise ValueError(message)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def read_records():
    check(sha(FROZEN.read_bytes())==MODEL_SHA,'Frozen model differs from Stage 5F. Original required.')
    records=[]
    for stage,(file,digest,description,models,keys) in SOURCES.items():
        path=REPORTS/file
        text=path.read_text(encoding='utf-8-sig').strip()
        check(sha(text.encode())==digest,f'{file} differs from the reviewed report. No new import attempted.')
        lines=text.splitlines()
        start=next(i+1 for i,line in enumerate(lines) if line.startswith('Model '))
        for j,model in enumerate(models):
            label,*vals=lines[start+j].split()
            check(label==model and len(vals)==len(keys),f'Unexpected metric table for {stage}.')
            metrics={k:float(v.rstrip('%'))/(100 if v.endswith('%') else 1)
                     for k,v in zip(keys,vals,strict=True)}
            check(0<=metrics['precision_lower']<=metrics['precision_upper']<=1,'Invalid precision bounds.')
            params={'algorithm':'constant prior' if model=='Prior' else 'logistic regression',
                    'review_fraction':'0.10','configuration':model,
                    'source_stage':stage,'evaluation_orders':str({'5G':12516,'6C':37873,'6D':6094}[stage]),
                    'review_capacity':str({'5G':1252,'6C':3787,'6D':609}[stage]),
                    'precision_aggregation':'monthly' if stage=='6D' else 'equal-month mean',
                    'period':{'5G':'2018-07 to 2018-08','6C':'2017-10 to 2018-03','6D':'2018-06'}[stage]}
            if model!='Prior':
                params.update(C='0.01' if model.startswith('Geo') else '1',
                              geography=str(model.startswith('Geo')),promise_days=str('+days' in model))
            protocol='holdout' if stage=='5G' else 'development'
            decision='rejected' if stage=='5G' and model=='Geo' else ('research_only' if '+days' in model else 'reference')
            tags={'origin':'retrospective_import','evaluation':protocol,'decision':decision,
                  'source_sha256_lf':digest,'source_file':file,'production_approved':'false',
                  'record_key':f'{stage}-{model}-{digest[:16]}',
                  'mlflow.note.content':'Imported summary. Run time indicates import time. No new fit. '
                      'Counts may be fractional at tied boundaries. Compare models only within this experiment.'}
            if stage=='5G':
                tags['frozen_sha256']=MODEL_SHA
            records.append((stage,description,model,tags,params,metrics,path))
    check(len(records)==10,'Expected 10 historical result rows.')
    return records


def upload(records):
    from mlflow.tracking import MlflowClient
    check(version('mlflow')==PIN,'Run with --setup to install the tested version.')
    ART.mkdir(parents=True,exist_ok=True)
    client=MlflowClient(tracking_uri=URI)
    rows=[]
    for stage,desc,model,tags,params,metrics,path in records:
        name='Olist '+stage+' - '+desc
        store=(ART/stage).as_uri()
        experiment=client.get_experiment_by_name(name)
        if experiment is None:
            eid=client.create_experiment(name,artifact_location=store)
            experiment=client.get_experiment(eid)
        check(experiment.lifecycle_stage=='active' and experiment.artifact_location.rstrip('/')==store,
              f'Unexpected local artifact location or inactive experiment for {name}.')
        eid=experiment.experiment_id
        key=tags['record_key']
        matches=client.search_runs([eid],filter_string=f"tags.record_key = '{key}'")
        good=[r for r in matches if r.info.status=='FINISHED']
        check(len(good)<=1,f'Multiple finished copies of {key}.')
        artifacts=[path]
        if stage=='5G' and model=='Geo':
            artifacts.append(FROZEN)
        if good:
            rid=good[0].info.run_id
            mode='verified'
        else:
            check(not any(r.info.status=='RUNNING' for r in matches),
                  'A previous import is still marked running. Check the local tracking UI.')
            rid=client.create_run(eid,tags=tags,run_name=f'{stage} {model}').info.run_id
            try:
                for k,v in params.items():
                    client.log_param(rid,k,v)
                for k,v in metrics.items():
                    client.log_metric(rid,k,float(v))
                for p in artifacts:
                    client.log_artifact(rid,str(p))
                client.set_terminated(rid,status='FINISHED')
            except BaseException:
                client.set_terminated(rid,status='FAILED')
                raise
            mode='created'
        run=client.get_run(rid)
        check(run.info.status=='FINISHED' and run.data.metrics==metrics and run.data.params==params,
              f'Metric or parameter verification failed for {rid}.')
        check(all(run.data.tags.get(k)==v for k,v in tags.items()),'Run tags differ.')
        for p in artifacts:
            local=Path(client.download_artifacts(rid,p.name))
            check(sha(local.read_bytes())==sha(p.read_bytes()),f'Artifact verification failed for {p.name}.')
        rows.append(f"{stage:3} {model:13} {metrics['precision_lower']:8.3%}  {metrics['known_late_found']:8.2f}  {tags['decision']:14} {mode:8} {rid}")
        print(f'{stage} {model} {mode}',flush=True)
    lines=['OLIST | Stage 7A | Local MLflow import and readback',
           f'MLflow {PIN} | SQLite | 3 experiments | 10 verified historical summaries',
           '5G = frozen V1 test. 6C = six-month development. 6D = June development replay.',
           'Precision is the reported lower bound. Compare only within each stage.',
           'ID  Configuration Precision  Found     Decision       Action   Local run ID',
           *rows,'V1 rejected. Promise variant research only. No V2 model artifact or V2 independent test.',
           'PASS | Metrics, tags, parameters and attached source artifacts verified. No training performed.','']
    text='\n'.join(lines)
    temp=OUT.with_suffix('.tmp')
    temp.write_text(text,encoding='utf-8')
    temp.replace(OUT)
    print('Report saved to',OUT)


def main():
    parser=argparse.ArgumentParser(description='Import existing Olist results into local MLflow.')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--setup',action='store_true',help='Install MLflow in a separate project environment and import.')
    mode.add_argument('--ui',action='store_true',help='Serve this project on localhost:5055.')
    args=parser.parse_args()
    if args.ui:
        check(DB.is_file() and PY.exists(),'Run --setup first.')
        return subprocess.call([str(PY),'-m','mlflow','server','--backend-store-uri',URI,
                                '--host','127.0.0.1','--port','5055','--no-serve-artifacts'],cwd=WORK)
    records=read_records()
    if args.setup:
        WORK.mkdir(exist_ok=True)
        ignored=WORK/'.gitignore'
        if not ignored.exists():
            ignored.write_text('*\n',encoding='utf-8')
        if not PY.exists():
            print('Creating .olist-tracking/venv for MLflow only...',flush=True)
            venv.EnvBuilder(with_pip=True).create(ENV)
        subprocess.run([str(PY),'-m','pip','install','--disable-pip-version-check',f'mlflow=={PIN}'],check=True)
    check(PY.is_file(),'First run the script with --setup.')
    if Path(sys.prefix).resolve()!=ENV.resolve():
        return subprocess.call([str(PY),str(Path(__file__).resolve())],cwd=ROOT)
    os.chdir(WORK)
    upload(records)
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as e:
        sys.exit(f'FAIL | {e} Ignore previous reports and share the error.')

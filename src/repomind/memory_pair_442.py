"""Independent arms for the V4.4.2 paired pagination experiment."""
import argparse
from pathlib import Path
import json
import sys
from time import monotonic
from uuid import uuid4

from repomind import memory_effect_live as prior
from repomind.agent.models import AgentTask
from repomind.agent.sandbox import DockerSandbox
from repomind.agent.workspace import digest, checked_path
from repomind.memory_effect import initial_input, write_new

GOAL = 'V4.4.2 分页任务独立双组对照'
CLARIFICATION = '若 params 不是 dict，必须抛出 ValueError。每回合返回含 actions 的非空 JSON 对象，包括测试、查看差异和结束回合。'
PARENT = '77f265cd868169015c159057df585e893fb06a565075b20ec5bf3ccd1259c27f'
ARM_FAILURES = {'invalid_actions_no_retry', 'incomplete_response_no_retry'}


def freeze(parent, dest):
    parent, protocol, task = prior.load_live(parent)
    if digest(parent/'manifest.json') != PARENT:
        raise ValueError('Expected the published V4.4.1 input')
    dest.mkdir(parents=True, exist_ok=False)
    manifest = prior.read_json(parent/'manifest.json')
    for name in manifest['files']:
        if name not in {'protocol.json','outbound-review.json','task.json','upgrade-input.json'}:
            write_new(dest/name, checked_path(parent,name).read_bytes())
    task = task.model_copy(update={'prompt': task.prompt + CLARIFICATION})
    write_new(dest/'task.json', task.model_dump(mode='json'))
    protocol.update(stage_goal=GOAL, frozen_at=prior.stamp(), parent_manifest_sha256=PARENT,
                    pair_runner_sha256=digest(__file__), input_digests={
                        p.relative_to(dest).as_posix():digest(p) for p in dest.rglob('*') if p.is_file()},
                    arm_policy='Score malformed or blank model outputs locally, continue the independent arm after verified cleanup. No retries. Stop on infrastructure or model identity error.')
    write_new(dest/'protocol.json',protocol)
    review = prior.read_json(parent/'outbound-review.json')
    review.update(stage_goal=GOAL, protocol_sha256=digest(dest/'protocol.json'), arm_policy=protocol['arm_policy'])
    for name, row in review['arms'].items():
        facts = prior.read_json(dest/'memory.json') if name=='with_memory' else []
        row['messages'][1]['content'] = json.dumps(initial_input(task,facts,protocol['budget']),ensure_ascii=False)
        row['first_request'] = prior.payload(row['messages'])
    write_new(dest/'outbound-review.json', review)
    write_new(dest/'manifest.json', {'stage_goal':GOAL,'files':{
        p.relative_to(dest).as_posix():{'sha256':digest(p)} for p in dest.rglob('*') if p.is_file()}})
    verify(dest)
    return digest(dest/'outbound-review.json')


def verify(suite):
    suite, protocol, task = prior.load_live(suite)
    review = prior.read_json(suite/'outbound-review.json')
    if (protocol.get('parent_manifest_sha256') != PARENT or protocol.get('pair_runner_sha256') != digest(__file__)
            or review['protocol_sha256'] != digest(suite/'protocol.json')):
        raise ValueError('Frozen experiment identity mismatch')
    inputs = protocol['input_digests']
    declared = set(prior.read_json(suite/'manifest.json')['files'])
    if declared != set(inputs) | {'protocol.json','outbound-review.json'}:
        raise ValueError('Unexpected files in experiment manifest')
    for path, expected in inputs.items():
        if digest(checked_path(suite,path)) != expected:
            raise ValueError('Frozen experiment inputs changed')
    return suite, protocol, task


def is_scored_protocol_failure(arm):
    records = arm['request_records']
    grades = (arm['final_public'], arm['acceptance'])
    return (arm['status']=='model_transport_error' and records
            and records[-1]['error_type'] in ARM_FAILURES
            and arm['protected_files_intact']
            and all(g and g['test_report'] and not g['infrastructure_error']
                    and not g.get('execution_error') and g['cleanup_verified'] for g in grades))


def run(suite, output, config, approval=None, *, simulate=False, supervisor=prior.supervise, sandbox=None):
    suite, protocol, task = verify(suite)
    review_digest = digest(suite/'outbound-review.json')
    if not simulate:
        if approval != review_digest:
            raise ValueError('Approval must match this outbound review')
        prior.live_config()
    output.mkdir(parents=True, exist_ok=False)
    report = dict(stage_goal=GOAL, id='pair-'+uuid4().hex[:12], project=task.project_id,
                  kind='protocol_simulation' if simulate else 'live_model', frozen=protocol,
                  manifest_sha256=digest(suite/'manifest.json'), approved_review_sha256=approval,
                  actual_cost=None, arms=[], status='running', started_at=prior.stamp())
    prior.finish_report(report)
    write_new(output/'first-start.json',report)
    prior.snapshot(output/'report.json',report)
    active = None
    try:
        sandbox = sandbox or DockerSandbox(protocol['image'],config)
        report['sandbox'] = sandbox.probe()
        for index, name in enumerate(prior.ARMS):
            directory = output/('a','b')[index]
            directory.mkdir()
            facts = prior.read_json(suite/'memory.json') if index else []
            started = monotonic()
            active = (directory,name,facts,started)
            expected = report['arms'][0]['resolved_models'][0] if index else ''
            args = [sys.executable,'-m','repomind.memory_effect_live','worker',str(suite),
                    str(directory.resolve()),str(config.resolve()),name,expected,'simulation' if simulate else 'live']
            state = supervisor(args,directory,prior.SERVICE['wall_seconds_per_arm'])
            if state=='exited' and (directory/'result.json').exists():
                arm = prior.read_json(directory/'result.json')
                if is_scored_protocol_failure(arm):
                    arm.update(status='invalid_model_actions',infrastructure_error=False)
            else:
                arm = prior.partial_arm(directory,name,facts,state,monotonic()-started)
            arm.update(elapsed_seconds=monotonic()-started, supervision_status=state)
            arm['cleanup'] = prior.cleanup(directory,sandbox)
            if any(not item['verified'] for item in arm['cleanup']):
                arm['infrastructure_error'] = True
            report['arms'].append(arm)
            active = None
            prior.snapshot(output/'report.json',prior.finish_report(report))
            if arm['infrastructure_error']:
                raise ValueError('Shared infrastructure or identity failure')
        report['initial_files_identical'] = report['arms'][0]['initial_code_hashes']==report['arms'][1]['initial_code_hashes']
        report['status']='completed'
    except (Exception,KeyboardInterrupt) as error:
        report.update(status='interrupted' if isinstance(error,KeyboardInterrupt) else 'failed', error=type(error).__name__)
        if active:
            directory,name,facts,started = active
            arm = prior.partial_arm(directory,name,facts,report['status'],monotonic()-started)
            arm['cleanup'] = prior.cleanup(directory,sandbox)
            report['arms'].append(arm)
    report['ended_at'] = prior.stamp()
    prior.finish_report(report)
    write_new(output/'final-report.json',report)
    prior.snapshot(output/'report.json',report)
    return report


def main():
    parser = argparse.ArgumentParser(description=GOAL)
    actions = parser.add_subparsers(dest='action',required=True)
    freeze_parser = actions.add_parser('freeze')
    freeze_parser.add_argument('--parent',type=Path,default=Path('data/v4.4.1'))
    freeze_parser.add_argument('--output',type=Path,required=True)
    for name in ('validate','live'):
        action = actions.add_parser(name)
        action.add_argument('--suite',type=Path,default=Path('data/v4.4.2'))
        action.add_argument('--run-dir',type=Path,required=True)
        action.add_argument('--config-dir',type=Path,default=Path('work/docker-v44'))
        if name=='live':
            action.add_argument('--approve-review-sha256',required=True)
    args = parser.parse_args()
    if args.action=='freeze':
        print(freeze(args.parent,args.output))
        return 0
    report = run(args.suite,args.run_dir,args.config_dir,getattr(args,'approve_review_sha256',None),simulate=args.action=='validate')
    print(report['id'],report['status'],report['verdict']['direction'])
    return int(report['status']!='completed')


if __name__=='__main__':
    raise SystemExit(main())


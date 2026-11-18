"""Opt-in local Docker regression for the observed V4.4.1 whitespace response."""
import json
import os
from pathlib import Path

import pytest

from repomind import memory_pair_442 as pair

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT/'data/v4.4.2'


class ArchivedClient:
    def __init__(self):
        self.responses = iter(sorted((ROOT/'reports/v4.4.1/first-live-evidence/a/requests').glob('*.end.json')))

    def _post(self, suffix, body):
        record = pair.prior.read_json(next(self.responses))
        return {'model':'simulation-no-model','choices':[{
            'finish_reason':record['finish_reason'],'message':{'content':record['raw_response']}}]}


@pytest.mark.skipif(not os.getenv('REPOMIND_TEST_AGENT_IMAGE'), reason='requires frozen Docker image')
def test_archived_whitespace_keeps_score_then_runs_next_arm(tmp_path,monkeypatch):
    monkeypatch.setattr(pair.prior,'OpenAICompatibleProvider',lambda *args:pytest.fail('Unexpected HTTP client'))
    def run_worker(args,directory,seconds):
        client = ArchivedClient() if args[7]=='without_memory' else pair.prior.SimulationClient(SUITE)
        pair.prior.execute_arm(SUITE,directory,tmp_path/'docker',args[7],args[8] or None,
                               simulation=True, client=client)
        return 'exited'
    report = pair.run(SUITE,tmp_path/'pair',tmp_path/'docker',simulate=True,supervisor=run_worker)
    a,b = report['arms']
    assert (a['checks_passed'],b['checks_passed'])==(26,27)
    assert not a['request_records'][-1]['raw_response'].strip()
    assert (a['status'],b['status'])==('invalid_model_actions','finished')
    assert report['initial_files_identical'] and report['new_model_requests']==0
    assert report['verdict']['direction']=='not_measured'


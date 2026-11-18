from pathlib import Path
from copy import deepcopy
import json

import pytest
from repomind import memory_pair_442 as pair
from test_memory_effect_live import Client, FakeSandbox

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT/'data/v4.4.2'


def test_frozen_score_visibility_and_only_memory_difference():
    pair.verify(SUITE)
    for path in ('acceptance.py','public.py','memory.json','system.txt','repository/src/pagination.py'):
        assert (SUITE/path).read_bytes()==(ROOT/'data/v4.4.1'/path).read_bytes()
    review = pair.prior.read_json(SUITE/'outbound-review.json')
    baseline, treatment = (deepcopy(review['arms'][n]) for n in pair.prior.ARMS)
    assert baseline['readable_files']==treatment['readable_files']
    requests = [r['first_request'] for r in (baseline,treatment)]
    for index,request in enumerate(requests):
        msg = request['messages'][1]
        content = json.loads(msg['content'])
        assert len(content.pop('memory')['facts'])==index
        assert pair.CLARIFICATION in content['task']
        msg['content']=content
    assert requests[0]==requests[1]


@pytest.mark.parametrize('failure,arms_expected',[('whitespace',2),('transport',1)])
def test_independent_arms_after_local_failure_only(tmp_path,failure,arms_expected):
    def supervise(args,directory,seconds):
        name=args[7]
        client=Client(SUITE,broken=failure if name=='without_memory' else None)
        pair.prior.execute_arm(SUITE,directory,tmp_path/'config',name,args[8] or None,
                               client=client,sandbox=FakeSandbox(),simulation=True)
        return 'exited'
    report=pair.run(SUITE,tmp_path/'run',tmp_path/'config',simulate=True,
                    supervisor=supervise,sandbox=FakeSandbox())
    assert len(report['arms'])==arms_expected
    assert report['new_model_requests']==0
    if arms_expected==2:
        assert report['status']=='completed'
        assert report['arms'][0]['status']=='invalid_model_actions'
        assert report['arms'][0]['strict_success']==0
        assert report['arms'][1]['strict_success']==1
        assert report['initial_files_identical']
        assert pair.prior.read_json(tmp_path/'run/a/result.json')['status']=='model_transport_error'
    else:
        assert report['status']=='failed'


def test_old_approval_rejected_before_creating_run(tmp_path):
    with pytest.raises(ValueError,match='Approval'):
        pair.run(SUITE,tmp_path/'run',tmp_path/'config','4f33e90065c658f5b8b48eedd1847898e66eab70345f9bacc7ac49909aa1c08d')
    assert not (tmp_path/'run').exists()


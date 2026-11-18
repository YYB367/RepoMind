"""Replay the archived whitespace receipt without constructing a network client."""
import json
import os
from pathlib import Path
from shutil import copytree
from time import monotonic

import pytest

from repomind import memory_pair_45 as pair
from repomind.agent.providers import AgentTransportError

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT/"reports/v4.4.2/first-live-evidence/a/requests"
SUITE = ROOT/"data/v4.5"


def archived_reply(number):
    row = pair.prior.read_json(ARCHIVE/f"{number:03}.end.json")
    return {"model":row["resolved_model"], "id":row["response_id"],
            "usage":row["usage"]["raw"], "system_fingerprint":row["system_fingerprint"],
            "choices":[{"finish_reason":row["finish_reason"],"message":{"content":row["raw_response"]}}]}


@pytest.mark.parametrize("path",["recovers","repeated","request_budget","time_budget","context_budget"])
def test_archived_blank_correction(tmp_path,path):
    blank = archived_reply(3)
    assert not blank["choices"][0]["message"]["content"].strip()
    finish = pair.fixture_reply([{"tool":"finish","summary":"simulation-only"}],model="deepseek-flash")
    if path=="request_budget":
        responses=[finish]*5+[blank]
    elif path=="recovers":
        responses=[blank,finish]
    else:
        responses=[blank,blank]
    messages=[{"role":"user","content":"Archived pagination exercise"}]
    if path=="context_budget":
        messages[0]["content"]="a"*23900
    clock = iter([0,2]) if path=="time_budget" else iter(lambda:0,None)
    provider=pair.CorrectingProvider(pair.FixtureClient(responses),pair.prior.Journal(tmp_path),messages,
                                     deadline=1,clock=lambda:next(clock))
    if path=="request_budget":
        for _ in range(5):
            provider.generate(messages)
    expected={"request_budget":"blank_correction_request_budget","repeated":"blank_response_repeated",
              "time_budget":"blank_correction_time_budget","context_budget":"blank_correction_context_budget"}
    if path=="recovers":
        assert provider.generate(messages).actions[0].tool=="finish"
    else:
        with pytest.raises(AgentTransportError,match=expected[path]):
            provider.generate(messages)
    rows=sorted((tmp_path/"requests").glob("*.start.json"))
    assert len(rows)=={"request_budget":6,"repeated":2,"recovers":2,
                       "time_budget":1,"context_budget":1}[path]
    trigger=pair.prior.read_json(rows[5 if path=="request_budget" else 0].with_suffix("").with_suffix(".end.json"))
    assert trigger["raw_response"]==blank["choices"][0]["message"]["content"]
    assert trigger["usage"]["raw"]==blank["usage"]
    if path in {"recovers","repeated"}:
        assert pair.prior.read_json(rows[1])["payload"]["messages"]==[*messages,pair.CORRECTION]
        assert pair.prior.read_json(tmp_path/"blank-correction.json")["trigger_request"]==1
    else:
        assert not (tmp_path/"blank-correction.json").exists()


@pytest.mark.skipif(not os.getenv("REPOMIND_TEST_AGENT_IMAGE"), reason="requires frozen Docker image")
@pytest.mark.parametrize("path,expected_status,strict,requests",[
    ("recovers","finished",1,5),("repeated","blank_response_repeated",0,4),
    ("request_budget","blank_correction_request_budget",0,6)])
def test_archived_execution_and_independent_score(tmp_path,path,expected_status,strict,requests):
    case,protocol,task=pair.prior.load_live(ROOT/"data/v4.4.2")
    body=pair.prior.read_json(case/"outbound-review.json")["arms"]["without_memory"]["first_request"]
    responses=[archived_reply(1),archived_reply(2)]
    action=pair.fixture_reply([{"tool":"run_tests"},{"tool":"git_diff"}],model="deepseek-flash")
    if path=="request_budget":
        responses.extend([action]*3)
    responses.append(archived_reply(3))
    if path=="recovers":
        responses.extend([action,pair.fixture_reply([{"tool":"finish","summary":"simulation only"}],model="deepseek-flash")])
    elif path=="repeated":
        responses.append(archived_reply(3))
    arm=pair.execute_arm(case,task,protocol,body,tmp_path/"arm",tmp_path/"docker","without_memory",
                         client=pair.FixtureClient(responses),deadline=monotonic()+300)
    assert arm["checks_passed"]==27 and arm["strict_success"]==strict
    assert arm["status"]==expected_status and arm["simulated_requests"]==requests
    assert arm["model_requests"]==0 and arm["total_tokens"] is None


def test_frozen_tasks_and_approval(tmp_path):
    suite,protocol,review=pair.verify(SUITE)
    assert {"historical","current_source","no_memory"}=={row["category"] for row in protocol["schedule"]}
    assert any(row["order"][0]=="with_memory" for row in protocol["schedule"])
    for row in protocol["schedule"]:
        case=review["cases"][row["case"]]
        a,b=case["first_requests"].values()
        assert a["messages"][0]==b["messages"][0]
        baseline,treatment=[json.loads(case["first_requests"][arm]["messages"][1]["content"]) for arm in pair.ARMS]
        assert baseline.pop("memory")=={"facts":[]}
        assert len(treatment.pop("memory")["facts"])==int(row["category"]!="no_memory")
        assert baseline==treatment
        if row["category"]=="no_memory":
            assert a==b
    with pytest.raises(ValueError,match="Approval"):
        pair.run(suite,tmp_path/"run",tmp_path/"docker",simulate=False,approval="old-review")
    assert not (tmp_path/"run").exists()


def test_rehashing_judge_files_cannot_reuse_approval(tmp_path):
    suite = tmp_path/"suite"
    copytree(SUITE, suite)
    name = "history-acceptance-path"
    case = suite/name
    judge = case/"acceptance.py"
    judge.write_bytes(judge.read_bytes()+b"\n# Changed after review\n")
    case_manifest = pair.prior.read_json(case/"manifest.json")
    case_manifest["files"]["acceptance.py"]["sha256"] = pair.digest(judge)
    (case/"manifest.json").write_bytes(pair.prior.encode(case_manifest))
    manifest = pair.prior.read_json(suite/"manifest.json")
    for file in (judge,case/"manifest.json"):
        manifest["files"][file.relative_to(suite).as_posix()]["sha256"] = pair.digest(file)
    (suite/"manifest.json").write_bytes(pair.prior.encode(manifest))
    with pytest.raises(ValueError,match="Reviewed task"):
        pair.verify(suite)


def test_control_and_missing_usage_have_no_effect_verdict():
    arm={"strict_success":1,"checks_passed":8,"total_tokens":100,"input_tokens":80,"output_tokens":20,
         "cached_input_tokens":0,"elapsed_seconds":2,"model_requests":1,"resolved_models":["deepseek-flash"],
         "system_fingerprints":["test"],"infrastructure_error":False}
    report={"kind":"live_model","category":"no_memory","status":"completed",
            "initial_files_identical":True,"arms":[dict(arm,name="without_memory"),dict(arm,name="with_memory",total_tokens=102)]}
    pair.pair_verdict(report)
    assert report["verdict"]["direction"]=="inconclusive" and report["with_minus_without"]["total_tokens"]==2
    report["category"]="historical"
    pair.pair_verdict(report)
    assert report["verdict"]["direction"]=="decreased"
    report["arms"][1]["total_tokens"]=None
    pair.pair_verdict(report)
    assert report["verdict"]["direction"]=="inconclusive"

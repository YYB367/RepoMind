"""V4.5 paired experiment. Legacy frozen runners remain byte compatible."""
import argparse
from pathlib import Path
import json
import sys
import threading
from time import monotonic
from uuid import uuid4

from repomind import memory_effect_live as prior
from repomind.agent.loop import run_agent
from repomind.agent.models import AgentBudget, AgentTask
from repomind.agent.providers import SYSTEM_PROMPT, AgentTransportError
from repomind.agent.workspace import TaskWorkspace, checked_path, digest
from repomind.memory_effect import effect_verdict, write_new

GOAL = "V4.5 多任务真实记忆效果验证"
SERVICE = dict(prior.SERVICE, max_requests_total=36, max_output_tokens_total=73728,
               automatic_retry=False, blank_corrections_per_arm=1)
CORRECTION = {"role": "user", "content": '{"protocol_error":"blank_response","request":"Return one non-empty JSON actions object for the current task state. Use only declared tools. If ready, return finish by itself."}'}
LOCAL_ERRORS = {"invalid_actions_no_retry", "incomplete_response_no_retry",
                "blank_response_repeated", "blank_correction_request_budget",
                "blank_correction_context_budget", "blank_correction_body_budget",
                "request_budget_exhausted", "context_budget_exhausted", "request_byte_budget_exhausted"}
ARMS = prior.ARMS


class CorrectingProvider(prior.BoundedProvider):
    def __init__(self, client, journal, expected_messages, *, deadline, expected_model=None, clock=monotonic):
        super().__init__(client, journal, expected_messages, expected_model)
        self.deadline = deadline
        self.clock = clock
        self.corrected = False
        self.stop_reason = None

    def generate(self, messages):
        try:
            return self._generate(messages)
        except AgentTransportError as error:
            self.stop_reason = str(error)
            raise

    def _generate(self, messages):
        if self.clock() >= self.deadline:
            raise AgentTransportError("arm_time_budget")
        first_count = len(self.calls)
        try:
            return super().generate(messages)
        except AgentTransportError as error:
            if len(self.calls) == first_count or not self._blank(self.calls[-1], error):
                raise
        if self.corrected:
            raise AgentTransportError("blank_response_repeated")
        if len(self.calls) >= SERVICE["max_requests_per_arm"]:
            raise AgentTransportError("blank_correction_request_budget")
        if self.clock() >= self.deadline:
            raise AgentTransportError("blank_correction_time_budget")
        corrected = [*messages, CORRECTION]
        if len(json.dumps(corrected, ensure_ascii=False)) > SERVICE["max_context_chars_per_request"]:
            raise AgentTransportError("blank_correction_context_budget")
        if len(json.dumps(prior.payload(corrected), ensure_ascii=False).encode()) > SERVICE["max_request_bytes"]:
            raise AgentTransportError("blank_correction_body_budget")
        self.corrected = True
        write_new(self.journal.root/"blank-correction.json", {
            "trigger_request": len(self.calls), "correction_request": len(self.calls)+1,
            "message": CORRECTION,
        })
        try:
            return super().generate(corrected)
        except AgentTransportError as error:
            if self._blank(self.calls[-1], error):
                raise AgentTransportError("blank_response_repeated") from None
            raise

    @staticmethod
    def _blank(record, error):
        raw = record.get("raw_response")
        return str(error) == "invalid_actions_no_retry" and isinstance(raw, str) and not raw.strip()


def runner_hashes():
    return prior.hashes() | {"memory_pair_45.py": digest(__file__)}


def read_manifest(root):
    files = prior.read_json(checked_path(root, "manifest.json"))["files"]
    for name, sha in files.items():
        if digest(checked_path(root, name)) != sha["sha256"]:
            raise ValueError("Frozen file mismatch: " + name)
    return files


def task_input(case, task, facts, budget):
    paths = sorted(p.removeprefix("repository/") for p in read_manifest(case) if p.startswith("repository/"))
    return {"task_id": task.task_id, "project_id": task.project_id, "task": task.prompt,
            "as_of": task.as_of.isoformat(), "known_at": None,
            "files": {"files": sorted([*paths, "tests/test_public.py"]), "writable_paths": task.writable_paths},
            "memory": {"facts": facts}, "budgets": AgentBudget(**budget).model_dump()}


def case_review(case, task, budget):
    facts = prior.read_json(case/"memory.json")
    files = {name.removeprefix("repository/"): (case/name).read_text(encoding="utf-8")
             for name in read_manifest(case) if name.startswith("repository/")}
    files["tests/test_public.py"] = (case/task.public_test).read_text(encoding="utf-8")
    arms = {}
    for arm, memory in zip(ARMS, ([], facts), strict=True):
        messages = [{"role":"system","content":SYSTEM_PROMPT},
                    {"role":"user","content":json.dumps(task_input(case,task,memory,budget),ensure_ascii=False)}]
        arms[arm] = prior.payload(messages)
    if prior.safe(arms) != arms or prior.safe(files) != files:
        raise ValueError("Reviewed input contains a redaction match")
    return {"first_requests": arms, "readable_files": files, "writable_paths": task.writable_paths}


def verify(suite):
    suite = Path(suite).resolve()
    files = read_manifest(suite)
    protocol = prior.read_json(suite/"protocol.json")
    if (protocol["implementation"] != runner_hashes() or protocol["service"] != SERVICE
            or protocol["budget"] != AgentBudget().model_dump() or protocol["correction"] != CORRECTION):
        raise ValueError("Frozen runner or budget mismatch")
    review = prior.read_json(suite/"outbound-review.json")
    if (review["protocol_sha256"] != digest(suite/"protocol.json") or review["service"] != SERVICE
            or review["schedule"] != protocol["schedule"] or review["correction_message"] != CORRECTION):
        raise ValueError("Outbound review protocol mismatch")
    if len(protocol["schedule"]) != 3 or sorted(schedule["case"] for schedule in protocol["schedule"]) != sorted(review["cases"]):
        raise ValueError("Frozen task roster mismatch")
    for schedule in protocol["schedule"]:
        name = schedule["case"]
        case = suite/name
        task = AgentTask.model_validate(prior.read_json(checked_path(case,"task.json")))
        required = {f"{name}/{p}" for p in (*read_manifest(case), "manifest.json")}
        if (not required <= files.keys() or task.task_id != name or sorted(schedule["order"]) != sorted(ARMS)
                or digest(checked_path(case,"manifest.json")) != protocol["case_manifests"][name]
                or review["cases"][name] != case_review(case,task,protocol["budget"])):
            raise ValueError("Reviewed task, order or body mismatch")
    return suite, protocol, review


class FixtureClient:
    def __init__(self, responses):
        self.responses = iter(responses)

    def _post(self, suffix, body):
        return next(self.responses)


def fixture_reply(actions, model="simulation-no-model"):
    return {"model": model, "choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps({"actions": actions}, ensure_ascii=False)}}]}


def execute_arm(case, task, protocol, body, directory, config, name, *, client, deadline, sandbox=None):
    started = monotonic()
    journal = prior.Journal(directory)
    workspace = TaskWorkspace(directory/"repo", task, case)
    facts = json.loads(body["messages"][1]["content"])["memory"]["facts"]
    initial = {p:digest(workspace.root/p) for p in workspace.allowed}
    write_new(directory/"input.json", body)
    write_new(directory/"initial.json", {"hashes":initial,"name":name,"memory_input":facts})
    provider = CorrectingProvider(client, journal, body["messages"], deadline=deadline,
                                 expected_model=SERVICE["model"] if isinstance(client, prior.OpenAICompatibleProvider) else None)
    sandbox = sandbox or prior.LoggedSandbox(protocol["image"],config,journal)
    result = run_agent(task,prior.LoggedWorkspace(workspace,journal),provider,sandbox,
                       {"facts":facts},budget=AgentBudget(**protocol["budget"]))
    write_new(directory/"agent.json",prior.safe(result))
    public = sandbox.run_tests(workspace.root,expected_count=task.public_count)
    judge = directory/"judge"
    write_new(judge/"test_acceptance.py",(case/task.acceptance_test).read_bytes())
    hidden = sandbox.run_tests(workspace.root,expected_count=task.acceptance_count,judge_dir=judge)
    grades = (public,hidden)
    bad_grade = any(g["infrastructure_error"] or g.get("execution_error") or not g["test_report"]
                    or not g["cleanup_verified"] for g in grades)
    intact = workspace.protected_integrity()
    status = provider.stop_reason or result["status"]
    infrastructure = bad_grade or not intact or result["status"] == "sandbox_error" or (
        result["status"] == "model_transport_error" and status not in LOCAL_ERRORS)
    passed = sum(g["test_report"]["passed"] if g["test_report"] else 0 for g in grades)
    arm = {
        "name":name, "status":status, "stop_reason":None if status=="finished" else status,
        "memory_input":facts, "memory_bytes":len(json.dumps({"facts":facts},ensure_ascii=False).encode()),
        "initial_code_hashes":initial, "final_public":public, "acceptance":hidden,
        "checks_passed":passed, "checks_total":task.public_count+task.acceptance_count,
        "protected_files_intact":intact, "evidence_incomplete":bool(bad_grade),
        "strict_success":int(result["status"]=="finished" and bool(result["changed_files"])
                             and all(g["passed"] for g in grades) and not infrastructure),
        "infrastructure_error":infrastructure, "elapsed_seconds":monotonic()-started,
        "agent_elapsed_seconds":result["elapsed_seconds"], "money":None,
        "correction_attempted":provider.corrected,
        "claim":{"speaker":"model","text":result["summary"],"is_model_claim":True},
        "observed":{"source_reads":[o["arguments"]["path"] for o in result["observations"]
                                    if o["tool"]=="read_file" and o["status"]=="ok"],
                    "changed_files":result["changed_files"],"causal_memory_use":"读写、检查和自述无法证明模型内部如何使用记忆。"},
        "commands":[{"tool":o["tool"],"path":o.get("arguments",{}).get("path"),"status":o["status"],
                     "exit_code":(o.get("result") or {}).get("exit_code"),
                     "output":prior.safe_text((o.get("result") or {}).get("stdout",""))}
                    for o in result["observations"]],
        "diff":result["diff"],
        **prior.usage_summary(directory),
    }
    if isinstance(client, FixtureClient):
        arm["claim"].update(speaker="fixture",is_model_claim=False)
        arm.update(simulated_requests=arm["model_requests"], model_requests=0,
                   input_tokens=None, output_tokens=None, cached_input_tokens=None, total_tokens=None)
    write_new(directory/"result.json",prior.safe(arm))
    return arm


def pair_verdict(report):
    arms = report["arms"]
    prior.finish_report(report)
    if report["kind"] != "live_model":
        return
    comparable = (report["status"]=="completed" and report["initial_files_identical"]
                  and report["comparability"]["returned_models_match"]
                  and report["comparability"]["fingerprints_match_when_reported"])
    report["verdict"] = effect_verdict(arms,real=True,comparable=comparable)
    if report["category"]=="no_memory" and report["verdict"]["direction"]!="inconclusive":
        report["verdict"] = {"direction":"inconclusive",
                              "reason":"两组输入都无已确认记忆。差值记录为运行波动，记忆效果无法判定。"}
    if len(arms)==2 and all(not a.get("evidence_incomplete") for a in arms):
        a,b = arms
        report["with_minus_without"] = {key:b[key]-a[key] if a[key] is not None and b[key] is not None else None
            for key in ("strict_success","checks_passed","input_tokens","output_tokens",
                        "cached_input_tokens","total_tokens","elapsed_seconds")}


def run_pair(suite, protocol, review, schedule, directory, config, approval, *, simulate, sandbox):
    case_id = schedule["case"]
    case = suite/case_id
    task = AgentTask.model_validate(prior.read_json(case/"task.json"))
    report = dict(stage_goal=GOAL,id="pair-"+uuid4().hex[:12],project=task.project_id,case=case_id,
                  category=schedule["category"],execution_order=schedule["order"],frozen=protocol,
                  kind="protocol_simulation" if simulate else "live_model",approved_review_sha256=approval,
                  actual_cost=None,status="running",arms=[],initial_files_identical=False,started_at=prior.stamp())
    directory.mkdir()
    pair_verdict(report)
    write_new(directory/"first-start.json",report)
    prior.snapshot(directory/"report.json",report)
    try:
        report["sandbox"]=sandbox.probe()
        for index, name in enumerate(schedule["order"]):
            arm_dir=directory/("a" if index==0 else "b")
            arm_dir.mkdir()
            facts=json.loads(review["cases"][case_id]["first_requests"][name]["messages"][1]["content"])["memory"]["facts"]
            started=monotonic()
            args=[sys.executable,"-m","repomind.memory_pair_45","worker",str(suite),case_id,str(arm_dir),
                  str(config),name,"simulate" if simulate else "live",approval or "-",str(started+SERVICE["wall_seconds_per_arm"])]
            state="interrupted"
            try:
                state=prior.supervise(args,arm_dir,SERVICE["wall_seconds_per_arm"])
            finally:
                if state=="exited" and (arm_dir/"result.json").is_file():
                    arm=prior.read_json(arm_dir/"result.json")
                else:
                    arm=prior.partial_arm(arm_dir,name,facts,state,monotonic()-started)
                    arm.update(checks_total=task.public_count+task.acceptance_count,stop_reason=state,
                               checks_passed=None)
                arm.update(elapsed_seconds=monotonic()-started,supervision_status=state)
                report["arms"].append(arm)
                report["arms"].sort(key=lambda item:ARMS.index(item["name"]))
                arm["cleanup"]=prior.cleanup(arm_dir,sandbox)
                if any(not entry["verified"] for entry in arm["cleanup"]):
                    arm.update(infrastructure_error=True,stop_reason="container_cleanup_unverified")
                pair_verdict(report)
                prior.snapshot(directory/"report.json",report)
            if arm["infrastructure_error"]:
                report["error"]=arm["stop_reason"] or "independent_score_unverified"
                break
        if len(report["arms"])==2:
            a,b=report["arms"]
            report["initial_files_identical"]=a["initial_code_hashes"]==b["initial_code_hashes"]
        report["status"]="failed" if report.get("error") else "completed"
    except Exception as error:
        report.update(status="failed",error=type(error).__name__)
    except KeyboardInterrupt:
        report.update(status="interrupted",error="KeyboardInterrupt")
    report["ended_at"]=prior.stamp()
    pair_verdict(report)
    write_new(directory/"final-report.json",report)
    prior.snapshot(directory/"report.json",report)
    return report


def run(suite, output, config, *, simulate, approval=None):
    suite,protocol,review=verify(suite)
    if not simulate and approval!=digest(suite/"outbound-review.json"):
        raise ValueError("Approval must match the complete V4.5 outbound review")
    if not simulate:
        prior.live_config()
    output=output.resolve()
    config=config.resolve()
    output.mkdir(parents=True,exist_ok=False)
    write_new(output/"first-start.json",{"stage_goal":GOAL,"schedule":protocol["schedule"],"kind":"simulation" if simulate else "live",
                                        "approved_review_sha256":approval,"started_at":prior.stamp()})
    sandbox=prior.DockerSandbox(protocol["image"],config)
    rows=[]
    for schedule in protocol["schedule"]:
        if rows and rows[-1]["status"] in {"failed","interrupted"}:
            # A common infrastructure failure invalidates the remaining budgeted run.
            break
        report=run_pair(suite,protocol,review,schedule,output/schedule["case"],config,approval,
                        simulate=simulate,sandbox=sandbox)
        rows.append({"case":schedule["case"],"id":report["id"],"status":report["status"],
                     "direction":report["verdict"]["direction"],"model_requests":report["new_model_requests"]})
    status="completed" if len(rows)==3 and all(r["status"]=="completed" for r in rows) else "incomplete"
    result={"stage_goal":GOAL,"status":status,"kind":"simulation" if simulate else "live",
            "cases":rows,"unstarted":[s["case"] for s in protocol["schedule"][len(rows):]],
            "model_requests":sum(r["model_requests"] for r in rows),"actual_cost":None}
    write_new(output/"summary.json",result)
    return result


def worker(suite_path, case_id, arm_dir, config, name, mode, approval, deadline):
    suite,protocol,review=verify(suite_path)
    if mode=="live" and approval!=digest(suite/"outbound-review.json"):
        raise ValueError("Worker approval mismatch")
    case=suite/case_id
    task=AgentTask.model_validate(prior.read_json(case/"task.json"))
    if mode=="simulate":
        client=FixtureClient([fixture_reply(batch) for batch in prior.read_json(case/"offline-actions.json")])
    elif mode=="live":
        client=prior.OpenAICompatibleProvider(prior.live_config())
    else:
        raise ValueError("Unknown worker mode")
    execute_arm(case,task,protocol,review["cases"][case_id]["first_requests"][name],Path(arm_dir),
                Path(config),name,client=client,deadline=float(deadline))


def main():
    if len(sys.argv)>1 and sys.argv[1]=="worker":
        import os
        watchdog=threading.Timer(max(0,float(sys.argv[-1])-monotonic()),lambda:os._exit(124))
        watchdog.daemon=True
        watchdog.start()
        try:
            worker(*sys.argv[2:])
        finally:
            watchdog.cancel()
        return 0
    parser=argparse.ArgumentParser(description=GOAL)
    parser.add_argument("action",choices=("verify","validate","live"))
    parser.add_argument("--suite",type=Path,default=Path("data/v4.5"))
    parser.add_argument("--run-dir",type=Path)
    parser.add_argument("--config-dir",type=Path,default=Path("work/docker-v44"))
    parser.add_argument("--approve-review-sha256")
    args=parser.parse_args()
    if args.action=="verify":
        suite,_,_=verify(args.suite)
        print(digest(suite/"outbound-review.json"))
        return 0
    if not args.run_dir:
        parser.error("--run-dir is required for a run")
    result=run(args.suite,args.run_dir,args.config_dir,simulate=args.action=="validate",
               approval=args.approve_review_sha256)
    print(json.dumps(result,ensure_ascii=False))
    return int(result["status"]!="completed")


if __name__=="__main__":
    raise SystemExit(main())

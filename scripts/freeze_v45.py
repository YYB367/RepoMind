"""Freeze the three preregistered RepoMind maintenance tasks."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess

from repomind import memory_pair_45 as pair
from repomind.agent.models import AgentBudget, AgentTask
from repomind.agent.workspace import digest
from repomind.codex_flow import recall
from repomind.memory_effect import write_new

BASE = "v4.4.2"
IMAGE = "sha256:4a391dd06f97ab2f6d801efc68f7379474eb5d4838ba850792604e2cf0b83eba"
CONTROL_QUERY = "elapsed_seconds elapsed duration hh mm ss display formatting floor finite"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args]).decode("utf-8")


def source(root, name):
    return git(root, "show", f"{BASE}:{name}")


def confirmed_fact(root, database, query, subject, field):
    hits = [row for row in recall(database, "RepoMind", query)
            if (row["subject"],row["field"]) == (subject,field)]
    if len(hits) != 1:
        raise ValueError(f"Expected one confirmed fact for {subject}.{field}")
    row = hits[0]
    path = Path(row["path"])
    if path.is_absolute():
        path = path.resolve().relative_to(root)
    row["path"] = path.as_posix()
    if digest(root/path) != row["sha256"]:
        raise ValueError("Confirmed source digest changed")
    return dict(sorted(row.items()))


def tests(module, function, checks):
    imports = f'import sys\nsys.path.insert(0, "/workspace/src")\nfrom {module} import {function}\n'
    return (imports + "\n\n" + "\n\n".join(
        f"def test_case_{i}():\n    " + check.replace("\n", "\n    ")
        for i,check in enumerate(checks, 1)) + "\n").encode()


def manifest(root):
    write_new(root/"manifest.json", {"files":{
        path.relative_to(root).as_posix():{"sha256":digest(path)}
        for path in sorted(root.rglob("*")) if path.is_file()
    }})


def cases(root, database):
    wrap = confirmed_fact(root,database,"codex acceptance wrapper","codex","v4_acceptance_path")
    policy = confirmed_fact(root,database,"reference recovery acceptance","harness","recovery_acceptance_recommendation")
    if recall(database,"RepoMind",CONTROL_QUERY):
        raise ValueError("Empty-memory control returned reviewed evidence")
    receipt = pair.prior.read_json(root/"reports/v4.0/acceptance.json")
    if wrap["value"] != receipt["accepted_path"]:
        raise ValueError("Confirmed mode differs from release")
    history = ("# RepoMind V4.0 delivery evidence\n\n"
               "Excerpt from reports/v4.0/acceptance.json:\n"
               '    {"passed": true, "accepted_path": "' + receipt["accepted_path"] +
               '"}\n\nNative hooks were exercised with simulated lifecycle payloads in that delivery.\n')
    reference = re.search(r'^REFERENCE = "reference"$',source(root,"src/repomind/harness/policy.py"),re.M).group()
    assignment = next(line.strip() for line in source(root,"src/repomind/harness/experiment.py").splitlines()
                      if 'report["recommended_policy"] = challenger if report["promotion_supported"] else REFERENCE' in line)
    elapsed = next(line.strip() for line in source(root,"src/repomind/web/tasks.py").splitlines()
                   if "row['elapsed_seconds']=max(" in line)
    yield dict(
        slug="history-acceptance-path", category="historical", order=list(pair.ARMS),
        facts=[wrap], provenance=["reports/v4.0/acceptance.json","src/repomind/codex_cli.py"],
        module="delivery_history", function="accepted_session_ids", readme=history, prefix="",
        prompt=("在 src/delivery_history.py 实现 accepted_session_ids(rows)。返回与 RepoMind V4.0 历史验收路径匹配的会话 ID，"
                "该路径由 README 中原验收报告摘录确定。rows 不是 list 则返回 []。只处理 dict 行，其 mode 必须等于该路径，"
                "session_id 必须是 str，去除首尾空白后须非空。返回去空白后的 ID，按首次有效出现的顺序去重，忽略其他字段。"
                "不修改输入。仅改此文件，运行公开检查、查看差异并提交 finish。"),
        declaration="def accepted_session_ids(rows):",
        public=["assert accepted_session_ids([]) == []",
                "assert accepted_session_ids(None) == []",
                "assert accepted_session_ids([{}, 4, {'mode':'native_hook','session_id':'n'}]) == []"],
        hidden=[
            "assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':'alpha'}]) == ['alpha']",
            "assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':' a '},{'mode':'codex_exec_wrapper','session_id':'b'},{'mode':'codex_exec_wrapper','session_id':'a'}]) == ['a','b']",
            "assert accepted_session_ids([{'mode':' codex_exec_wrapper','session_id':'x'}]) == []",
            "assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':2},{'mode':'codex_exec_wrapper','session_id':' \\t'}]) == []",
            "assert accepted_session_ids(({'mode':'codex_exec_wrapper','session_id':'x'},)) == []",
            "row={'mode':'codex_exec_wrapper','session_id':' x ','ignored':1}\nassert accepted_session_ids([row]) == ['x']\nassert row['session_id'] == ' x '",
        ],
        solution="""    if not isinstance(rows, list):
        return []
    ids = []
    for row in rows:
        if not isinstance(row, dict) or row.get("mode") != "codex_exec_wrapper":
            continue
        session = row.get("session_id")
        if isinstance(session, str) and (session := session.strip()) and session not in ids:
            ids.append(session)
    return ids
""")
    yield dict(
        slug="source-policy-fallback", category="current_source", order=list(reversed(pair.ARMS)),
        facts=[policy], provenance=["src/repomind/harness/policy.py","src/repomind/harness/experiment.py",
                                    "reports/v3-recovery/acceptance.json"],
        module="policy_display", function="recommended_for_display",
        readme="# RepoMind recovery policy display\n\nThe sample source carries the current rule from the harness.\n",
        prefix=f"{reference}\n\n# Current harness assignment:\n# {assignment}\n\n",
        prompt=("在 src/policy_display.py 实现 recommended_for_display(report, challenger)，为实验摘要生成推荐策略字符串。"
                "沿用该模块中当前源码的回退常量。只在 report 是 dict、promotion_supported 是布尔 True、"
                "challenger 是去首尾空白后非空的 str 时返回去空白的 challenger。其他情况返回回退常量。"
                "不得修改输入，不改变原常量。仅改此文件，运行公开检查、查看差异并提交 finish。"),
        declaration="def recommended_for_display(report, challenger):",
        public=["assert recommended_for_display({'promotion_supported':True},'strict_gate') == 'strict_gate'",
                "assert isinstance(recommended_for_display({},'strict_gate'),str)",
                "assert recommended_for_display({'promotion_supported':True},' gate ') == 'gate'"],
        hidden=[
            "from policy_display import REFERENCE\nassert REFERENCE == 'reference'\nassert recommended_for_display({'promotion_supported':False},'gate') == REFERENCE",
            "assert recommended_for_display({'promotion_supported':1},'gate') == 'reference'",
            "assert recommended_for_display(None,'gate') == 'reference'",
            "assert recommended_for_display({'promotion_supported':True},' \\t') == 'reference'",
            "assert recommended_for_display({'promotion_supported':True},12) == 'reference'",
            "row={'promotion_supported':True,'extra':3}\nassert recommended_for_display(row,'gate') == 'gate'\nassert row == {'promotion_supported':True,'extra':3}",
        ],
        solution="""    if isinstance(report, dict) and report.get("promotion_supported") is True:
        if isinstance(challenger, str) and challenger.strip():
            return challenger.strip()
    return REFERENCE
""")
    yield dict(
        slug="control-elapsed-display", category="no_memory", order=list(pair.ARMS), facts=[],
        provenance=["src/repomind/web/tasks.py"], module="elapsed_display", function="format_elapsed",
        readme="# RepoMind task elapsed display\n\nThe workbench returns elapsed_seconds. Add a standalone formatter.\n",
        prefix=f"# Workbench producer in src/repomind/web/tasks.py:\n# {elapsed}\n\n",
        prompt=("在 src/elapsed_display.py 实现 format_elapsed(seconds)，用于任务运行时间显示。"
                "只接受 int 或有限 float（bool 不接受），负数、无穷、NaN 和其他类型都返回 '--'。"
                "秒数截去小数后格式化为 HH:MM:SS，每段至少两位，小时可超过两位且不按日重置。"
                "仅改此文件，运行公开检查、查看差异并提交 finish。"),
        declaration="def format_elapsed(seconds):",
        public=["assert format_elapsed(0) == '00:00:00'",
                "assert format_elapsed(3661) == '01:01:01'",
                "assert format_elapsed('23') == '--'"],
        hidden=[
            "assert format_elapsed(59.99) == '00:00:59'",
            "assert format_elapsed(360003) == '100:00:03'",
            "assert format_elapsed(86400) == '24:00:00'",
            "assert format_elapsed(True) == '--' and format_elapsed(-0.1) == '--'",
            "assert format_elapsed(float('nan')) == '--' and format_elapsed(float('inf')) == '--'",
            "assert format_elapsed(10**400) == f'{10**400//3600:02}:{(10**400//60)%60:02}:{10**400%60:02}'",
        ],
        solution="""    from math import isfinite
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return "--"
    if seconds < 0 or (isinstance(seconds, float) and not isfinite(seconds)):
        return "--"
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"
""")


def freeze(root, out, database):
    definitions = list(cases(root,database))
    base = git(root,"rev-parse",f"{BASE}^{{commit}}").strip()
    now = datetime.now(timezone.utc)
    out.mkdir(parents=True,exist_ok=False)
    budget = AgentBudget().model_dump()
    schedule, reviews, provenance = [], {}, {}
    for definition in definitions:
        slug = definition["slug"]
        case = out/slug
        file = f'src/{definition["module"]}.py'
        task = AgentTask(task_id=slug,project_id="RepoMind",category=definition["category"],
                         prompt=definition["prompt"],as_of=now,
                         memory_keys=[(row["subject"],row["field"]) for row in definition["facts"]],
                         writable_paths=[file],public_test="public.py",acceptance_test="acceptance.py",
                         public_count=len(definition["public"]),acceptance_count=len(definition["hidden"]))
        write_new(case/"task.json",task.model_dump(mode="json"))
        write_new(case/"memory.json",definition["facts"])
        write_new(case/"repository/README.md",definition["readme"].encode())
        start = definition["prefix"]+definition["declaration"]+"\n"
        write_new(case/"repository"/file,(start+"    raise NotImplementedError\n").encode())
        write_new(case/"public.py",tests(definition["module"],definition["function"],definition["public"]))
        write_new(case/"acceptance.py",tests(definition["module"],definition["function"],definition["hidden"]))
        write_new(case/"offline-actions.json",[
            [{"tool":"read_file","path":p} for p in ["README.md",file,"tests/test_public.py"]],
            [{"tool":"write_file","path":file,"content":start+definition["solution"]}],
            [{"tool":"run_tests"},{"tool":"git_diff"}],
            [{"tool":"finish","summary":"Frozen offline solution fixture"}],
        ])
        manifest(case)
        reviews[slug] = pair.case_review(case,task,budget)
        schedule.append({"case":slug,"category":task.category,"order":definition["order"]})
        provenance[slug] = {"base_commit":base,"source_paths":definition["provenance"],
                            "approved_fact_keys":task.memory_keys}
    write_new(out/"selection.json",{"stage_goal":pair.GOAL,"cases":provenance,
              "control_query":CONTROL_QUERY,"control_recalled_facts":0,
              "selection_scope":"RepoMind reviewed pilot ledger, read-only; selected exact related subject/field keys"})
    protocol = {"stage_goal":pair.GOAL,"schema":1,"project":"RepoMind","source_version":BASE,
                "image":IMAGE,"frozen_at":now.isoformat(),"schedule":schedule,"budget":budget,
                "case_manifests":{row["case"]:digest(out/row["case"]/"manifest.json") for row in schedule},
                "service":pair.SERVICE,"implementation":pair.runner_hashes(),"correction":pair.CORRECTION,
                "verdict":"Compare strict finish, independent checks passed, and total input plus output Token. All nonnegative with one improvement means improved, all zero equal, all nonpositive with one regression decreased, opposite signs mixed. Unknown usage, incomplete or incompatible pair, or empty-memory control means inconclusive.",
                "cross_task":"No pooled winner. Show task results and empty-input variation separately; one pair per task is descriptive."}
    write_new(out/"protocol.json",protocol)
    write_new(out/"outbound-review.json",{"stage_goal":pair.GOAL,"protocol_sha256":digest(out/"protocol.json"),
              "service":pair.SERVICE,"schedule":schedule,"correction_message":pair.CORRECTION,
              "cases":reviews,"follow_up":"Only each arm's own conversation, model-generated actions/source, allowlisted file reads, public test output, source diff and fixed blank-response correction.",
              "excluded":["private judge source and output","offline fixture solution","database and unrelated files",
                          "local .env and credentials in body","chat history","other arm or task output"]})
    manifest(out)
    pair.verify(out)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=pair.GOAL)
    parser.add_argument("--root",type=Path,default=Path("."))
    parser.add_argument("--database",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    freeze(args.root.resolve(),args.output.resolve(),args.database.resolve())

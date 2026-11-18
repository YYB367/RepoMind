import sys
sys.path.insert(0, "/workspace/src")
from delivery_history import accepted_session_ids


def test_case_1():
    assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':'alpha'}]) == ['alpha']

def test_case_2():
    assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':' a '},{'mode':'codex_exec_wrapper','session_id':'b'},{'mode':'codex_exec_wrapper','session_id':'a'}]) == ['a','b']

def test_case_3():
    assert accepted_session_ids([{'mode':' codex_exec_wrapper','session_id':'x'}]) == []

def test_case_4():
    assert accepted_session_ids([{'mode':'codex_exec_wrapper','session_id':2},{'mode':'codex_exec_wrapper','session_id':' \t'}]) == []

def test_case_5():
    assert accepted_session_ids(({'mode':'codex_exec_wrapper','session_id':'x'},)) == []

def test_case_6():
    row={'mode':'codex_exec_wrapper','session_id':' x ','ignored':1}
    assert accepted_session_ids([row]) == ['x']
    assert row['session_id'] == ' x '

import sys
sys.path.insert(0, "/workspace/src")
from delivery_history import accepted_session_ids


def test_case_1():
    assert accepted_session_ids([]) == []

def test_case_2():
    assert accepted_session_ids(None) == []

def test_case_3():
    assert accepted_session_ids([{}, 4, {'mode':'native_hook','session_id':'n'}]) == []

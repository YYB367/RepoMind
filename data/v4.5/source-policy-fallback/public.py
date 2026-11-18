import sys
sys.path.insert(0, "/workspace/src")
from policy_display import recommended_for_display


def test_case_1():
    assert recommended_for_display({'promotion_supported':True},'strict_gate') == 'strict_gate'

def test_case_2():
    assert isinstance(recommended_for_display({},'strict_gate'),str)

def test_case_3():
    assert recommended_for_display({'promotion_supported':True},' gate ') == 'gate'

import sys
sys.path.insert(0, "/workspace/src")
from policy_display import recommended_for_display


def test_case_1():
    from policy_display import REFERENCE
    assert REFERENCE == 'reference'
    assert recommended_for_display({'promotion_supported':False},'gate') == REFERENCE

def test_case_2():
    assert recommended_for_display({'promotion_supported':1},'gate') == 'reference'

def test_case_3():
    assert recommended_for_display(None,'gate') == 'reference'

def test_case_4():
    assert recommended_for_display({'promotion_supported':True},' \t') == 'reference'

def test_case_5():
    assert recommended_for_display({'promotion_supported':True},12) == 'reference'

def test_case_6():
    row={'promotion_supported':True,'extra':3}
    assert recommended_for_display(row,'gate') == 'gate'
    assert row == {'promotion_supported':True,'extra':3}

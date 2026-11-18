import sys
sys.path.insert(0, "/workspace/src")
from elapsed_display import format_elapsed


def test_case_1():
    assert format_elapsed(0) == '00:00:00'

def test_case_2():
    assert format_elapsed(3661) == '01:01:01'

def test_case_3():
    assert format_elapsed('23') == '--'

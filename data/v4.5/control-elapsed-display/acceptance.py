import sys
sys.path.insert(0, "/workspace/src")
from elapsed_display import format_elapsed


def test_case_1():
    assert format_elapsed(59.99) == '00:00:59'

def test_case_2():
    assert format_elapsed(360003) == '100:00:03'

def test_case_3():
    assert format_elapsed(86400) == '24:00:00'

def test_case_4():
    assert format_elapsed(True) == '--' and format_elapsed(-0.1) == '--'

def test_case_5():
    assert format_elapsed(float('nan')) == '--' and format_elapsed(float('inf')) == '--'

def test_case_6():
    assert format_elapsed(10**400) == f'{10**400//3600:02}:{(10**400//60)%60:02}:{10**400%60:02}'

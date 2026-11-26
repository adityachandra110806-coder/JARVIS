import os
import json

UNUSED_CONST_XYZZY = 5


def f():
    return 1
    x = 2


def g():
    if False:
        pass
    y_unused_local = 3
    # result = compute(value)
    # TODO fix this
    return 0


def g():
    return 2


class K:
    def never_called_method_qqq(self):
        return 1


def _priv(a, b_unused_param):
    return a

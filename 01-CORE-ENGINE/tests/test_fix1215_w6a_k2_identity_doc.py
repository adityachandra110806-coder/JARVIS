"""fix1215 W6a K2 item 37 (JV-MNT-1551): core/identity.py states that SEALED
currently has the same validation behavior as STRICT (static docstring test)."""

import re

from core import identity

PHRASE = re.compile(r"SEALED\s+currently\s+has\s+the\s+same\s+validation\s+behavior\s+as\s+STRICT")


def test_mnt1551_module_docstring_states_sealed_equals_strict():
    assert PHRASE.search(identity.__doc__)


def test_mnt1551_validate_docstring_states_sealed_equals_strict():
    assert identity.validate.__doc__ and PHRASE.search(identity.validate.__doc__)

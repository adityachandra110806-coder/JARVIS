"""fix1215 W6a K2 item 35 (JV-GOV-1004): LEGACY, STRICT and SEALED are explicit;
an unknown mode raises instead of falling through to LEGACY."""

import pytest

from core.identity import EntityType, IdMode, InvalidId, new_id, validate

CANON = new_id(EntityType.MISSION)
LEGACY = "mis_old_style_id"


@pytest.mark.parametrize("mode", [object(), "lenient", None, 3])
def test_gov1004_unknown_mode_raises(mode):
    with pytest.raises(ValueError) as info:
        validate(LEGACY, mode=mode)
    assert not isinstance(info.value, InvalidId)


def test_gov1004_supported_modes_unchanged():
    assert validate(CANON, IdMode.LEGACY) == CANON
    assert validate(LEGACY, IdMode.LEGACY) == LEGACY
    assert validate(LEGACY, "legacy") == LEGACY
    for mode in (IdMode.STRICT, IdMode.SEALED):
        assert validate(CANON, mode) == CANON
        with pytest.raises(InvalidId):
            validate(LEGACY, mode)
    with pytest.raises(InvalidId):
        validate("garbage", IdMode.LEGACY)

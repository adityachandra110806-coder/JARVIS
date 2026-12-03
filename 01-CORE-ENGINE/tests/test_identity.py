import pytest

from core.identity import EntityType, IdMode, InvalidId, entity_of, is_canonical, is_legacy, validate


@pytest.mark.parametrize("value", ["mis_0123456789", "mis_abc"])
@pytest.mark.parametrize("suffix", ["\n", "!"])
@pytest.mark.parametrize("mode", list(IdMode))
def test_validate_rejects_invalid_id_suffix(value, suffix, mode):
    with pytest.raises(InvalidId):
        validate(value + suffix, mode)


@pytest.mark.parametrize("value", ["mis_0123456789", "mis_abc"])
@pytest.mark.parametrize("suffix", ["\n", "!"])
def test_identity_helpers_reject_invalid_id_suffix(value, suffix):
    malformed = value + suffix
    assert entity_of(malformed) is None
    assert not is_canonical(malformed)
    assert not is_legacy(malformed)


def test_valid_ids_keep_their_classification_and_entity():
    canonical = "mis_0123456789"
    legacy = "agt_old"
    for mode in IdMode:
        assert validate(canonical, mode) == canonical
    assert validate(legacy, IdMode.LEGACY) == legacy
    for mode in (IdMode.STRICT, IdMode.SEALED):
        with pytest.raises(InvalidId):
            validate(legacy, mode)
    assert is_canonical(canonical)
    assert not is_legacy(canonical)
    assert not is_canonical(legacy)
    assert is_legacy(legacy)
    assert entity_of(canonical) is EntityType.MISSION
    assert entity_of(legacy) is EntityType.AGENT

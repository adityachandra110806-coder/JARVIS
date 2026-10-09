"""Typed uncertain outcome shared without an import cycle."""


class UncertainDispatch(RuntimeError):
    """The action may have run; do not mark its ledger claim FAILED."""

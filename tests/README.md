# Testing the workbench

Run the tests from the engine checkout using the configured Python environment. Point `PYTHONPATH` at this checkout when the installed engine comes from another branch.

```sh
PYTHONPATH="$PWD/src:$PWD/packages/persistent-atp-client/src" python -m pytest -q atp-workbench/tests
```

The suite drives fresh terminal processes, submits literal text to the managed reference receiver, verifies its journal, and exercises recovery across lost result and acknowledgment boundaries. It also checks deadline expiry and workspace isolation. The reference profile reports an unverified result. [Production release criteria](../docs/interface-spec.md#release-acceptance)

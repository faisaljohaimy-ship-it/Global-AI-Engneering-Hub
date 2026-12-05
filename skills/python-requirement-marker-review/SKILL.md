---
name: python-requirement-marker-review
description: Check which exact Python requirement pins apply to explicit target environments under PEP 508. Use for a Python requirements marker or cross-platform dependency selection audit.
license: MIT
---

1. Prepare one approved synthetic JSON fixture with a `requirements` array of exact pins and a `targets` object. For each target include the full named `environment` fields and the independently expected `expected` map from package name to version. Use the sample in `scripts/probe_python_requirement_markers.py` for the environment fields. Specify an empty `extra` when none applies.
2. Run the hash-locked PyPA packaging environment from `tools/python-requirement-markers/requirements.lock` in a read-only sandbox without network:

   ```sh
   "$F1_PACKAGING_PYTHON" -I -B tools/python-requirement-markers/check.py \
     --workspace "$AUTHORIZED_FIXTURE_DIR" targets.json
   ```

3. Report the selected pins for each target. Exit 0 means all targets matched. Exit 1 means selection differed. Exit 2 means the fixture or runtime was invalid. Verify installation and transitive dependency resolution separately.

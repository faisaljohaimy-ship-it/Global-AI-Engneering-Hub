---
name: notebook-serialization-review
description: Validate local Jupyter notebook JSON and schema without executing cells. Use when an engineering request explicitly asks to validate or review the structure of an .ipynb file, a notebook schema, or تسلسل دفتر جوبيتر.
---

# Notebook serialization review

Use only the explicit local `.ipynb` paths named in the engineering request and work from their authorized project root. Run the reviewed notebook validator with its locked environment. Do not run a notebook kernel, execute a cell, convert formats, or write back to a notebook.

```sh
/path/to/locked/notebook-venv/bin/python /path/to/f1/tools/openai-cookbook-notebook-validator/validate_notebooks.py -- example.ipynb
```

A pass means the v4 serialization and schema are valid. A rejection identifies the input and a structural error or validation path. It gives no evidence about outputs, numerical correctness, code safety, or anything dependent on cell execution. Stop if the paths, required runtime, or input scope are unavailable. Keep notebooks and their contents out of runtime evidence.

For a new qualification, use the shipped synthetic acceptance fixture offline. The tool reads regular files under the current directory, writes no files, and uses no account or network access.

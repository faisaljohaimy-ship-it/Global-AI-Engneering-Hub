# Python wheel artifact review

The verifier uses the official PyPA packages `wheel==0.48.0` and
`packaging==26.4`. PyPA's wheel release supplies the RECORD reader under
the [MIT license](https://github.com/pypa/wheel/blob/21c4da4c54c3b354cc22dc7f6f6374ffcd560e84/LICENSE.txt).
The packaging project uses
[Apache-2.0 or BSD-2-Clause](https://github.com/pypa/packaging/blob/19a13d0652ab358ac6be3f069a7fb2f1b304ac73/LICENSE).

Verify these digests before installing the exact wheels in a private location
with `python3 -m pip install --no-index --no-deps --target <runtime> <wheels>`.

- `wheel-0.48.0-py3-none-any.whl` SHA-256 `3217dcc807155e45db462d7ef2431f5ddda0d7273b700d05a67b271ceb1287ab`
- `packaging-26.4-py3-none-any.whl` SHA-256 `81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2`

The verifier streams files directly from the candidate's archive. It checks
digest and size entries, name and version metadata, and wheel tags. The
artifact is never unpacked, installed or executed. Inputs are limited to
8 MiB compressed, 32 MiB expanded and 4,096 entries. Verification
of embedded signatures requires a separate check.

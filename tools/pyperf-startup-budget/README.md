# pyperf startup budget

F1 uses the official PyPI wheels for `pyperf==2.11.0` and its runtime
dependency `psutil==7.2.2` on Linux x86_64. The Python Software Foundation
project distributes [pyperf](https://github.com/psf/pyperf/releases/tag/2.11.0)
under the [MIT license](https://github.com/psf/pyperf/blob/bb4d86e667d207d3236765a4009e7c11dd428508/COPYING).
[psutil](https://github.com/giampaolo/psutil/tree/9eea97dd6f1d16ea33f5144c8925f1ce7a0688e1)
uses the [BSD 3-Clause license](https://github.com/giampaolo/psutil/blob/9eea97dd6f1d16ea33f5144c8925f1ce7a0688e1/LICENSE).

Verify these SHA-256 digests before installing the exact wheels into a private
directory with `python3 -m pip install --no-index --no-deps --target <runtime> <wheels>`.

- `pyperf-2.11.0-py3-none-any.whl` `11c0034bb29a79796417a6e5a7852ff4814a33cce24aeb6d268676c3a52dfda6`
- `psutil-7.2.2-cp36-abi3-manylinux2010_x86_64.manylinux_2_12_x86_64.manylinux_2_28_x86_64.whl` `076a2d2f923fd4821644f5ba89f059523da90dc9014e85f8e45a5774ca5bc6f9`

The check uses the unprivileged `pyperf command` path inside a network-isolated
bubblewrap environment. It runs one discarded warm-up and five measured
invocations of an approved Python script. The authorized source and runtime
are mounted read-only, while the timing report goes to a dedicated temporary
directory. The upstream release provides the timer. The F1 probe qualifies
the budget behavior.

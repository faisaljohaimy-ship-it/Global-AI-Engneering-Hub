# Git object byte budget

The adapter uses GitHub's git-sizer `v1.6.0` (MIT) from the Linux x86-64 ZIP, SHA-256 `392d01906c0e787c2bdc9e6e8b172a7e2004cb36c0ae592f15f00fc81bc88862`. It verifies the executable before use. [Pinned publisher source](https://github.com/github/git-sizer/tree/420f73b250a640f6eeb10de62b90834c99f9ef66) · [License](https://github.com/github/git-sizer/blob/420f73b250a640f6eeb10de62b90834c99f9ef66/LICENSE.md) · [Official release](https://github.com/github/git-sizer/releases/tag/v1.6.0)

Use one authorized local checkout with its own `.git` directory. Bubblewrap exposes that metadata read-only and disables network access. The wrapper emits only byte counts from the reachable object graph. It omits file and reference names. The operation runs locally with a timeout and requires no paid service.

# Go module toolchain review

Use the official [Go 1.27.4 Linux x86-64 distribution](https://go.dev/dl/#go1.27.4).
The Go Authors distribute the program under
[BSD-3-Clause](https://github.com/golang/go/blob/7b2881024c95a11ddb86663a616340aa3a88b67f/LICENSE).

- Archive SHA-256 `7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840`
- `go/bin/go` SHA-256 `de0ae3e082ce7599eae4fb69fa2ef1e43b8f31ffd3fce62cdf81930aa9005050`

The adapter verifies the executable and puts it and a bounded copy of the
module file in a network-isolated, read-only scope. The fixed `go mod edit -json`
command parses directives and prints them without editing the file. Go user
configuration, workspaces, the module proxy and automatic toolchain selection
are disabled. This scope does not download dependencies or run Go code.

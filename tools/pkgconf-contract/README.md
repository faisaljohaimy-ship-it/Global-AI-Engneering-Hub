# pkgconf package metadata contract

This adapter uses [pkgconf 3.0.11](https://github.com/pkgconf/pkgconf/releases/tag/pkgconf-3.0.11)
under the [ISC license](https://github.com/pkgconf/pkgconf/blob/f4e5305910aed8100c5b51ec4c73fd8fd1cb73a9/COPYING).
The executable was built from the verified official source archive with
Debian GCC 14.2.0. The release's configure and Makefile targets were run
offline in a private directory.

- Official source archive SHA-256 `a3d4173954eeab43ccc9f48f2fff1dd73ea0303972587ca6d9201f0b4fa6f4ee`
- Reviewed executable SHA-256 `9bffdd1e0b6f181051cb0aea4a48673e4efc12ea29bd3c26f0d64d6fd717f73d`

To reproduce the Linux x86-64 build with that compiler, use
`CFLAGS="-O2 -g0" ./configure --prefix=/tool --disable-shared --enable-static --with-pkg-config-dir=/pc --with-personality-dir=/nonexistent --with-system-libdir=/nonexistent --with-system-includedir=/nonexistent`
and `make -j2 pkgconf` from the review-approved archive. The executable uses
the system C library and links libpkgconf from the pinned source.

The adapter snapshots at most 32 bounded `.pc` files and queries a fixed
private search path in a network-isolated sandbox. It checks configured
version and dependency metadata, with no compiler or linker invocation.

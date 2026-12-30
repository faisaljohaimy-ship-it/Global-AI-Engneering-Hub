# Debian binary package metadata

This check uses [Debian's dpkg-deb 1.22.22](https://github.com/guillemj/dpkg/tree/58e5927f9f2103e94574d92edbd93e41ab93384a) under the [GPL-2.0-or-later license](https://github.com/guillemj/dpkg/blob/58e5927f9f2103e94574d92edbd93e41ab93384a/COPYING). The binary package sources and dependent packages were fetched from the Debian trixie and trixie-security `Packages.xz` indexes. The indexes' digests and byte counts matched the metadata authenticated with the Debian archive keyring. Only runtime members were read from verified packages. No package installer ran.

| Package | Version | Package SHA-256 |
| --- | --- | --- |
| `libbz2-1.0` | `1.0.8-6` | `cba4cda04244b5e481bb15524bc3c983a7d1b6f330013b9b381706a2fcb65310` |
| `dpkg` | `1.22.22` | `3e800c6d75e8e709007ed1c356e5fa8509a75c1694fb0a1183709abc9cfdc1f3` |
| `libmd0` | `1.1.0-2+b1` | `7244ec3839b61fac0c1884fe08aaa040f26e8f1f35f1f5d3482eacefd30d1b44` |
| `libzstd1` | `1.5.7+dfsg-1+deb13u1` | `23a6f8a774d5dceda5f759b4ecdcdd652dfbefbf8271912e6a7ab0ee3250dc75` |
| `zlib1g` | `1:1.3.dfsg+really1.3.1-1+deb13u1` | `8c27c342230503b73dfde629642c3b352e87b554e06d60cf58772f236a305ceb` |
| `liblzma5` | `5.8.1-1+deb13u2` | `b38acab30f295bf1066a6632e31cbd0a1980f2924b38040cda131d5dea5384ec` |

Place one extracted regular file for each name below into the private runtime. Keep `dpkg-deb` executable. The checked paths inside the `.deb` archives are listed in the source-bound F1 qualification record.

| Runtime member | SHA-256 |
| --- | --- |
| `dpkg-deb` | `5346e5fdfdc81d58bbc9d2a3de20ff3738dc479cdb04cc52b91503cbb13440eb` |
| `libbz2.so.1.0` | `c630f057efedc12f848710d71f40283895591e5b4608539f387895c64e0553da` |
| `libmd.so.0` | `1c8c51474c0eb67dabd9f1605097eb58195cdabef64427ae17cfcd2053c37479` |
| `libzstd.so.1` | `2b6086dc619ad12d716a5a6a6cec162b7ff9a71bd772b1d07b51751c503afefd` |
| `libz.so.1` | `6c13931760210e8b391b63a337dfe4071346c4ad6e3827694edb7b6989bb16dd` |
| `liblzma.so.5` | `7ca392e92ebb94b6f8ee094cbd5243185e4452377b94acc657f7ba8c8f9dda2c` |

`dpkg-deb --ctrl-tarfile` reads the binary package's bounded plain or gzip control stream. The verifier compares that stream with the bounded preflight copy, then reads the `control` record in memory. It does not install a package, extract archive members to disk, load source package patches, or run maintainer scripts. Run the synthetic fixtures in a read-only, no-network sandbox:

```sh
python3 -I -B scripts/probe_debian_package_metadata.py "$F1_DPKG_RUNTIME"
```

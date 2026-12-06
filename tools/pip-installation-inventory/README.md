# pip installed distribution inventory

Use the [official pip 26.3 wheel](https://pypi.org/project/pip/26.3/), distributed
under the [MIT license](https://github.com/pypa/pip/blob/191854fba83d1c69534f974564af85632372d995/LICENSE.txt)
by the pip developers. F1 privately loads the exact wheel with SHA-256
`f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13`.

The check copies only bounded installed `.dist-info/METADATA` files to a
read-only sandbox and uses fixed `pip inspect --path` with no network or
project imports. It reports normalized names and exact versions rather than
arbitrary metadata or installation paths. The acceptance fixture installs
two checksum-verified pure wheels into disposable local storage. No source
builds or candidate package code run during inspection.

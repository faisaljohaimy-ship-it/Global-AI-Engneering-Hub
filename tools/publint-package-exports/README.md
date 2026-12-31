# publint package exports review

F1 uses the published `publint@0.3.25` package without vendoring its code.
Bjorn Lu and publint contributors distribute it under the
[MIT license](https://github.com/publint/publint/blob/b994a0309546495255242d0d047293d3d2f08a13/LICENSE).
The [upstream release](https://github.com/publint/publint/releases/tag/publint%400.3.25)
provides the CLI and package. The F1 probe independently checks the result
for two disposable packages.

Install an exact version with lifecycle scripts disabled in a private
directory, retain the exact approved lock outside the F1 tree, and audit
that lock. The reviewed package integrity is
`sha512-WMMbn/d7JqRlfXQL/JUI4n5skC8cJ5WVr8/wT5mmiYWkUdENkZr1I5rgs2+dQPVRgoJd+JRYtB46MTsuDylw9g==`.

Use the `--pack npm` mode in a read-only network-isolated sandbox.
The reviewed pack helper invokes `npm pack --json --dry-run
--ignore-scripts`. No registry credentials are required.

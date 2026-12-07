# Ninja target inventory

Use the official [Ninja v1.13.2 Linux x86-64 release](https://github.com/ninja-build/ninja/releases/tag/v1.13.2).
The Ninja project uses the [Apache-2.0 license](https://github.com/ninja-build/ninja/blob/3441b633c2fe2c494e958780ba0f4227b1327634/COPYING).

- Archive SHA-256 `5749cbc4e668273514150a80e387a957f933c6ed3f5f11e03fb30955e2bbead6`
- Executable SHA-256 `607e668f90dd6cd82e1a42ae572647ad1b1fd43063964295b9547836d8c15d99`

The adapter runs only `ninja -t targets all` against one bounded read-only
manifest snapshot in a network-isolated sandbox. It rejects include and
subninja directives and passes no recipe commands for execution. The fixture
proves that even a would-be manifest regeneration recipe is not run.

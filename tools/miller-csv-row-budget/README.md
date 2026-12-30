# CSV row budget

This adapter uses Miller `v6.23.1` by John Kerl (BSD-2-Clause). The reviewed Linux x86-64 release archive has SHA-256 `498de90c308618aac0b4d5197c35c954f339e33d6cd574c945530a2c7054f027`. The wrapper also verifies the exact executable before use. [Pinned publisher source](https://github.com/johnkerl/miller/tree/09f30e23e4fc62aa83def7d3771a21825ce1b2ae) · [License](https://github.com/johnkerl/miller/blob/09f30e23e4fc62aa83def7d3771a21825ce1b2ae/LICENSE.txt) · [Official release](https://github.com/johnkerl/miller/releases/tag/v6.23.1)

Provide one authorized CSV export and a maximum data-row count. The wrapper sends bounded bytes to the fixed `mlr --norc --csv count` command in Bubblewrap, with no network, credentials, or project mount. The result reports a count, excluding the header. A nonzero result distinguishes a budget miss (`1`) from unusable input or setup (`2`). It makes no paid service requests.

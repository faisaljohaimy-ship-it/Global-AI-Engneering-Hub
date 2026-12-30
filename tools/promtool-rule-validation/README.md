# Local Prometheus rule validation

Check one authorized UTF-8 YAML file containing Prometheus alerting or recording rules. The adapter binds the verified static `promtool` executable read-only in a Bubblewrap sandbox, feeds a private read of the file through stdin and prints a rule count or a sanitized diagnostic. It uses `check rules --lint=none` for rule syntax and schema.

Use the publisher's Prometheus `v3.16.0` Linux amd64 release archive. Check archive SHA-256 `68727009472a2c02e1ff7f062fd5b3e637285bffc8fc2d340c76fb449d6e0f34` and extract only `prometheus-3.16.0.linux-amd64/promtool` into private storage. Give the file read-only executable permissions such as `0500`. The adapter requires binary SHA-256 `a3c953f444da51b0f1198a11e136715a522bbe003c288b7c27e5007be3780267`. Retain the publisher license and notice.

```sh
python3 -I -B scripts/probe_promtool_rule_validation.py /path/to/read-only/promtool
```

[Official release and checksum](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) · [Pinned rule checker source](https://github.com/prometheus/prometheus/blob/e2e28adeee2c5883d000fc82aca6008cfbf7e96d/cmd/promtool/main.go#L871-L927) · [Alert rule documentation](https://github.com/prometheus/prometheus/blob/e2e28adeee2c5883d000fc82aca6008cfbf7e96d/docs/configuration/alerting_rules.md)

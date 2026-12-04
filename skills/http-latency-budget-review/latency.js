import http from 'k6/http';
import { check } from 'k6';

const target = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})(\/[A-Za-z0-9/_-]*)$/.exec(__ENV.F1_LATENCY_URL ?? '');
if (!target || Number(target[1]) > 65535) {
    throw new Error('F1_LATENCY_URL must be a literal loopback HTTP URL with a port and a simple path');
}
const budget = Number(__ENV.F1_LATENCY_BUDGET_MS);
if (!Number.isInteger(budget) || budget < 10 || budget > 5000) {
    throw new Error('F1_LATENCY_BUDGET_MS must be a whole number from 10 to 5000');
}
const threshold = 'p(95)<' + budget;

export const options = {
    vus: 1,
    iterations: 5,
    thresholds: { http_req_duration: [threshold], checks: ['rate==1'] },
};

export default function () {
    const response = http.get(target[0], { redirects: 0, timeout: '6s' });
    check(response, { 'HTTP 200': (value) => value.status === 200 });
}

export function handleSummary(data) {
    const duration = data.metrics.http_req_duration;
    const checks = data.metrics.checks;
    return {
        stdout: JSON.stringify({
            budget_ms: budget,
            p95_ms: duration.values['p(95)'],
            samples: checks.values.passes + checks.values.fails,
            correct_responses: checks.values.passes,
            threshold_passed: duration.thresholds[threshold].ok,
        }) + '\n',
    };
}

"""The SQA field schedule stays at or below its larger end; notes on two equivalent mutants.

Mutation follow-up to the FIQR campaign recorded for 881cece. Removing the clamp at the end of
`solvers._fields` survived every test although inputs exist that tell it apart: with two ends a few
floats apart, `gamma_start * ratio ** fraction` rounds past the larger end. The first test pins six
such inputs; the second keeps them honest. Every one overshoots above, on a rising schedule: no input
that falls below the smaller end is known (a short unrecorded search found none, which proves
nothing), so the `max(..., low)` half of the clamp is not
shown to be reachable and a mutant removing only that half still survives. The inputs depend on the
platform's `pow`; where it rounds differently the second test fails and says so.

The third test is documentation, not a regression guard: it never calls `solvers`. It records why the
two mutants of the `except OverflowError` branch are equivalent for the ends it lists and up to
2**50 + 1 sweeps. `_positive` puts no upper limit on sweeps, so the branch stays as a guard.
"""
import math
import sys
import unittest

from engineering_os.fiqr import solvers

# (gamma_start, gamma_end, sweeps): without the clamp one interior field leaves [low, high].
CLOSE_ENDS = (
    (0.7546600654111111, 0.7546600654111112, 5),
    (0.8923533384783732, 0.8923533384783735, 10),
    (5.610298434120066, 5.610298434120071, 11),
    (22.51696612851186, 22.51696612851188, 10),
    (1.0491663829325689e-159, 1.0491663829325692e-159, 9),
    (8.529604490064102e+247, 8.529604490064104e+247, 9),
)


class FieldScheduleBoundsTests(unittest.TestCase):
    def test_every_field_lies_between_the_two_ends(self):
        for start, end, sweeps in CLOSE_ENDS:
            for first, last in ((start, end), (end, start)):
                with self.subTest(start=first, end=last, sweeps=sweeps):
                    fields = list(solvers._fields(first, last, sweeps))
                    self.assertEqual(len(fields), sweeps)
                    self.assertEqual((fields[0], fields[-1]), (first, last))
                    low, high = min(first, last), max(first, last)
                    self.assertTrue(all(low <= field <= high for field in fields), fields)

    def test_the_inputs_above_leave_the_ends_without_the_clamp(self):
        # The cases are only worth keeping while the unclamped formula still leaves the ends.
        for start, end, sweeps in CLOSE_ENDS:
            ratio = end / start
            raw = [start * ratio ** (step / (sweeps - 1)) for step in range(1, sweeps - 1)]
            with self.subTest(start=start, end=end, sweeps=sweeps):
                self.assertTrue(any(field > end for field in raw), raw)  # above the larger end

    def test_note_the_log_domain_exponent_stays_at_or_below_the_larger_logarithm(self):
        # Documents an equivalent mutant; it re-types the expression of `_fields` and cannot fail on
        # an edit there. `exp` overflows only above log(largest float). An interior exponent is
        # L + f * (H - L) with 0 < f < 1. Falling schedule (H < L): the added term is at most 0 and
        # rounding is monotone, so the sum is at most L. Rising schedule: the sum can round above H
        # only if (1 - f) * (H - L) is below the rounding error, a few times 2**-43; this branch
        # runs only when H - L is above about 708, so 1 - f must be below about 2**-52 (a margin
        # of a few times, not orders of magnitude), and
        # f = (n - 2) / (n - 1) is at most 1 - 2**-50 for n up to 2**50 + 1 sweeps. The exponent is
        # monotone in f and (n - 2) / (n - 1) grows with n, so the last interior step at
        # 2**50 + 1 sweeps bounds every smaller count and every other step.
        largest, smallest = sys.float_info.max, math.ulp(0.0)
        ceiling = math.log(largest)
        self.assertTrue(math.isfinite(math.exp(ceiling)))  # the ceiling itself does not overflow
        for start, end in ((smallest, largest), (sys.float_info.min, largest), (1e-10, largest),
                           (largest, smallest), (largest, 1e-10)):
            ratio = end / start
            self.assertFalse(sys.float_info.min <= ratio <= sys.float_info.max)  # the log-domain branch
            low, high = math.log(start), math.log(end)
            for power in range(2, 51):
                for sweeps in (2 ** power, 2 ** power + 1):
                    for step in (1, sweeps - 2):
                        fraction = step / (sweeps - 1)
                        with self.subTest(start=start, end=end, sweeps=sweeps, step=step):
                            self.assertLessEqual(low + fraction * (high - low), ceiling)


if __name__ == "__main__":
    unittest.main()

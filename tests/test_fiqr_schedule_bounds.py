"""The SQA field schedule stays between its two ends, and its log-domain branch cannot overflow.

Mutation follow-up to the FIQR campaign recorded for 881cece. Removing the clamp at the end of
`solvers._fields` survived every test although inputs exist that tell it apart: with two ends a few
floats apart, `gamma_start * ratio ** fraction` rounds past the nearer end. The first test pins one.

Two more survivors replaced the `OverflowError` branch of the log-domain path. The second test
records why no test can reach that branch: the argument of `exp` is never above the larger end's
logarithm, for every sweep count a run could finish.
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
                self.assertTrue(any(not start <= field <= end for field in raw), raw)

    def test_the_log_domain_exponent_never_passes_the_larger_end(self):
        # `exp` overflows only above log(largest float). Every interior exponent is
        # start + fraction * (end - start) with 0 < fraction < 1, so it stays at or below the
        # larger logarithm unless rounding lifts it, which needs a fraction within one part in
        # 2**50 of 1: a run of more than 2**50 sweeps. Checked at the fractions nearest 0 and 1.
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

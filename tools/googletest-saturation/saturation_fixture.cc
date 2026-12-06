#include <algorithm>
#include <cstdint>
#include <fstream>
#include <limits>

#include "gtest/gtest.h"

namespace {
std::int32_t saturating_add(std::int32_t left, std::int32_t right) {
    auto sum = static_cast<std::int64_t>(left) + right;
    auto lower = static_cast<std::int64_t>(std::numeric_limits<std::int32_t>::min());
    auto upper = static_cast<std::int64_t>(std::numeric_limits<std::int32_t>::max());
    return static_cast<std::int32_t>(std::clamp(sum, lower, upper));
}

TEST(SaturatingAdd, MatchesDeclaredExamples) {
    std::ifstream examples("cases.txt");
    ASSERT_TRUE(examples.is_open());
    std::int32_t left;
    std::int32_t right;
    std::int32_t expected;
    int checked = 0;
    while (examples >> left >> right >> expected) {
        ++checked;
        EXPECT_EQ(saturating_add(left, right), expected) << "example " << checked;
    }
    ASSERT_GT(checked, 0);
    ASSERT_TRUE(examples.eof());
    RecordProperty("examples", checked);
}
}

int main(int argc, char** argv) {
    testing::InitGoogleTest(&argc, argv);
    return RUN_ALL_TESTS();
}

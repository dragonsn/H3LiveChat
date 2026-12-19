// CPU replay of archived render tensors. Run from the repository root.
#include "../tools/live-7-anchor/native/src/models/h3/live_anchor.h"
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <vector>

namespace fs = std::filesystem;
namespace anchor = h3::live_anchor;
constexpr size_t plane = 20 * 32;

std::vector<float> load(const fs::path& file, int t) {
    std::vector<float> x(anchor::channels * t * plane);
    std::ifstream in(file, std::ios::binary);
    if (!in.read(reinterpret_cast<char*>(x.data()), x.size() * sizeof(float)) || in.peek() != EOF)
        throw std::runtime_error("missing or unexpected archive: " + file.string());
    return x;
}

int main() {
    for (const auto scene : {"speech", "studio"}) {
        const auto root = fs::path("qa-records/tela-recursive") / scene;
        const auto first = load(root / "00/01.after.bin", 37);
        if (first != load(root / "00/01.before.bin", 37)) return 1;
        const auto reference = anchor::measure(first, 37);
        for (const auto mode : {"00", "10", "25", "ref00", "ref25"}) {
            const float strength = std::stoi(std::string(mode).substr(std::string(mode).size()-2)) / 100.f;
            float max_error = 0;
            for (int n = 2; n <= 11; ++n) {
                const auto stem = std::to_string(100 + n).substr(1);
                const auto before = load(root / mode / (stem + ".before.bin"), 42);
                const auto expected = load(root / mode / (stem + ".after.bin"), 42);
                auto result = before;
                if (strength > 0) anchor::apply(result, 42, reference, strength);
                for (size_t i = 0; i < result.size(); ++i) {
                    if (!std::isfinite(result[i])) return 2;
                    if (i / plane % 42 < anchor::history && result[i] != before[i]) return 3;
                    max_error = std::max(max_error, std::abs(result[i] - expected[i]));
                }
            }
            std::printf("%s %s segments=10 history=unchanged max_abs_error=%.9g\n",scene,mode,max_error);
            if (max_error > 1e-6f) return 4;
        }
    }
}

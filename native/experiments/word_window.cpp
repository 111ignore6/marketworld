// Standalone C++17 algorithm experiment. No production dependency.
// Same LSB-first integer wire format, including 65-bit deltas.
// g++ -std=c++17 -O3 -Wall -Wextra -Werror word_window.cpp -o word_window
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <random>
#include <stdexcept>
#include <vector>

using U = std::uint64_t;
using B = std::uint8_t;
struct Word {
    U lo, hi;
    bool operator==(const Word& b) const { return lo == b.lo && hi == b.hi; }
};
U mask(unsigned n) { return n >= 64 ? ~U(0) : (U(1) << n) - 1; }

void check(const std::vector<B>& in, std::size_t count, unsigned w) {
    if (w > 65 || count > 16384 || in.size() != (count * w + 7) / 8)
        throw std::invalid_argument("shape");
    unsigned tail = unsigned(count * w % 8);
    if (tail && (in.back() >> tail)) throw std::invalid_argument("padding");
}

std::vector<B> pack(const std::vector<Word>& v, unsigned w) {
    std::vector<B> out((v.size() * w + 7) / 8);
    std::size_t p = 0;
    for (auto x : v)
        for (unsigned j = 0; j < w; ++j, ++p)
            out[p / 8] |= B(((j == 64 ? x.hi : x.lo >> j) & 1) << (p % 8));
    return out;
}

void scalar(const std::vector<B>& in, std::vector<Word>& out, unsigned w) {
    check(in, out.size(), w);
    U lo = 0, hi = 0;
    unsigned used = 0;
    std::size_t p = 0;
    for (auto& x : out) {
        while (used < w) {
            U b = in[p++];
            if (used >= 64) hi |= b << (used - 64);
            else {
                lo |= b << used;
                if (used > 56) hi |= b >> (64 - used);
            }
            used += 8;
        }
        x = {lo & mask(w), w == 65 ? hi & 1 : 0};
        if (w >= 64) { lo = hi >> (w - 64); hi = 0; }
        else if (w) { lo = (lo >> w) | (hi << (64 - w)); hi >>= w; }
        used -= w;
    }
}

U load(const B* p, std::size_t n) {
    U result = 0;
    for (std::size_t i = 0; i < n; ++i) result |= U(p[i]) << (8 * i);
    return result;
}

void window(const std::vector<B>& in, std::vector<Word>& out, unsigned w) {
    check(in, out.size(), w);
    if (w == 0) { std::fill(out.begin(), out.end(), Word{0, 0}); return; }
    std::size_t bit = 0;
    U m = mask(w);
    for (auto& x : out) {
        std::size_t pos = bit / 8;
        unsigned shift = unsigned(bit % 8);
        std::size_t n = in.size() - pos;
        U lo = 0;
        if (n >= 8) {
            std::memcpy(&lo, in.data() + pos, 8);
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
            lo = load(in.data() + pos, 8);
#endif
        } else lo = load(in.data() + pos, n);
        U hi = n > 8 ? load(in.data() + pos + 8, std::min<std::size_t>(2, n - 8)) : 0;
        x = {((lo >> shift) | (shift ? hi << (64 - shift) : 0)) & m,
             w == 65 ? (hi >> shift) & 1 : 0};
        bit += w;
    }
}

volatile U sink = 0;

int main() {
    std::mt19937_64 rng(42);
    for (unsigned w = 0; w <= 65; ++w) {
        for (std::size_t n : {0, 1, 2, 7, 31, 32, 257, 16384}) {
            std::vector<Word> v(n), a(n), b(n);
            for (auto& x : v) x = {rng() & mask(w), w == 65 ? rng() & 1 : 0};
            auto in = pack(v, w);
            scalar(in, a, w);
            window(in, b, w);
            if (a != v || b != v) throw std::runtime_error("value mismatch");
            if (n * w % 8) {
                in.back() |= 128;
                for (auto f : {scalar, window}) {
                    bool bad = false;
                    try { f(in, b, w); }
                    catch (const std::invalid_argument&) { bad = true; }
                    if (!bad) throw std::runtime_error("padding accepted");
                }
            }
        }
    }
    std::cout << "width,scalar_ns_per_value,window_ns_per_value,speedup\n";
    for (unsigned w : {1, 4, 8, 12, 16, 24, 32, 48, 64, 65}) {
        std::vector<Word> v(16384), a(v.size());
        for (auto& x : v) x = {rng() & mask(w), w == 65 ? rng() & 1 : 0};
        auto in = pack(v, w);
        std::array<std::vector<double>, 2> timings;
        for (int rep = 0; rep < 7; ++rep) {
            for (int j = 0; j < 2; ++j) {
                int arm = (rep + j) % 2;
                auto f = arm ? window : scalar;
                auto start = std::chrono::steady_clock::now();
                for (int k = 0; k < 128; ++k) {
                    f(in, a, w);
                    sink = sink ^ a[std::size_t(k)].lo;
                }
                auto elapsed = std::chrono::duration<double, std::nano>(
                    std::chrono::steady_clock::now() - start).count();
                timings[arm].push_back(elapsed / (128 * v.size()));
                if (a != v) throw std::runtime_error("timed mismatch");
            }
        }
        for (auto& t : timings) std::sort(t.begin(), t.end());
        std::cout << w << ',' << timings[0][3] << ',' << timings[1][3]
                  << ',' << timings[0][3] / timings[1][3] << '\n';
    }
}

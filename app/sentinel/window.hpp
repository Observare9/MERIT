#pragma once
#include <array>
#include <cstdint>
#include <cstddef>

// One sensor per window. Inputs use synchronized UTC seconds, not device uptime.
// No heap, radio, GPIO, credentials or model calls. Intended for host tests first.
namespace sentinel {
enum class Receipt { stored, duplicate, conflict, outside };
enum class State { future, due, missing, received, conflict };

template<std::size_t Slots>
class Window {
    static_assert(Slots > 0 && Slots <= 288, "Use at most one day of five-minute samples");
    struct Sample {
        std::uint32_t id = 0;
        std::int32_t value = 0;  // integer hundredths, units set by the caller
        bool seen = false;
        bool conflict = false;
    };
    std::uint64_t start_;
    std::array<Sample, Slots> samples_{};
public:
    static constexpr std::uint64_t interval = 300;
    explicit Window(std::uint64_t start) : start_(start) {}

    Receipt accept(std::uint64_t timestamp, std::uint32_t id, std::int32_t value) {
        if (timestamp < start_) return Receipt::outside;
        const auto elapsed = timestamp - start_;
        if (elapsed % interval || elapsed / interval >= Slots) return Receipt::outside;
        auto& sample = samples_[static_cast<std::size_t>(elapsed / interval)];
        if (sample.seen) {
            if (!sample.conflict && sample.id == id && sample.value == value)
                return Receipt::duplicate;
            sample.conflict = true;
            return Receipt::conflict;
        }
        for (auto& other : samples_) {
            if (other.seen && other.id == id) {
                other.conflict = true;
                sample = {id, value, true, true};
                return Receipt::conflict;
            }
        }
        sample = {id, value, true, false};
        return Receipt::stored;
    }

    State state(std::size_t slot, std::uint64_t now, std::uint32_t graceSeconds) const {
        if (slot >= Slots) return State::conflict;
        const auto offset = slot * interval;
        if (now < start_ || now - start_ < offset) return State::future;
        const auto& s = samples_[slot];
        if (s.conflict) return State::conflict;
        if (s.seen) return State::received;
        return now - start_ - offset < graceSeconds ? State::due : State::missing;
    }
};
}

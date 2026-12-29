#pragma once
#include <array>
#include <cstdint>
#include <cstddef>
#include <limits>

namespace sentinel {
// One owner task and one authenticated sensor per queue. Fresh, nonzero boot
// identity on every new instance. A transport-level PUBACK cannot pop a row.
struct Delivery {
    std::uint64_t boot, sequence, utc;
    std::int32_t hundredths;
};
enum class Push { queued, unsynced, full, invalid_boot, exhausted };

template<std::size_t N = 12>
class Outbox {
    static_assert(N > 0 && N <= 288);
    static constexpr auto ceiling = static_cast<std::uint64_t>(INT64_MAX);
    std::array<Delivery,N> entries_{};
    std::size_t head_=0, count_=0;
    const std::uint64_t boot_;
    std::uint64_t next_=1;
    std::uint32_t lost_=0, unsynced_=0;
    static void bump(std::uint32_t& x) { if (x != UINT32_MAX) ++x; }
public:
    explicit Outbox(std::uint64_t boot) : boot_(boot) {}
    Outbox(const Outbox&) = delete;
    Outbox& operator=(const Outbox&) = delete;
    Push push(std::uint64_t utc, std::int32_t value, bool clock_valid) noexcept {
        if (!boot_ || boot_ > ceiling) return Push::invalid_boot;
        if (next_ > ceiling) return Push::exhausted;
        const auto sequence=next_++;
        if (!clock_valid || !utc || utc > ceiling) { bump(unsynced_); return Push::unsynced; }
        if (count_==N) { bump(lost_); return Push::full; }
        entries_[(head_+count_)%N]={boot_,sequence,utc,value};
        ++count_;
        return Push::queued;
    }
    bool peek(Delivery& out) const noexcept {
        if (!count_) return false;
        out=entries_[head_];
        return true;
    }
    bool committed(std::uint64_t boot,std::uint64_t sequence) noexcept {
        if (!count_ || boot!=boot_ || sequence!=entries_[head_].sequence) return false;
        head_=(head_+1)%N;
        --count_;
        return true;
    }
    std::size_t size() const noexcept { return count_; }
    std::uint32_t overflow() const noexcept { return lost_; }
    std::uint32_t unsynced() const noexcept { return unsynced_; }
};
} // namespace sentinel

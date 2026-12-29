#include "window.hpp"
#include "outbox.hpp"
#include <cstdio>
using namespace sentinel;
#define CHECK(x) do { if (!(x)) { std::printf("Failed at line %d\n",__LINE__); return 1; } } while (0)

int main() {
    constexpr std::uint64_t start = 14 * 3600;
    Window<5> humidity(start);
    CHECK(humidity.accept(start, 1, 6000) == Receipt::stored);
    CHECK(humidity.accept(start+300, 2, 6100) == Receipt::stored);
    CHECK(humidity.accept(start+900, 3, 6300) == Receipt::stored);
    CHECK(humidity.accept(start+900, 3, 6300) == Receipt::duplicate);
    CHECK(humidity.state(2,start+1200,60) == State::missing);
    CHECK(humidity.state(4,start+1199,60) == State::future);
    CHECK(humidity.state(4,start+1200,60) == State::due);
    CHECK(humidity.state(4,start+1259,60) == State::due);
    CHECK(humidity.state(4,start+1260,60) == State::missing);
    CHECK(humidity.accept(start+600,4,6200) == Receipt::stored);
    CHECK(humidity.state(2,start+1260,60) == State::received);
    CHECK(humidity.accept(start+600,4,6100) == Receipt::conflict);
    CHECK(humidity.state(2,start+1260,60) == State::conflict);
    CHECK(humidity.accept(start+1200,3,6300) == Receipt::conflict);
    CHECK(humidity.state(3,start+1260,60) == State::conflict);
    CHECK(humidity.accept(start-1,4,6300) == Receipt::outside);
    CHECK(humidity.accept(start+1,4,6300) == Receipt::outside);
    CHECK(humidity.accept(start+1500,4,6300) == Receipt::outside);
    Delivery d{};
    Outbox<> q(81);
    CHECK(!q.peek(d) && !q.committed(81,1));
    CHECK(Outbox<>(0).push(start,1,true)==Push::invalid_boot);
    CHECK(q.push(start,1,false)==Push::unsynced);
    CHECK(q.push(0,2,true)==Push::unsynced);
    for (int i=0;i<12;++i) CHECK(q.push(start+300ULL*i,i,true)==Push::queued);
    CHECK(q.push(start+3600,12,true)==Push::full);
    CHECK(q.push(start+3900,13,false)==Push::unsynced);
    CHECK(q.size()==12 && q.overflow()==1 && q.unsynced()==3);
    CHECK(q.peek(d) && d.sequence==3 && d.utc==start && d.hundredths==0);
    CHECK(!q.committed(80,3) && !q.committed(81,4));
    CHECK(q.peek(d) && d.boot==81 && d.sequence==3);
    CHECK(q.committed(81,3) && !q.committed(81,3));
    CHECK(q.push(start+4200,14,true)==Push::queued);
    for (unsigned i=4;i<=14;++i) CHECK(q.committed(81,i));
    CHECK(q.peek(d) && d.sequence==17 && d.hundredths==14);
    CHECK(q.committed(81,17) && !q.peek(d));
    Outbox<1> next(82);
    CHECK(next.push(start,6000,true)==Push::queued && !next.committed(81,1));
    CHECK(next.committed(82,1));
    std::printf("Sentinel window + outage replay passed. Five slots %zu bytes, 12 queued readings %zu bytes on this host.\n",sizeof(humidity),sizeof(q));
}

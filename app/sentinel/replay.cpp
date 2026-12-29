// Offline, one authenticated channel simulated by the parent fixture.
#include "outbox.hpp"
#include <cstdio>
#include <cinttypes>
#include <cstring>
#include <cstdlib>
using namespace sentinel;

int main(){
    const auto boot=static_cast<std::uint64_t>(INT64_MAX);
    Outbox<2> queue(boot);
    if (Outbox<1>(boot+1).push(1,1,true)!=Push::invalid_boot) return 1;
    if (queue.push(boot+1,1,true)!=Push::unsynced) return 2;
    if (queue.push(50400,-111,true)!=Push::queued) return 3;
    if (queue.push(50700,6101,true)!=Push::queued) return 4;
    if (queue.push(51000,6900,true)!=Push::full) return 5;
    Delivery d{};
    char line[100]{};
    int attempts=0;
    while (queue.peek(d)) {
        if (++attempts>6) return 6;
        std::printf("{\"boot\":%" PRIu64 ",\"sequence\":%" PRIu64
                    ",\"utc\":%" PRIu64 ",\"hundredths\":%" PRId32 "}\n",
                    d.boot,d.sequence,d.utc,d.hundredths);
        std::fflush(stdout);
        if (!std::fgets(line,sizeof(line),stdin)) return 7;
        if (std::strncmp(line,"lost",4)==0) continue;
        char* tail=nullptr;
        auto incoming=std::strtoull(line,&tail,10);
        auto seq=std::strtoull(tail,nullptr,10);
        const bool accepted=queue.committed(incoming,seq);
        if (accepted!=(attempts>=3)) return 8;
    }
    return (attempts==4 && queue.overflow()==1 && queue.unsynced()==1)?0:9;
}

#include <atomic>
#include <iterator>
#include <memory>
#include <new>
#include "cpu/ppc_ops.h"
#include "kernel/memory.h"

PPC_EXTERN_FUNC(__imp__sub_82B332E8);
PPC_EXTERN_FUNC(__imp__sub_82D639C0);
PPC_EXTERN_FUNC(__imp__sub_82D596D8);

namespace {
// Entity activation loads the same bytecode for every instance of a template.
// Only share the parsed prototype. The guest still creates and runs each closure.
struct ChunkBatch {
    struct Entry {
        uint32_t vm, src, size, offset, proto;
    };
    Entry entries[96];
    uint8_t bytes[128 * 1024];
    uint32_t count, used;
    uint64_t generation;
};

thread_local bool activating;
thread_local std::unique_ptr<ChunkBatch> chunks;
std::atomic<uint64_t> frees;
}  // namespace

PPC_FUNC(sub_82B332E8) {
    const bool outer = activating;
    activating = uint32_t(ctx.lr) == 0x82B65EB8;
    if (chunks) chunks->count = chunks->used = 0;
    __imp__sub_82B332E8(ctx, base);
    activating = outer;
    if (chunks) chunks->count = chunks->used = 0;
}

PPC_FUNC(sub_82D596D8) {
    // The cache owns no guest references. Invalidate before Lua frees any prototype.
    frees.fetch_add(1, std::memory_order_relaxed);
    __imp__sub_82D596D8(ctx, base);
}

PPC_FUNC(sub_82D639C0) {
    const uint32_t vm = ctx.r[3], stream = ctx.r[4], scratch = ctx.r[5];
    if (!activating || uint32_t(ctx.lr) != 0x82D581B4 || stream > mem::kPhysical16m - 20 ||
        PPC_LD32(stream + 8) != 0x82D669B0 || PPC_LD32(stream + 16) != vm)
        return __imp__sub_82D639C0(ctx, base);

    const uint32_t size = PPC_LD32(stream), src = PPC_LD32(stream + 4), data = PPC_LD32(stream + 12);
    if (size < 12 || size > sizeof(ChunkBatch::bytes) || src > mem::kPhysical16m - size ||
        data > mem::kPhysical16m - 8 || scratch > mem::kPhysical16m - 12 ||
        (src < stream + 20 && stream < src + size) || (src < data + 8 && data < src + size) ||
        (src < scratch + 12 && scratch < src + size) || PPC_LD32(data + 4) || PPC_LD32(data) != src)
        return __imp__sub_82D639C0(ctx, base);

    // Comparing the full buffer must not read past the last mapped page on malformed input.
    for (auto p = src & ~(mem::kPage - 1); p < src + size; p += mem::kPage)
        if (!mem::IsCommitted(p)) return __imp__sub_82D639C0(ctx, base);

    if (!chunks) {
        chunks.reset(new (std::nothrow) ChunkBatch{});
        if (!chunks) return __imp__sub_82D639C0(ctx, base);
    }
    auto& cache = *chunks;
    const auto generation = frees.load(std::memory_order_relaxed);
    if (cache.generation != generation) {
        cache.count = cache.used = 0;
        cache.generation = generation;
    }
    for (uint32_t i = cache.count; i; --i) {
        const auto& e = cache.entries[i - 1];
        if (e.vm != vm || e.src != src || e.size != size || std::memcmp(cache.bytes + e.offset, base + src, size))
            continue;
        // A white flip can make the prototype dead before the sweep frees it.
        const auto white = PPC_LD8(PPC_LD32(vm + 16) + 20) & 3;
        if ((white != 1 && white != 2) || PPC_LD8(e.proto + 4) != 9 || (PPC_LD8(e.proto + 5) & 3) != white) break;
        PPC_ST32(stream, 0);
        PPC_ST32(stream + 4, src + size);
        ctx.r[3] = e.proto;
        return;
    }

    // Snapshot before parsing. A protected error can leave the reservation unused.
    if (cache.count == std::size(cache.entries) || size > sizeof(cache.bytes) - cache.used)
        return __imp__sub_82D639C0(ctx, base);
    const auto offset = cache.used;
    cache.used += size;
    std::memcpy(cache.bytes + offset, base + src, size);
    __imp__sub_82D639C0(ctx, base);
    const uint32_t proto = ctx.r[3];
    if (!proto || generation != frees.load(std::memory_order_relaxed) || PPC_LD32(stream) ||
        PPC_LD32(stream + 4) != src + size || cache.used != offset + size ||
        std::memcmp(cache.bytes + offset, base + src, size)) return;
    cache.entries[cache.count++] = {vm, src, size, offset, proto};
}

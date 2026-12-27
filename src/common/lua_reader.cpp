#include "cpu/ppc_ops.h"
#include "kernel/memory.h"

PPC_EXTERN_FUNC(__imp__sub_82D65C28);
PPC_EXTERN_FUNC(__imp__sub_82D62D80);

namespace {
template <auto Load>
void CopySwapped(uint8_t* __restrict dst, const uint8_t* __restrict src, uint32_t size) {
    for (uint32_t i = 0; i < size;) {
        const auto field = Load(src + i);
        std::memcpy(dst + i, &field, sizeof(field));
        i += sizeof(field);
    }
}

// The Lua stream holds a remaining byte count and a cursor. Leave refills,
// short reads and the physical memory aliases to the original guest reader.
bool ReadBuffered(uint8_t* base, uint32_t stream, uint32_t dst, uint32_t size, uint32_t width = 1) {
    if (!size) return width == 1 || width == 2 || width == 4 || width == 8;
    if (stream > mem::kPhysical16m - 20 || size > mem::kPhysical16m) return false;
    const auto left = PPC_LD32(stream);
    if (size > left) return false;
    const auto src = PPC_LD32(stream + 4);
    if (src > mem::kPhysical16m - size || dst > mem::kPhysical16m - size ||
        (dst < src + size && src < dst + size) || (dst < stream + 20 && stream < dst + size)) return false;
    switch (width) {
        case 1: std::memcpy(base + dst, base + src, size); break;
        case 2: CopySwapped<ppc_ld16>(base + dst, base + src, size); break;
        case 4: CopySwapped<ppc_ld32>(base + dst, base + src, size); break;
        case 8: CopySwapped<ppc_ld64>(base + dst, base + src, size); break;
        default: return false;
    }
    PPC_ST32(stream + 4, src + size);
    PPC_ST32(stream, left - size);
    return true;
}
}  // namespace

PPC_FUNC(sub_82D65C28) {
    if (!ReadBuffered(base, ctx.r[3], ctx.r[4], ctx.r[5])) return __imp__sub_82D65C28(ctx, base);
    ctx.r[3] = 0;  // no bytes outstanding
}

// The bytecode loader converts whole fields. Unsupported widths and incomplete
// reads must still take the game's protected error path.
PPC_FUNC(sub_82D62D80) {
    const uint32_t loader = ctx.r[3], dst = ctx.r[4], count = ctx.r[5], width = ctx.r[6];
    const uint64_t size = uint64_t(count) * width;
    if (!width || size > UINT32_MAX || loader > mem::kPhysical16m - 20 ||
        (dst < loader + 20 && loader < dst + size)) return __imp__sub_82D62D80(ctx, base);
    const auto field = PPC_LD32(loader + 16) ? width : 1u;
    if (!ReadBuffered(base, PPC_LD32(loader + 4), dst, uint32_t(size), field)) return __imp__sub_82D62D80(ctx, base);
    // The guest's 8-byte loop leaves the fourth source byte of the last field in r3.
    ctx.r[3] = field == 8 && count ? PPC_LD8(dst + size - 4) : 0;
}

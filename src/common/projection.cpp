#include "cpu/ppc_ops.h"
#include "core/log.h"
#include "pc.h"
#include "view.h"
#include <cmath>

// 82AEEA7C passes the WET camera's perspective frustum (+288). The other
// calls to this setter include animation and script-owned projections.
void WetPerspective(PPCContext& ctx, uint8_t* base) {
    using namespace wet::view;
    if (uint32_t(ctx.lr) != 0x82AEEA80 || !wet::pc::InGame()) return;
    const auto dst = uint32_t(ctx.r[3]);
    if (dst < 0x10120 || (dst & 15) || PPC_LD32(dst - 288) != 0x822DAAC4 ||
        PPC_LD32(dst - 160) != 0x8230C8DC || ctx.f[3] != Native) return;

    // 82D39D00 builds m11 = 2 * focal length / frame height and m00 = m11 / aspect.
    // 8290D854 consumes that same matrix for culling. Scale the temporary
    // height only, preserving authored zoom and the original near/far planes.
    const float aspect = Aspect(), scale = FovScale();
    if (!(aspect >= 4.f / 3 && aspect <= 32.f / 9 && scale >= 0.75f && scale <= 1.5f)) return;
    const float height = float(ctx.f[2] * scale * (aspect < Native ? Native / aspect : 1.f));
    if (!std::isfinite(height) || height <= 0.f) return;
    ctx.f[2] = height;
    ctx.f[3] = aspect;
    Activate(aspect);
#ifdef WET_REPLAY
    static thread_local unsigned count;
    if (++count == 1 || !(count % 60)) {
        LOGR("WET projection: #%u dst %08X focal %.5f height %.5f aspect %.6f extent %.2f near %.5f far %.5f",
             count, dst, ctx.f[1], height, aspect, scale, ctx.f[4], ctx.f[5]);
    }
#endif
}

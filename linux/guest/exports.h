#pragma once

// Use the host's libc ABI. PPC_GAME_CODE selects the Windows DLL ABI.
#include "cpu/ppc_ops.h"

// Keep each __imp__ body in the guest. Host overrides interpose on its weak alias.
#undef PPC_HOST_EXPORT
#undef PPC_WEAK_FUNC
#define PPC_HOST_EXPORT __attribute__((visibility("protected")))
#define PPC_WEAK_FUNC(name, impl) \
    extern "C" __attribute__((weak, alias(#impl), visibility("default"))) \
    void name(PPCContext& __restrict ctx, uint8_t* base);

#include "gpu/shader_object.h"

#include <algorithm>
#include <unordered_map>

#include "core/log.h"
#include "gpu/backend.h"
#include "gpu/compiler.h"

namespace gpu {
namespace {

// The title can recreate the same program at a new guest address on every load.
// Its Direct3D holds the lock while creating shaders.
std::unordered_multimap<uint64_t, std::unique_ptr<Shader>> g_shaders;
std::unordered_map<uint64_t, PreparedShader> g_prepared;

}  // namespace

void RegisterPreparedShader(PreparedShader shader) {
    const auto hash = Hash64(shader.code.data(), shader.code.size() * 4);
    g_prepared.emplace(hash, std::move(shader));
}

Shader* NewShader(ShaderStage stage, const uint32_t* code, size_t dwords, std::string& hlsl) {
    const auto hash = Hash64(code, dwords * 4);
    auto [first, last] = g_shaders.equal_range(hash);
    for (; first != last; ++first) {
        auto* s = first->second.get();
        if (s->stage == stage && s->code.size() == dwords && std::equal(s->code.begin(), s->code.end(), code)) {
            hlsl.clear();
            return s;
        }
    }
    auto s = std::make_unique<Shader>();
    s->stage = stage;
    s->code.assign(code, code + dwords);
    s->hash = hash;
    auto it = g_prepared.find(s->hash);
    if (it != g_prepared.end() && it->second.stage == stage && it->second.code == s->code) {
        s->prepared = &it->second;
        s->info = s->prepared->info;
        hlsl.clear();
    } else {
        hlsl = TranslateShader(stage, code, dwords, ShaderOptions{}, s->info);
    }
    if (s->info.unknown) LOGR("shader: %u instructions not understood", s->info.unknown);
    if (s->info.memexport) LOGR("shader: memory export left out");
    return g_shaders.emplace(hash, std::move(s))->second.get();
}

void ForEachShader(const std::function<void(Shader&, const std::string& hlsl)>& f) {
    for (const auto& [hash, s] : g_shaders) {
        ShaderInfo info;
        f(*s, TranslateShader(s->stage, s->code.data(), s->code.size(), ShaderOptions{}, info));
    }
}

Shader* Backend::CreateShader(ShaderStage stage, const uint32_t* code, size_t dwords) {
    std::string hlsl;
    Shader* s = NewShader(stage, code, dwords, hlsl);
    Adopt(*s, hlsl);
    return s;
}

}  // namespace gpu

#include "gpu/shader_object.h"

#include <unordered_map>

#include "core/log.h"
#include "gpu/backend.h"
#include "gpu/compiler.h"

namespace gpu {
namespace {

std::vector<std::unique_ptr<Shader>> g_shaders;  // the title's Direct3D makes them under its lock
std::unordered_map<uint64_t, PreparedShader> g_prepared;

}  // namespace

void RegisterPreparedShader(PreparedShader shader) {
    const auto hash = Hash64(shader.code.data(), shader.code.size() * 4);
    g_prepared.emplace(hash, std::move(shader));
}

Shader* NewShader(ShaderStage stage, const uint32_t* code, size_t dwords, std::string& hlsl) {
    auto s = std::make_unique<Shader>();
    s->stage = stage;
    s->code.assign(code, code + dwords);
    s->hash = Hash64(code, dwords * 4);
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
    g_shaders.push_back(std::move(s));
    return g_shaders.back().get();
}

void ForEachShader(const std::function<void(Shader&, const std::string& hlsl)>& f) {
    for (const std::unique_ptr<Shader>& s : g_shaders) {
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

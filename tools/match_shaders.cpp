// Developer-only. Match player-file shader sources to captured HLSL keys.
#include "gpu/compiler.h"
#include "app/app.h"
#include "core/log.h"
#include "../src/common/scene_position.h"
#include <cstdio>
#include <cstring>
#include <fstream>
#include <unordered_map>

// This tool only calls the translator and key functions, never opens a runtime cache.
std::filesystem::path app::ExeDir() { std::abort(); }
void logx::Write(logx::Level, const char*, ...) { std::abort(); }

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    wet::InstallScenePosition();
    std::ifstream source(argv[1], std::ios::binary), meta(argv[2]), cache(argv[3], std::ios::binary);
    std::unordered_map<uint64_t, std::pair<uint64_t, uint64_t>> records;
    uint32_t header[2];
    if (!cache.read((char*)header, 8) || header[0] != 0x4C495844 || header[1] != 2) return 1;
    struct Record { uint64_t key, check; uint32_t size, sum; } r;
    while (cache.peek() != EOF) {
        if (!cache.read((char*)&r, sizeof(r)) || r.size > 16*1024*1024) return 1;
        std::vector<char> data(r.size);
        if (!cache.read(data.data(), data.size())) return 1;
        uint64_t dxil = gpu::Hash64(data.data(), data.size());
        if (uint32_t(dxil) != r.sum) return 1;
        records[r.key] = {r.check, dxil};
    }
    unsigned index = 0;
    while (source.peek() != EOF) {
        std::string hash;
        int vpos, vertex;
        if (!(meta >> hash >> vpos >> vertex) || !source.read((char*)header, 8) ||
            header[0] != unsigned(!vertex) || header[1] % 12 || header[1] > 1024*1024) return 1;
        std::vector<uint32_t> code(header[1] / 4);
        if (!source.read((char*)code.data(), header[1]) ||
            gpu::Hash64(code.data(), header[1]) != std::stoull(hash, nullptr, 16)) return 1;
        auto match = [&](gpu::ShaderOptions options) {
            gpu::ShaderInfo info;
            options.sampler_heap = true;
            auto hlsl = gpu::TranslateShader(gpu::ShaderStage(header[0]), code.data(), code.size(), options, info);
            auto key = gpu::KeyHlsl(hlsl, vertex ? L"vs_6_0" : L"ps_6_0");
            auto it = records.find(key.key);
            if (it != records.end() && it->second.first == key.check && !info.unknown && !info.memexport) {
                std::printf("%u %d %u %016llx %016llx\n", index, options.vpos_reg,
                            unsigned(options.alpha_test), key.key, it->second.second);
                records.erase(it);
            }
        };
        gpu::ShaderOptions options;
        options.vpos_reg = int8_t(vpos);
        match(options);
        if (!vertex) {
            options.alpha_test = true;
            match(options);
        }
        ++index;
    }
    std::fprintf(stderr, "%u input programs, %zu variants unmatched\n", index, records.size());
    return index == 0;
}

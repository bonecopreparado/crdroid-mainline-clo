// SPDX-License-Identifier: Apache-2.0
// Grava shaders pelo disk_cache do Mesa no cache EGL do Android, reabre o cache
// como um processo novo e confere o que volta. Os dois lados são o código real.
#include <memory>
#include <random>
#include <vector>

#include "MultifileBlobCache.h"
extern "C" {
#include "util/disk_cache.h"
}

static std::unique_ptr<android::MultifileBlobCache> multifile;
static std::unique_ptr<android::FileBlobCache> monolithic;

static void put(const void* key, long key_size, const void* value, long value_size) {
    if (multifile) multifile->set(key, key_size, value, value_size);
    else monolithic->set(key, key_size, value, value_size);
}

static long get(const void* key, long key_size, void* value, long value_size) {
    if (multifile) return multifile->get(key, key_size, value, value_size);
    return monolithic->get(key, key_size, value, value_size);
}

// Os limites são os de egl_cache.cpp.
static disk_cache* start(bool multi, const std::string& path) {
    if (multi) multifile = std::make_unique<android::MultifileBlobCache>(1 << 20, 8 << 20, 32 << 20, 4096, path);
    else monolithic = std::make_unique<android::FileBlobCache>(12 << 10, 64 << 10, 2 << 20, path);
    disk_cache* cache = disk_cache_create("FD650", "teste", 0);
    disk_cache_set_callbacks(cache, put, get);
    return cache;
}

static void stop(disk_cache* cache) {
    disk_cache_destroy(cache);
    if (multifile) multifile->finish();
    else monolithic->writeToFile();
    multifile.reset();
    monolithic.reset();
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    bool multi = !strcmp(argv[1], "multifile");
    std::string path = std::string(argv[2]) + "/shaders_cache";

    // 200 shaders de 1 a 60 KiB e 40 de 70 a 399 KiB. O conteúdo não comprime.
    std::mt19937 rng(7);
    std::vector<std::vector<uint8_t>> shaders, keys;
    for (int i = 0; i < 240; i++) {
        shaders.emplace_back((i % 6 ? 1 + rng() % 60 : 70 + rng() % 330) * 1024);
        for (uint8_t& byte : shaders.back()) byte = rng();
    }

    disk_cache* cache = start(multi, path);
    for (const auto& shader : shaders) {
        cache_key key;
        disk_cache_compute_key(cache, shader.data(), shader.size(), key);
        keys.emplace_back(key, key + sizeof(key));
        disk_cache_put(cache, key, shader.data(), shader.size(), nullptr);
        disk_cache_wait_for_idle(cache);
    }
    stop(cache);

    cache = start(multi, path);
    int right[2] = {}, missing[2] = {}, wrong[2] = {};
    for (size_t i = 0; i < shaders.size(); i++) {
        size_t size = 0;
        void* data = disk_cache_get(cache, keys[i].data(), &size);
        bool large = shaders[i].size() > 64 * 1024;
        if (!data) missing[large]++;
        else if (size == shaders[i].size() && !memcmp(data, shaders[i].data(), size)) right[large]++;
        else wrong[large]++;
        free(data);
    }
    stop(cache);

    for (int large = 0; large < 2; large++)
        printf("%-10s %-14s certos %3d, ausentes %3d, trocados %3d\n", argv[1], large ? "acima de 64 KiB" : "até 64 KiB", right[large],
               missing[large], wrong[large]);
    if (wrong[0] + wrong[1]) return 1;
    return multi && missing[0] + missing[1] ? 1 : 0;
}

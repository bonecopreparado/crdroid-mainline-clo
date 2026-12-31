// SPDX-License-Identifier: Apache-2.0
// O mínimo de libbase, liblog e libutils para compilar o cache EGL no host.
#pragma once
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <map>
#include <string>

#define PROP_VALUE_MAX 92
#define GUARDED_BY(x)
#define ATRACE_CALL()
#define ATRACE_NAME(x)
#define ALOGV(...) ((void)0)
#define ALOGD(...) ((void)0)
#define ALOGW(...) ((void)0)
#define ALOGE(...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))

namespace android::base {
inline std::string GetProperty(const std::string&, const std::string& value) {
    return value;
}
template <typename T>
T GetIntProperty(const std::string&, T value) {
    return value;
}
}  // namespace android::base

namespace android {
inline uint32_t JenkinsHashMix(uint32_t hash, uint32_t data) {
    hash += data;
    hash += hash << 10;
    return hash ^ (hash >> 6);
}
inline uint32_t JenkinsHashMixBytes(uint32_t hash, const uint8_t* bytes, size_t size) {
    hash = JenkinsHashMix(hash, size);
    for (size_t i = 0; i < size; i++) hash = JenkinsHashMix(hash, bytes[i]);
    return hash;
}
}  // namespace android

namespace com::android::graphics::egl::flags {}

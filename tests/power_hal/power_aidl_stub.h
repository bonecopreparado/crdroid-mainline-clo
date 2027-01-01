// SPDX-License-Identifier: Apache-2.0
//
// O mínimo da interface IPower v7 para compilar o HAL de exemplo no host, sem o compilador de AIDL.
// Só os nomes que Power.cpp usa. Os limites dos enums seguem hardware/interfaces/power/aidl.
#pragma once

#include <array>
#include <bitset>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <type_traits>
#include <vector>

enum { EX_NONE = 0, EX_ILLEGAL_ARGUMENT = -3, EX_UNSUPPORTED_OPERATION = -7 };

namespace ndk {
class ScopedAStatus {
  public:
    static ScopedAStatus ok() { return ScopedAStatus(EX_NONE); }
    static ScopedAStatus fromExceptionCode(int code) { return ScopedAStatus(code); }
    bool isOk() const { return mCode == EX_NONE; }
    int getExceptionCode() const { return mCode; }

  private:
    explicit ScopedAStatus(int code) : mCode(code) {}
    int mCode;
};

struct SharedRefBase {
    template <class T>
    static std::shared_ptr<T> make() {
        return std::make_shared<T>();
    }
};

template <class T>
class enum_range {
    static constexpr size_t kSize = static_cast<size_t>(T::LAST) + 1;
    static constexpr std::array<T, kSize> kValues = [] {
        std::array<T, kSize> values{};
        for (size_t i = 0; i < kSize; i++) values[i] = static_cast<T>(i);
        return values;
    }();

  public:
    constexpr auto begin() const { return kValues.begin(); }
    constexpr auto end() const { return kValues.end(); }
};
}  // namespace ndk

namespace aidl::android::hardware::common::fmq {
struct SynchronizedReadWrite {};
template <class T, class F>
struct MQDescriptor {};
}  // namespace aidl::android::hardware::common::fmq

namespace aidl::android::hardware::power {
enum class Mode : int32_t { FIRST = 0, FIXED_PERFORMANCE = 3, LAST = 18 };
enum class Boost : int32_t { FIRST = 0, LAST = 5 };
enum class SessionHint : int32_t { FIRST = 0 };
enum class SessionMode : int32_t { FIRST = 0 };
enum class SessionTag : int32_t { OTHER = 0 };
struct WorkDuration {};
struct SessionConfig {
    int64_t id = 0;
};
struct ChannelMessage {};
struct ChannelConfig {
    common::fmq::MQDescriptor<ChannelMessage, common::fmq::SynchronizedReadWrite> channelDescriptor;
    std::optional<common::fmq::MQDescriptor<int8_t, common::fmq::SynchronizedReadWrite>>
            eventFlagDescriptor;
    int32_t readFlagBitmask, writeFlagBitmask;
};
struct CompositionData {};
struct CompositionUpdate {};
struct CpuHeadroomParams {};
struct CpuHeadroomResult {};
struct GpuHeadroomParams {};
struct GpuHeadroomResult {};
struct SupportInfo {
    bool usesSessions;
    int64_t modes, boosts, sessionHints, sessionModes, sessionTags;
    struct {
        bool isSupported, disableGpuFences;
        int32_t maxBatchSize;
        bool alwaysBatch;
    } compositionData;
    struct {
        bool isCpuSupported, isGpuSupported;
        int32_t cpuMinIntervalMillis, gpuMinIntervalMillis;
    } headroom;
};

struct IPowerHintSession {
    using S = ndk::ScopedAStatus;
    virtual ~IPowerHintSession() = default;
    virtual S updateTargetWorkDuration(int64_t) = 0;
    virtual S reportActualWorkDuration(const std::vector<WorkDuration>&) = 0;
    virtual S pause() = 0;
    virtual S resume() = 0;
    virtual S close() = 0;
    virtual S sendHint(SessionHint) = 0;
    virtual S setThreads(const std::vector<int32_t>&) = 0;
    virtual S setMode(SessionMode, bool) = 0;
    virtual S getSessionConfig(SessionConfig*) = 0;
};
using BnPowerHintSession = IPowerHintSession;

struct BnPower {
    using S = ndk::ScopedAStatus;
    virtual ~BnPower() = default;
    virtual S setMode(Mode, bool) = 0;
    virtual S isModeSupported(Mode, bool*) = 0;
    virtual S setBoost(Boost, int32_t) = 0;
    virtual S isBoostSupported(Boost, bool*) = 0;
    virtual S createHintSession(int32_t, int32_t, const std::vector<int32_t>&, int64_t,
                                std::shared_ptr<IPowerHintSession>*) = 0;
    virtual S createHintSessionWithConfig(int32_t, int32_t, const std::vector<int32_t>&, int64_t,
                                          SessionTag, SessionConfig*,
                                          std::shared_ptr<IPowerHintSession>*) = 0;
    virtual S getHintSessionPreferredRate(int64_t*) = 0;
    virtual S getSessionChannel(int32_t, int32_t, ChannelConfig*) = 0;
    virtual S closeSessionChannel(int32_t, int32_t) = 0;
    virtual S getSupportInfo(SupportInfo*) = 0;
    virtual S getCpuHeadroom(const CpuHeadroomParams&, CpuHeadroomResult*) = 0;
    virtual S getGpuHeadroom(const GpuHeadroomParams&, GpuHeadroomResult*) = 0;
    virtual S sendCompositionData(const std::vector<CompositionData>&) = 0;
    virtual S sendCompositionUpdate(const CompositionUpdate&) = 0;
};
}  // namespace aidl::android::hardware::power

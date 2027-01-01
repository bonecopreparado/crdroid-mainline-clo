// SPDX-License-Identifier: Apache-2.0
//
// O mínimo de AIDL, binder, libbase e libhardware para compilar o serviço da digital no host.
// Só os nomes que ele usa. Os enums seguem hardware/interfaces/biometrics. O relógio de Util anda
// SPEED vezes mais rápido, e o teste encurta nanosleep() na mesma razão.
#pragma once

#include <time.h>

#include <array>
#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <optional>
#include <ostream>
#include <string>
#include <vector>

constexpr int64_t SPEED = 1000;

// binder
using binder_status_t = int32_t;
enum { STATUS_OK = 0, EX_NONE = 0, EX_ILLEGAL_STATE = -5 };
struct AIBinder {};
struct AIBinder_DeathRecipient {};
inline AIBinder_DeathRecipient* AIBinder_DeathRecipient_new(void (*)(void*)) { return new AIBinder_DeathRecipient; }
inline void AIBinder_DeathRecipient_delete(AIBinder_DeathRecipient* recipient) { delete recipient; }
inline binder_status_t AIBinder_linkToDeath(AIBinder*, AIBinder_DeathRecipient*, void*) { return STATUS_OK; }

namespace ndk {
class ScopedAStatus {
  public:
    static ScopedAStatus ok() { return ScopedAStatus(EX_NONE); }
    static ScopedAStatus fromExceptionCode(int code) { return ScopedAStatus(code); }
    bool isOk() const { return mCode == EX_NONE; }

  private:
    explicit ScopedAStatus(int code) : mCode(code) {}
    int mCode;
};

struct SpAIBinder {
    AIBinder* get() const { return nullptr; }
};

struct SharedRefBase : std::enable_shared_from_this<SharedRefBase> {
    virtual ~SharedRefBase() = default;
    template <class T, class... Args>
    static std::shared_ptr<T> make(Args&&... args) {
        return std::make_shared<T>(std::forward<Args>(args)...);
    }
    template <class T>
    std::shared_ptr<T> ref() { return std::static_pointer_cast<T>(shared_from_this()); }
};
}  // namespace ndk

// libbase
inline std::ostream& nolog() { static std::ostream log(nullptr); return log; }
#define LOG(severity) nolog()
#define PLOG(severity) nolog()

namespace android::base {
struct boot_clock {
    using duration = std::chrono::nanoseconds;
    using time_point = std::chrono::time_point<boot_clock, duration>;
    static time_point now() {
        timespec t;
        clock_gettime(CLOCK_BOOTTIME, &t);
        return time_point(std::chrono::seconds(t.tv_sec) + std::chrono::nanoseconds(t.tv_nsec));
    }
};
inline bool WriteStringToFile(const std::string&, const std::string&) { return true; }
inline bool ReadFileToString(const std::string&, std::string* text) { *text = "1"; return true; }
inline bool ParseInt(const std::string&, int*) { return false; }
inline std::vector<std::string> Split(const std::string&, const std::string&) { return {}; }
}  // namespace android::base

namespace android::internal {
template <class T>
std::string ToString(T value) { return std::to_string(static_cast<int>(value)); }
}  // namespace android::internal

// fingerprint.sysprop
namespace android::fingerprint::samsung::FingerprintHalProperties {
inline std::optional<std::string> type() { return "udfps_optical"; }
inline std::optional<std::string> sensor_location() { return {}; }
inline std::optional<int32_t> max_enrollments_per_user() { return {}; }
inline std::optional<int32_t> screen_off_press_delay() { return {}; }
inline std::optional<bool> supports_gestures() { return {}; }
inline std::optional<bool> force_calibrate() { return {}; }
inline std::optional<bool> uses_percentage_samples() { return {}; }
inline std::optional<bool> cancel_on_enroll_completion() { return {}; }
}  // namespace android::fingerprint::samsung::FingerprintHalProperties

// libhardware
struct __attribute__((packed)) hw_auth_token_t {
    uint8_t version;
    uint64_t challenge, user_id, authenticator_id;
    uint32_t authenticator_type;
    uint64_t timestamp;
    uint8_t hmac[32];
};
struct gatekeeper_device_t;
typedef enum { FINGERPRINT_ERROR = -1, FINGERPRINT_ACQUIRED = 1, FINGERPRINT_TEMPLATE_ENROLLING = 3,
               FINGERPRINT_TEMPLATE_REMOVED = 4, FINGERPRINT_AUTHENTICATED = 5,
               FINGERPRINT_TEMPLATE_ENUMERATING = 6 } fingerprint_msg_type_t;
typedef enum { FINGERPRINT_ERROR_HW_UNAVAILABLE = 1, FINGERPRINT_ERROR_UNABLE_TO_PROCESS,
               FINGERPRINT_ERROR_TIMEOUT, FINGERPRINT_ERROR_NO_SPACE, FINGERPRINT_ERROR_CANCELED,
               FINGERPRINT_ERROR_UNABLE_TO_REMOVE, FINGERPRINT_ERROR_LOCKOUT,
               FINGERPRINT_ERROR_VENDOR_BASE = 1000 } fingerprint_error_t;
typedef enum { FINGERPRINT_ACQUIRED_GOOD, FINGERPRINT_ACQUIRED_PARTIAL, FINGERPRINT_ACQUIRED_INSUFFICIENT,
               FINGERPRINT_ACQUIRED_IMAGER_DIRTY, FINGERPRINT_ACQUIRED_TOO_SLOW, FINGERPRINT_ACQUIRED_TOO_FAST,
               FINGERPRINT_ACQUIRED_VENDOR_BASE = 1000 } fingerprint_acquired_info_t;
struct fingerprint_finger_id_t { uint32_t gid, fid; };
struct fingerprint_msg_t {
    fingerprint_msg_type_t type;
    union {
        fingerprint_error_t error;
        struct { fingerprint_finger_id_t finger; uint32_t samples_remaining; } enroll;
        struct { fingerprint_finger_id_t finger; uint32_t remaining_templates; } enumerated, removed;
        struct { fingerprint_acquired_info_t acquired_info; } acquired;
        struct { fingerprint_finger_id_t finger; hw_auth_token_t hat; } authenticated;
    } data;
};
typedef void (*fingerprint_notify_t)(const fingerprint_msg_t*);

namespace aidl::android::hardware::keymaster {
enum class HardwareAuthenticatorType : int32_t { NONE = 0, FINGERPRINT = 2 };
struct HardwareAuthToken {
    int64_t challenge = 0, userId = 0, authenticatorId = 0;
    HardwareAuthenticatorType authenticatorType{};
    struct { int64_t milliSeconds = 0; } timestamp;
    std::vector<uint8_t> mac;
};
}  // namespace aidl::android::hardware::keymaster

namespace aidl::android::hardware::biometrics::common {
enum class SensorStrength { STRONG = 2 };
enum class DisplayState { UNKNOWN, LOCKSCREEN, NO_UI };
struct ComponentInfo { std::string id, hardware, firmware, serial, software; };
struct CommonProps { int sensorId; SensorStrength strength; int maxEnrollments; std::vector<ComponentInfo> info; };
struct OperationContext { DisplayState displayState{}; };
struct ICancellationSignal : ndk::SharedRefBase { virtual ndk::ScopedAStatus cancel() = 0; };
using BnCancellationSignal = ICancellationSignal;
}  // namespace aidl::android::hardware::biometrics::common

namespace aidl::android::hardware::biometrics {
struct Util {
    static int64_t getSystemNanoTime() {
        timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        return (t.tv_sec * 1000000000LL + t.tv_nsec) * SPEED;
    }
    static bool hasElapsed(int64_t start, int64_t ms) { return (getSystemNanoTime() - start) / 1000000LL > ms; }
};
}  // namespace aidl::android::hardware::biometrics

namespace aidl::android::hardware::biometrics::fingerprint {
using ::ndk::SharedRefBase;
using common::DisplayState;
using common::ICancellationSignal;
using common::OperationContext;
using keymaster::HardwareAuthToken;
enum class AcquiredInfo { UNKNOWN, GOOD, PARTIAL, INSUFFICIENT, SENSOR_DIRTY, TOO_SLOW, TOO_FAST, VENDOR, START };
enum class Error { UNKNOWN, HW_UNAVAILABLE, UNABLE_TO_PROCESS, TIMEOUT, NO_SPACE, CANCELED, UNABLE_TO_REMOVE, VENDOR };
enum class FingerprintSensorType { UNKNOWN, REAR, UNDER_DISPLAY_ULTRASONIC, UNDER_DISPLAY_OPTICAL, POWER_BUTTON, HOME_BUTTON };
struct SensorLocation {
    int sensorLocationX, sensorLocationY, sensorRadius;
    std::string display;
    std::string toString() const { return {}; }
};
struct SensorProps {
    common::CommonProps commonProps;
    FingerprintSensorType sensorType;
    std::vector<SensorLocation> sensorLocations;
    bool gestures, detect, touches, illumination;
    std::optional<int> touchDetection;
};
struct PointerContext { int pointerId; float x, y, minor, major; bool isAod; };

struct ISessionCallback : SharedRefBase {
    ndk::SpAIBinder asBinder() { return {}; }
    virtual void onChallengeGenerated(int64_t) = 0;
    virtual void onChallengeRevoked(int64_t) = 0;
    virtual void onAcquired(AcquiredInfo, int32_t) = 0;
    virtual void onError(Error, int32_t) = 0;
    virtual void onEnrollmentProgress(int32_t, int32_t) = 0;
    virtual void onAuthenticationSucceeded(int32_t, const HardwareAuthToken&) = 0;
    virtual void onAuthenticationFailed() = 0;
    virtual void onLockoutTimed(int64_t) = 0;
    virtual void onLockoutPermanent() = 0;
    virtual void onLockoutCleared() = 0;
    virtual void onEnrollmentsEnumerated(const std::vector<int>&) = 0;
    virtual void onEnrollmentsRemoved(const std::vector<int>&) = 0;
    virtual void onAuthenticatorIdRetrieved(int64_t) = 0;
    virtual void onAuthenticatorIdInvalidated(int64_t) = 0;
    virtual void onSessionClosed() = 0;
};

struct ISession : SharedRefBase {
    using Status = ndk::ScopedAStatus;
    using Cancel = std::shared_ptr<ICancellationSignal>*;
    virtual Status generateChallenge() = 0;
    virtual Status revokeChallenge(int64_t) = 0;
    virtual Status enroll(const HardwareAuthToken&, Cancel) = 0;
    virtual Status authenticate(int64_t, Cancel) = 0;
    virtual Status detectInteraction(Cancel) = 0;
    virtual Status enumerateEnrollments() = 0;
    virtual Status removeEnrollments(const std::vector<int32_t>&) = 0;
    virtual Status getAuthenticatorId() = 0;
    virtual Status invalidateAuthenticatorId() = 0;
    virtual Status resetLockout(const HardwareAuthToken&) = 0;
    virtual Status close() = 0;
    virtual Status onPointerDown(int32_t, int32_t, int32_t, float, float) = 0;
    virtual Status onPointerUp(int32_t) = 0;
    virtual Status onUiReady() = 0;
    virtual Status authenticateWithContext(int64_t, const OperationContext&, Cancel) = 0;
    virtual Status enrollWithContext(const HardwareAuthToken&, const OperationContext&, Cancel) = 0;
    virtual Status detectInteractionWithContext(const OperationContext&, Cancel) = 0;
    virtual Status onPointerDownWithContext(const PointerContext&) = 0;
    virtual Status onPointerUpWithContext(const PointerContext&) = 0;
    virtual Status onContextChanged(const OperationContext&) = 0;
    virtual Status onPointerCancelWithContext(const PointerContext&) = 0;
    virtual Status setIgnoreDisplayTouches(bool) = 0;
};
using BnSession = ISession;

struct BnFingerprint : SharedRefBase {
    virtual ndk::ScopedAStatus getSensorProps(std::vector<SensorProps>*) = 0;
    virtual ndk::ScopedAStatus createSession(int32_t, int32_t, const std::shared_ptr<ISessionCallback>&,
                                             std::shared_ptr<ISession>*) = 0;
};
}  // namespace aidl::android::hardware::biometrics::fingerprint

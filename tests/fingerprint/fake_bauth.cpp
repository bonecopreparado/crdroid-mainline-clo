// SPDX-License-Identifier: Apache-2.0
//
// No lugar da libbauthserver.so da Samsung: guarda o callback e responde a cada toque com o dedo
// que o teste escolheu, a partir de outra thread, como a original faz.
#include "android_stub.h"

#include <atomic>
#include <thread>

static std::atomic<fingerprint_notify_t> sNotify;
std::atomic<uint32_t> fakeFinger{0};
std::atomic<int> fakeCaptures{0}, fakeEnrolls{0}, fakeCancels{0};

void fakeReport(const fingerprint_msg_t& msg) {
    std::thread([&msg] { sNotify.load()(&msg); }).join();
}

extern "C" {
int ss_fingerprint_open(const char*) { return 0; }
int ss_fingerprint_close() { return 0; }
int ss_set_notify_callback(fingerprint_notify_t notify) { sNotify = notify; return 0; }
uint64_t ss_fingerprint_pre_enroll() { return 77; }
int ss_fingerprint_enroll(const hw_auth_token_t*, uint32_t, uint32_t) { fakeEnrolls++; return 0; }
int ss_fingerprint_post_enroll() { return 0; }
uint64_t ss_fingerprint_get_auth_id() { return 1; }
int ss_fingerprint_cancel() { fakeCancels++; return 0; }
int ss_fingerprint_enumerate() { return 0; }
int ss_fingerprint_remove(uint32_t, uint32_t) { return 0; }
int ss_fingerprint_set_active_group(uint32_t, const char*) { return 0; }
int ss_fingerprint_authenticate(uint64_t, uint32_t) { return 0; }
int ss_fingerprint_request(uint32_t cmd, char*, uint32_t, char*, uint32_t, uint32_t param) {
    if (cmd != 22 || param != 2) return 0;  // SEM_REQUEST_TOUCH_EVENT, dedo pronto
    fakeCaptures++;
    fingerprint_msg_t msg{};
    msg.type = FINGERPRINT_AUTHENTICATED;
    msg.data.authenticated.finger.fid = fakeFinger;
    fakeReport(msg);
    return 0;
}
}

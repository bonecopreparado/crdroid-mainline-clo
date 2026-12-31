// SPDX-License-Identifier: Apache-2.0
//
// Bloqueio por tentativas do serviço da digital, visto como o framework o vê: pelo Fingerprint e
// pelos callbacks. Usuários e tempos seguem hardware/interfaces/biometrics/fingerprint/ISession.aidl.
#include "Fingerprint.h"
#include "TokenBridge.h"
#include "TokenSigner.h"

#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <mutex>
#include <thread>

using namespace aidl::android::hardware::biometrics::fingerprint;
using namespace std::chrono_literals;

extern std::atomic<uint32_t> fakeFinger;
extern std::atomic<int> fakeCaptures, fakeEnrolls, fakeCancels;
void fakeReport(const fingerprint_msg_t& msg);

// O serviço guarda dados em /data e dorme de verdade. O teste não precisa de nenhum dos dois.
extern "C" int mkdir(const char*, mode_t) noexcept { return 0; }
extern "C" int nanosleep(const timespec* time, timespec*) {
    const int64_t ns = (time->tv_sec * 1000000000LL + time->tv_nsec) / SPEED;
    const timespec shorter{static_cast<time_t>(ns / 1000000000LL), static_cast<long>(ns % 1000000000LL)};
    return static_cast<int>(syscall(SYS_nanosleep, &shorter, nullptr));
}

static const std::vector<uint8_t> kGoodMac(32, 1);
bool TokenSigner::accept(int32_t, const HardwareAuthToken& token) { return token.mac == kGoodMac; }
bool TokenSigner::sign(int32_t, HardwareAuthToken*) { return true; }
bool TokenBridge::mint(int32_t, uint64_t, hw_auth_token_t*) { return true; }

static int failures = 0;
static void check(bool ok, const char* what) {
    printf("%-5s %s\n", ok ? "OK" : "FALHA", what);
    failures += !ok;
}

struct Callback : ISessionCallback {
    std::mutex lock;
    std::vector<std::string> events;
    int64_t duration = 0;

    void add(const std::string& event) {
        std::lock_guard<std::mutex> guard(lock);
        events.push_back(event);
    }
    int count(const std::string& event) {
        std::lock_guard<std::mutex> guard(lock);
        return static_cast<int>(std::count(events.begin(), events.end(), event));
    }
    void onChallengeGenerated(int64_t) override {}
    void onChallengeRevoked(int64_t) override {}
    void onAcquired(AcquiredInfo, int32_t) override {}
    void onError(Error error, int32_t) override { add("erro " + std::to_string(static_cast<int>(error))); }
    void onEnrollmentProgress(int32_t, int32_t) override {}
    void onAuthenticationSucceeded(int32_t, const HardwareAuthToken&) override { add("aceito"); }
    void onAuthenticationFailed() override { add("recusado"); }
    void onLockoutTimed(int64_t left) override { duration = left; add("bloqueio de 30 s"); }
    void onLockoutPermanent() override { add("bloqueio permanente"); }
    void onLockoutCleared() override { add("liberado"); }
    void onEnrollmentsEnumerated(const std::vector<int>&) override {}
    void onEnrollmentsRemoved(const std::vector<int>&) override {}
    void onAuthenticatorIdRetrieved(int64_t) override {}
    void onAuthenticatorIdInvalidated(int64_t) override {}
    void onSessionClosed() override {}
};

static const std::string kUnable = "erro " + std::to_string(static_cast<int>(Error::UNABLE_TO_PROCESS));
static const std::string kCanceled = "erro " + std::to_string(static_cast<int>(Error::CANCELED));

// Um usuário na tela de bloqueio. Como no framework, trocar de usuário fecha a sessão e abre outra.
struct User {
    std::shared_ptr<Callback> cb = std::make_shared<Callback>();
    std::shared_ptr<ISession> session;
    std::shared_ptr<ICancellationSignal> cancel;

    User(Fingerprint& service, int id) {
        if (service.createSession(0, id, cb, &session).isOk()) session->authenticate(0, &cancel);
    }
    ~User() { if (session) session->close(); }
    void touch(uint32_t finger, int times = 1) {
        fakeFinger = finger;
        for (int i = 0; i < times; i++) {
            session->onPointerDown(0, 0, 0, 0, 0);
            session->onUiReady();
            session->onPointerUp(0);
        }
    }
};

// 30 s do relógio do serviço, com folga.
static void waitLockout() { usleep(1000 * 31000 / SPEED); }

static HardwareAuthToken token(bool good, std::chrono::milliseconds age) {
    HardwareAuthToken t;
    t.challenge = 77;
    t.mac = good ? kGoodMac : std::vector<uint8_t>(32, 2);
    t.timestamp.milliSeconds = std::chrono::duration_cast<std::chrono::milliseconds>(
            ::android::base::boot_clock::now().time_since_epoch() - age).count();
    return t;
}

static std::shared_ptr<Fingerprint> service() { return ndk::SharedRefBase::make<Fingerprint>(); }

int main() {
    {
        auto hal = service();
        User a(*hal, 0);
        a.touch(0, 4);
        check(a.cb->count("recusado") == 4 && a.cb->count("bloqueio de 30 s") == 0, "quatro erros não bloqueiam");
        a.touch(0);
        check(a.cb->count("bloqueio de 30 s") == 1 && a.cb->duration > 0 && a.cb->duration <= 30000, "o quinto bloqueia por até 30 s");
        const int before = fakeCaptures;
        a.touch(9);
        check(fakeCaptures == before && a.cb->count("aceito") == 0, "bloqueado, nem o dedo certo chega ao sensor");
        waitLockout();
        check(a.cb->count("liberado") == 1, "o fim dos 30 s é avisado uma vez");
        a.touch(9);
        check(a.cb->count("aceito") == 1, "depois disso o dedo certo passa");
        a.touch(0, 4);
        check(a.cb->count("recusado") == 9 && a.cb->count("bloqueio de 30 s") == 2, "um acerto zera a contagem");
    }
    {
        auto hal = service();
        { User a(*hal, 0); a.touch(0, 4); }
        { User b(*hal, 10); b.touch(0); check(b.cb->count("bloqueio de 30 s") == 0, "os erros de um usuário não contam para o outro"); }
        User a(*hal, 0);
        a.touch(0);
        check(a.cb->count("bloqueio de 30 s") == 1, "trocar de usuário não zera as tentativas");
    }
    {
        auto hal = service();
        { User a(*hal, 0); a.touch(0, 5); }
        User b(*hal, 10);
        waitLockout();
        b.session->close();
        User a(*hal, 0);
        usleep(20000);
        check(a.cb->count("liberado") == 1, "o bloqueio que venceu em outra sessão é avisado na volta");
        a.touch(9);
        check(a.cb->count("aceito") == 1, "e o dedo certo volta a passar");
    }
    {
        auto hal = service();
        {
            User a(*hal, 0);
            a.touch(0, 5);
            for (int i = 0; i < 15; i++) { waitLockout(); a.touch(0); }
            check(a.cb->count("bloqueio permanente") == 1, "vinte erros bloqueiam até a senha");
            waitLockout();
            a.touch(9);
            check(a.cb->count("aceito") == 0, "esperar não abre o bloqueio permanente");
        }
        User a(*hal, 0);
        a.touch(9);
        check(a.cb->count("aceito") == 0 && a.cb->count("bloqueio permanente") == 1, "nem abrir outra sessão");
        a.session->resetLockout(token(false, 0ms));
        check(a.cb->count("liberado") == 0 && a.cb->count(kUnable) == 1, "token inválido não libera");
        a.session->resetLockout(token(true, 60min));
        check(a.cb->count("liberado") == 0 && a.cb->count(kUnable) == 2, "token de uma hora atrás não libera");
        a.session->resetLockout(token(true, 5s));
        a.touch(9);
        check(a.cb->count("liberado") == 1 && a.cb->count("aceito") == 1, "o token da senha libera");
    }
    {
        auto hal = service();
        User a(*hal, 0);
        a.touch(0, 5);
        usleep(1000 * 10000 / SPEED);
        a.session->resetLockout(token(true, 0ms));
        a.touch(0, 5);
        check(a.cb->count("bloqueio de 30 s") == 2 && a.cb->count("liberado") == 1, "outro bloqueio pode começar antes do fim do primeiro");
        waitLockout();
        check(a.cb->count("liberado") == 2, "e o fim dele também é avisado");
        a.session->generateChallenge();
        a.session->enroll(token(false, 0ms), &a.cancel);
        check(fakeEnrolls == 0 && a.cb->count(kUnable) == 1, "cadastro com token inválido não chega ao sensor");
        a.session->enroll(token(true, 0ms), &a.cancel);
        check(fakeEnrolls == 1, "cadastro com o token da senha chega");
        a.cancel->cancel();
        check(fakeCancels == 1 && a.cb->count(kCanceled) == 1, "cancelar para o sensor e avisa");
    }
    {
        // A biblioteca fala de threads próprias enquanto o framework troca de sessão.
        auto hal = service();
        std::atomic_bool stop{false};
        std::thread library([&stop] {
            fingerprint_msg_t msg{};
            msg.type = FINGERPRINT_ACQUIRED;
            while (!stop) fakeReport(msg);
        });
        for (int i = 0; i < 200; i++) User user(*hal, i % 2 ? 0 : 10);
        stop = true;
        library.join();
        check(true, "a biblioteca pode falar durante a troca de sessão");
    }
    printf("%d falhas\n", failures);
    return failures != 0;
}

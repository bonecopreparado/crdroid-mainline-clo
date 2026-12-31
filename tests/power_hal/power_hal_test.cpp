// SPDX-License-Identifier: Apache-2.0
//
// O que o Power HAL padrão declara ao Android. Ele não tem nada por trás, então não pode declarar
// suporte: cada modo, dica ou sessão declarada vira uma chamada que o framework repete à toa.
#include "Power.h"

#include <cstdio>

using namespace aidl::android::hardware::power;
using aidl::android::hardware::power::impl::example::Power;

static int failures;
static void check(bool ok, const char* what) {
    printf("%-5s %s\n", ok ? "ok" : "FALHA", what);
    failures += !ok;
}

int main() {
    auto power = ndk::SharedRefBase::make<Power>();
    int modes = 0, boosts = 0;
    bool answered = true, supported = true, accepts = true;
    for (Mode mode : ndk::enum_range<Mode>()) {
        answered &= power->isModeSupported(mode, &supported).isOk();
        modes += supported;
        accepts &= power->setMode(mode, true).isOk() && power->setMode(mode, false).isOk();
    }
    for (Boost boost : ndk::enum_range<Boost>()) {
        answered &= power->isBoostSupported(boost, &supported).isOk();
        boosts += supported;
        accepts &= power->setBoost(boost, 0).isOk();
    }
    SupportInfo info;
    answered &= power->getSupportInfo(&info).isOk();
    check(answered && accepts, "responde a toda consulta e aceita toda chamada, como o VTS exige");
    check(modes == 0 && boosts == 0, "não declara modo nem dica");
    check(info.modes == 0 && info.boosts == 0 && !info.usesSessions, "getSupportInfo diz o mesmo");

    int64_t rate = -1;
    check(power->getHintSessionPreferredRate(&rate).getExceptionCode() == EX_UNSUPPORTED_OPERATION,
          "não oferece sessões de dicas");
    std::shared_ptr<IPowerHintSession> session;
    auto status = power->createHintSession(1, 1000, {1}, 1000000, &session);
    check(status.getExceptionCode() == EX_UNSUPPORTED_OPERATION && !session, "recusa abrir sessão");
    // Uma lista vazia é entrada de quem chama. O código original seguia com o ponteiro nulo.
    if (failures == 0) {
        SessionConfig config;
        status = power->createHintSessionWithConfig(1, 1000, {}, 1000000, SessionTag::OTHER,
                                                    &config, &session);
        check(!status.isOk() && !session, "recusa sessão sem threads e não cai");
    } else {
        check(false, "recusa sessão sem threads e não cai (não executado: o original usa ponteiro nulo)");
    }
    printf("%d falha(s)\n", failures);
    return failures != 0;
}

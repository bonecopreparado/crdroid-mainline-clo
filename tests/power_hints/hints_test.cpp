// SPDX-License-Identifier: Apache-2.0
//
// Carrega o powerhint.json do r8q no HintManager de verdade e mede o que chega ao nó: piso pedido,
// expiração, cancelamento, prioridade e volta ao padrão. O nó é um arquivo comum.
#include <android-base/file.h>
#include <android-base/logging.h>
#include <android-base/properties.h>
#include <android-base/strings.h>
#include <perfmgr/HintManager.h>

#include <chrono>
#include <cstdio>
#include <functional>
#include <thread>

using android::perfmgr::HintManager;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

static std::string node;
static int failures;

static void check(bool ok, const std::string& what, const std::string& seen = "") {
    printf("%-5s %s%s%s\n", ok ? "ok" : "FALHA", what.c_str(), seen.empty() ? "" : ": ", seen.c_str());
    failures += !ok;
}

static std::string value() {
    std::string text;
    android::base::ReadFileToString(node, &text);
    return android::base::Trim(text);
}

// Milissegundos até o nó ter o valor, ou -1 se passar do limite.
static long until(const std::string& want, std::chrono::milliseconds limit) {
    auto start = Clock::now();
    while (Clock::now() - start < limit) {
        if (value() == want)
            return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - start).count();
        std::this_thread::sleep_for(1ms);
    }
    return -1;
}

static bool close_to(long ms, long want) {
    return ms >= want - 60 && ms <= want + 250;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    node = argv[2];
    android::base::SetMinimumLogSeverity(android::base::ERROR);

    // Um HAL que morreu no meio de uma dica deixa o piso alto. Quem sobe depois precisa desfazer.
    android::base::WriteStringToFile("60", node);
    HintManager* hm = HintManager::GetFromJSON(argv[1], true);
    if (!hm || !hm->IsRunning()) {
        printf("FALHA o HintManager recusou o arquivo\n");
        return 1;
    }
    check(until("0", 500ms) >= 0, "ao iniciar, desfaz o piso deixado por um HAL que caiu", value());

    for (const char* hint : {"LAUNCH", "INTERACTION", "GAME_LOADING"})
        check(hm->IsHintSupported(hint), std::string("declara ") + hint);
    for (const char* hint : {"SUSTAINED_PERFORMANCE", "FIXED_PERFORMANCE", "GAME", "EXPENSIVE_RENDERING"})
        check(!hm->IsHintSupported(hint) && !hm->DoHint(hint), std::string("não declara ") + hint);
    check(!hm->IsAdpfSupported(), "não declara sessões de dicas");

    hm->DoHint("LAUNCH");
    check(until("60", 200ms) >= 0, "abrir app pede 60%", value());
    std::this_thread::sleep_for(100ms);
    hm->EndHint("LAUNCH");
    check(until("0", 200ms) >= 0, "o app desenhou: volta ao padrão na hora", value());

    hm->DoHint("LAUNCH");
    until("60", 200ms);
    long ms = until("0", 4s);
    check(close_to(ms, 3000), "ninguém encerrou a abertura: expira em 3 s", std::to_string(ms) + " ms");

    hm->DoHint("INTERACTION", 300ms);
    check(until("30", 200ms) >= 0, "tocar pede 30%", value());
    ms = until("0", 2s);
    check(close_to(ms, 300), "sem novo toque, expira em 0,3 s", std::to_string(ms) + " ms");

    // O toque que abre o app chega junto com a dica de abertura.
    hm->DoHint("INTERACTION", 1000ms);
    until("30", 200ms);
    hm->DoHint("LAUNCH");
    check(until("60", 200ms) >= 0, "com as duas, vale o piso maior", value());
    hm->EndHint("LAUNCH");
    check(until("30", 200ms) >= 0, "encerrada a abertura, resta o toque", value());
    check(until("0", 2s) >= 0, "e o toque também expira", value());

    // Chave de comparação A/B, uma por dica.
    android::base::SetProperty("vendor.powerhal.r8q.launch", "false");
    hm->DoHint("LAUNCH");
    check(until("60", 300ms) < 0 && value() == "0", "com a propriedade em false, não escreve", value());
    hm->DoHint("INTERACTION", 300ms);
    check(until("30", 200ms) >= 0, "e as outras dicas continuam", value());
    until("0", 2s);
    android::base::SetProperty("vendor.powerhal.r8q.launch", "true");

    // Desligar a chave com a dica em curso não pode prender o piso.
    hm->DoHint("LAUNCH");
    until("60", 200ms);
    android::base::SetProperty("vendor.powerhal.r8q.launch", "false");
    hm->EndHint("LAUNCH");
    ms = until("0", 4s);
    check(ms >= 0, "chave desligada no meio da dica: o prazo ainda a encerra", std::to_string(ms) + " ms");

    printf("%d falha(s)\n", failures);
    fflush(stdout);
    _exit(failures != 0);
}

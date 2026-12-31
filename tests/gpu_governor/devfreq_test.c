// SPDX-License-Identifier: Apache-2.0
// As funções dos grupos gpu-bandwidth e gpu-turbo, tiradas do kernel, com o resto do driver de mentira.
// O que se prova: quando o pedido de banda sobe e quando volta, e que um ponto turbo nunca entra em
// uso sozinho. Se a GPU ganha com isso, só o aparelho diz.
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef uint64_t u64;
typedef uint32_t u32;

#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define div64_u64(a, b) ((u64)(a) / (u64)(b))
#define HZ_PER_KHZ 1000UL
#define HZ_PER_MHZ 1000000UL
#define kBps_to_icc(x) (x)
#define mutex_lock(l) ((void)(l))
#define mutex_unlock(l) ((void)(l))
#define dev_warn(...) (warnings++)
#define dev_err(...) (warnings++)
#define sysfs_emit(buf, ...) sprintf(buf, __VA_ARGS__)
#define DEV_PM_QOS_MAX_FREQUENCY 1
#define PM_QOS_MAX_FREQUENCY_DEFAULT_VALUE INT_MAX

struct device { int unused; };
struct device_attribute { int unused; };
struct dev_pm_qos_request { int value; };
struct icc_path { u32 peak; int calls, error; };
struct devfreq_dev_status { unsigned long total_time, busy_time, current_frequency; void *private_data; };
struct devfreq_dev_profile { unsigned long *freq_table; int max_state; };
struct devfreq { struct devfreq_dev_profile *profile; };
struct platform_device { struct device dev; };
struct msm_gpu_devfreq {
	struct devfreq *devfreq;
	int lock;
	struct dev_pm_qos_request turbo_limit;
	struct icc_path *bw_path;
	u32 *bw_busy, bw_vote;
	unsigned int bw_streak;
	bool suspended, has_turbo, turbo;
};
struct msm_gpu { struct platform_device *pdev; struct msm_gpu_devfreq devfreq; unsigned long fast_rate; };
struct a6xx_gmu { unsigned long gpu_freqs[16]; int nr_gpu_freqs, current_perf_index; };

static int warnings, limit_khz = INT_MAX;
static struct msm_gpu gpu;

static struct msm_gpu *dev_to_gpu(struct device *dev) { (void)dev; return &gpu; }
static bool has_devfreq(struct msm_gpu *g) { return g->devfreq.devfreq; }
static int dev_pm_qos_read_value(struct device *dev, int type) { (void)dev; (void)type; return limit_khz; }
static int kstrtobool(const char *s, bool *on)
{
	if (*s != '0' && *s != '1')
		return -EINVAL;
	*on = *s == '1';
	return 0;
}
static int icc_set_bw(struct icc_path *p, u32 avg, u32 peak)
{
	(void)avg;
	p->calls++;
	if (p->error)
		return -EIO;
	p->peak = peak;
	return 0;
}
// O teto que vale é o menor pedido, como no PM QoS.
static int dev_pm_qos_update_request(struct dev_pm_qos_request *r, int value)
{
	r->value = value;
	return 1;
}

static bool bw_boost;
#include "msm.h" // sai de run.sh

static int failed, checks;
#define CHECK(ok, ...) do { checks++; if (!(ok)) { failed++; printf("FALHA linha %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static unsigned long table[] = { 305000000, 400000000, 441600000, 490000000, 525000000, 587000000, 670000000 };
static u32 busy[] = { 7216000, 7216000, 7216000, 7216000, 10944000, 0, 0 };
static struct devfreq_dev_profile profile = { table, 7 };
static struct devfreq df = { &profile };
static struct icc_path path;
static struct platform_device pdev;

static void reset(void)
{
	path = (struct icc_path){ 0 };
	gpu = (struct msm_gpu){ .pdev = &pdev, .fast_rate = 587000000 };
	gpu.devfreq = (struct msm_gpu_devfreq){ .devfreq = &df, .bw_path = &path, .bw_busy = busy, .turbo_limit.value = 587000 };
	bw_boost = true;
	limit_khz = INT_MAX;
	warnings = 0;
}

#ifdef HAS_BANDWIDTH
// Uma amostra de 10 ms com esta carga, em porcento, e devolve o pedido que ficou.
static u32 sample(unsigned long mhz10, unsigned long load)
{
	struct devfreq_dev_status s = { .total_time = 10000, .busy_time = load * 100, .current_frequency = mhz10 * 100000 };

	msm_devfreq_update_bw(&gpu, &s);
	return path.peak;
}

static void bandwidth(void)
{
	u32 got = 0;

	reset();
	limit_khz = 525000; // o calor segurou a GPU
	for (int i = 1; i <= 4; i++)
		CHECK(!sample(5250, 95), "subiu na amostra %d, antes de 50 ms", i);
	CHECK(sample(5250, 95) == 10944000, "não subiu na quinta amostra: %u", path.peak);
	CHECK(sample(5250, 80) == 10944000, "entre 75 e 90 por cento tem que manter");
	limit_khz = 490000; // esquentou mais
	CHECK(sample(4900, 95) == 7216000, "mudou de relógio e não de pedido: %u", path.peak);
	limit_khz = 525000;
	CHECK(!sample(4900, 95), "a 490 MHz com teto em 525 ainda há relógio de sobra");
	for (int i = 0; i < 5; i++)
		sample(5250, 95);
	CHECK(!sample(5250, 74), "a carga caiu e o pedido ficou");
	CHECK(!sample(5250, 95) && !sample(5250, 95), "depois de cair, a contagem recomeça");

	reset();
	limit_khz = 525000;
	for (int i = 0; i < 6; i++)
		got = sample(5250, 100);
	limit_khz = 587000; // esfriou: agora há relógio de sobra, e ele traz banda junto
	CHECK(got && !sample(5250, 100), "podia subir de relógio e continuou pedindo banda");
	for (int i = 0; i < 20; i++)
		got |= sample(3050, 100);
	CHECK(!path.peak, "pediu banda no relógio mais baixo com o teto livre");

	reset();
	for (int i = 0; i < 20; i++)
		CHECK(!sample(6700, 100), "o último ponto não tem pedido extra");

	reset();
	limit_khz = 525000;
	for (int i = 0; i < 6; i++)
		sample(5250, 100);
	bw_boost = false; // quem mede desliga no meio
	CHECK(!sample(5250, 100) && !gpu.devfreq.bw_streak, "desligar não devolveu a banda");

	reset();
	limit_khz = 525000;
	path.error = 1;
	for (int i = 0; i < 6; i++)
		sample(5250, 100);
	CHECK(!gpu.devfreq.bw_vote && path.calls == 2, "um pedido recusado não pode contar como aceito: %d chamadas", path.calls);
	path.error = 0;
	CHECK(sample(5250, 100) == 10944000, "não tentou de novo depois da recusa");
	int before = path.calls;
	for (int i = 0; i < 50; i++)
		sample(5250, 100);
	CHECK(path.calls == before, "repetiu o mesmo pedido %d vezes", path.calls - before);

	reset();
	limit_khz = 525000;
	struct devfreq_dev_status none = { .total_time = 0, .busy_time = 0, .current_frequency = 525000000 };
	msm_devfreq_update_bw(&gpu, &none); // amostra sem tempo: não divide por zero
	struct devfreq_dev_status huge = { .total_time = 1UL << 56, .busy_time = 1UL << 56, .current_frequency = 525000000 };
	for (int i = 0; i < 5; i++)
		msm_devfreq_update_bw(&gpu, &huge);
	CHECK(path.peak == 10944000, "contador de 2^56 estourou a conta");

	reset();
	gpu.devfreq.bw_busy = NULL; // DTS sem os valores
	sample(5250, 100);
	CHECK(!path.calls, "sem valores no DTS nada pode mudar");

	// Um milhão de amostras ao acaso: o pedido é zero ou o valor do ponto atual, e nunca sobra.
	reset();
	unsigned int seed = 1;
	int wrong = 0, up = 0;
	for (int i = 0; i < 1000000; i++) {
		static const int LIMITS[] = { 305000, 441600, 490000, 525000, 587000, INT_MAX };
		if (rand_r(&seed) % 64 == 0)
			limit_khz = LIMITS[rand_r(&seed) % 6];
		int top = 6;
		while (top && table[top] / 1000 > (unsigned long)limit_khz)
			top--;
		int level = rand_r(&seed) % 3 ? top : rand_r(&seed) % (top + 1);
		unsigned long load = rand_r(&seed) % 4 ? 90 + rand_r(&seed) % 11 : rand_r(&seed) % 101;
		u32 vote = sample(table[level] / 100000, load);

		wrong += vote && (vote != busy[level] || level != top || load < 75);
		up += !!vote;
	}
	CHECK(!wrong, "%d amostras com pedido fora de lugar", wrong);
	CHECK(up > 1000, "o caso ligado quase não apareceu: %d", up);
	printf("OK    banda: sobe depois de 50 ms saturada e sem relógio de sobra, volta na hora\n");
}

#endif

#ifdef HAS_TURBO
static void turbo(void)
{
	struct device_attribute a = { 0 };
	char text[8];

	reset();
	turbo_show(NULL, &a, text);
	CHECK(!strcmp(text, "0\n"), "ligado de fábrica: %s", text);
	CHECK(turbo_store(NULL, &a, "1", 1) == 1 && gpu.devfreq.turbo_limit.value == INT_MAX, "não liberou o teto");
	CHECK(warnings == 1, "liberar tem que deixar rastro no log");
	msm_devfreq_leave_turbo(&gpu); // a GPU travou
	CHECK(gpu.devfreq.turbo_limit.value == 587000 && !gpu.devfreq.turbo, "travou e continuou com turbo");
	CHECK(gpu.devfreq.suspended, "mudou o relógio de uma GPU que não responde");
	warnings = 0;
	gpu.devfreq.suspended = false;
	msm_devfreq_leave_turbo(&gpu); // travou de novo, já sem turbo
	CHECK(!warnings && !gpu.devfreq.suspended, "mexeu em uma GPU sem turbo");
	CHECK(turbo_store(NULL, &a, "x", 1) == -EINVAL && !gpu.devfreq.turbo, "aceitou texto inválido");
	turbo_store(NULL, &a, "1", 1);
	turbo_store(NULL, &a, "0", 1);
	CHECK(gpu.devfreq.turbo_limit.value == 587000, "desligar à mão não devolveu o teto");

	// O índice em que a GMU liga a GPU: a posição 0 é a GPU desligada.
	struct { unsigned long fast; int count; unsigned long freqs[8]; int want; } boots[] = {
		{ 587000000, 8, { 0, 305000000, 400000000, 441600000, 490000000, 525000000, 587000000, 670000000 }, 6 },
		{ 670000000, 8, { 0, 305000000, 400000000, 441600000, 490000000, 525000000, 587000000, 670000000 }, 7 },
		{ 525000000, 8, { 0, 305000000, 400000000, 441600000, 490000000, 525000000, 587000000, 670000000 }, 5 },
		{ 305000000, 2, { 0, 305000000 }, 1 },
		{ 100000000, 2, { 0, 305000000 }, 1 }, // tabela sem ponto abaixo do limite: nunca cai no desligado
	};
	for (unsigned int i = 0; i < sizeof(boots) / sizeof(boots[0]); i++) {
		struct a6xx_gmu gmu = { .nr_gpu_freqs = boots[i].count };

		memcpy(gmu.gpu_freqs, boots[i].freqs, sizeof(boots[i].freqs));
		gpu.fast_rate = boots[i].fast;
		first_index(&gmu, &gpu);
		CHECK(gmu.current_perf_index == boots[i].want, "caso %u: ligou no índice %d", i, gmu.current_perf_index);
	}
	printf("OK    turbo: só liga à mão, sai no primeiro travamento e nunca vale no boot\n");
}

#endif

int main(void)
{
#ifdef HAS_BANDWIDTH
	bandwidth();
#endif
#ifdef HAS_TURBO
	turbo();
#endif
	printf("%d verificações, %d falhas\n", checks, failed);
	return !!failed;
}

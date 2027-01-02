// SPDX-License-Identifier: Apache-2.0
// Roda governor_adreno_tz.c inteiro contra um TrustZone de mentira: tabela, amostras vazias,
// contadores extremos, respostas fora do intervalo, recusas e suspensão.
#include "stubs.h"
#include "governor_adreno_tz.c"
#include "opps.h"

static unsigned long table[17];
static struct devfreq_dev_profile profile = { .freq_table = table, .polling_ms = 10 };
static struct devfreq_msm_adreno_tz_data data;
static struct devfreq gpu = { .profile = &profile, .data = &data };
static int failures;

static void check(bool ok, const char *what)
{
	printf("%s %s\n", ok ? "OK   " : "FALHA", what);
	failures += !ok;
}

static void load_bin(int bin)
{
	profile.max_state = 0;
	for (unsigned int i = 0; i < sizeof(opps) / sizeof(*opps); i++)
		if (opps[i].bins & (1U << bin))
			table[profile.max_state++] = opps[i].hz;
}

static void start(int bin)
{
	load_bin(bin);
	memset(&tz, 0, sizeof(tz));
	memset(&data, 0, sizeof(data));
	tz.r8q = true;
	gpu.governor_data = NULL;
	sample_error = 0;
	msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_START, NULL);
}

static int ask(unsigned long cur, unsigned long total, unsigned long busy, unsigned long *freq)
{
	sample = (struct devfreq_dev_status){ .total_time = total, .busy_time = busy, .current_frequency = cur };
	*freq = 0;
	return msm_adreno_tz.get_target_freq(&gpu, freq);
}

static bool in_table(unsigned long freq)
{
	return devfreq_get_freq_level(&gpu, freq) >= 0;
}

int main(void)
{
	bool order = true, inside = true, top = true;
	unsigned long f, big;
	int ret;

	for (int bin = 0; bin < 4; bin++) {
		start(bin);
		order &= tz.levels[0] == profile.max_state && tz.size == 11 * sizeof(u32);
		for (unsigned int i = 0; i < profile.max_state; i++)
			order &= tz.levels[i + 1] == table[profile.max_state - 1 - i];
	}
	check(order, "o TrustZone recebe a contagem e os degraus do maior para o menor, em dez vagas, nas quatro classes");

	load_bin(1);
	for (profile.max_state = 0; profile.max_state < 11; profile.max_state++)
		table[profile.max_state] = 300000000UL + profile.max_state * 10000000UL;
	gpu.governor_data = NULL;
	check(msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_START, NULL) == -EINVAL, "onze degraus são recusados antes de chegar ao TrustZone do r8q");
	profile.max_state = 10;
	check(!msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_START, NULL), "dez são aceitos");
	tz.init = -EIO;
	check(msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_START, NULL) == -EIO, "a recusa do TrustZone chega a quem chamou, que passa ao simple_ondemand");

	start(0);
	ret = ask(table[2], 0, 0, &f);
	check(!ret && f == table[2] && !tz.calls, "amostra vazia: mantém a frequência e não chama o TrustZone");
	ret = ask(table[2], 3000, 3000, &f);
	check(!ret && f == table[2] && !tz.calls, "menos de 5 ms: junta com a próxima");
	ret = ask(table[2], 3000, 1000, &f);
	check(!ret && tz.calls == 1 && tz.total == 6000 && tz.busy == 4000, "as duas amostras chegam somadas");
	ret = ask(table[3], 20000, 500, &f);
	check(!ret && f == table[0], "GPU parada há um intervalo: volta ao menor degrau");

	start(0);
	ret = ask(table[0], 60000, 60000, &f);
	check(!ret && f == table[profile.max_state - 1] && !tz.calls, "50 ms seguidos de trabalho: vai ao maior degrau sem perguntar");
	ret = ask(table[1], 10000, 4000000000UL, &f);
	check(!ret && in_table(f) && data.busy_time == 0, "tempo ocupado maior que o total é cortado");

	for (int bin = 0; bin < 4; bin++) {
		start(bin);
		for (tz.offset = -40; tz.offset <= 40; tz.offset++) {
			for (unsigned int i = 0; i < profile.max_state; i++) {
				ret = ask(table[i], 10000, 4000, &f);
				inside &= !ret && in_table(f);
				top &= f <= table[profile.max_state - 1] && f >= table[0];
			}
		}
	}
	check(inside && top, "resposta fora do intervalo nunca sai da tabela do chip");

	start(0);
	tz.update = -EIO;
	ret = ask(table[1], 10000, 4000, &f);
	check(ret == -EIO && !data.total_time && !data.busy_time, "erro na consulta: devolve o erro e recomeça a contagem");
	tz.update = 0;
	check(!ask(table[1], 10000, 4000, &f) && in_table(f), "e a consulta seguinte funciona");
	sample_error = -EBUSY;
	check(ask(table[1], 10000, 4000, &f) == -EBUSY, "erro na leitura dos contadores não vira frequência");
	sample_error = 0;
	check(ask(123456789, 10000, 4000, &f) == -EINVAL, "frequência atual fora da tabela é recusada");

	start(0);
	ask(table[1], 3000, 2000, &f);
	ret = msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_SUSPEND, NULL);
	check(!ret && !data.total_time && !data.busy_time, "a suspensão zera a contagem");
	msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_RESUME, NULL);
	ask(table[1], 6000, 2000, &f);
	check(tz.total == 6000 && tz.busy == 2000, "a volta não mistura amostras de antes");
	tz.reset = -EIO;
	check(msm_adreno_tz.event_handler(&gpu, DEVFREQ_GOV_SUSPEND, NULL) == -EIO, "recusa na suspensão é informada");

	// A conta do piso multiplica por 100. Em 64 bits ela só estoura com uma amostra deste tamanho.
	start(1);
	big = UINT64_MAX / 100 / table[profile.max_state - 1];
	printf("      a conta do piso estoura com %lu s seguidos de GPU ocupada; o governador lê a cada %u ms\n", big / 1000000, profile.polling_ms);
	check(big / 1000 > 1000 * profile.polling_ms, "a folga até o estouro é de mais de mil leituras");
	inside = true;
	for (unsigned long busy = 1000; busy < big; busy *= 3) {
		unsigned long floor = adreno_tz_min_freq(&gpu, table[profile.max_state - 1], busy, busy);

		inside &= floor == table[profile.max_state - 1];
	}
	check(inside, "até lá, GPU ocupada o tempo todo pede sempre o maior degrau");

	return failures ? 1 : 0;
}

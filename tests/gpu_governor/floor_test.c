// SPDX-License-Identifier: Apache-2.0
// Confere adreno_tz_min_freq() com os degraus do r8q e mostra quanto o piso custa em jogo.
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef uint64_t u64;
#define READ_ONCE(x) (x)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

struct devfreq_dev_profile {
	unsigned long *freq_table;
	unsigned int max_state;
};

struct devfreq {
	struct devfreq_dev_profile *profile;
};

static u64 div64_u64(u64 a, u64 b)
{
	return a / b;
}

#include "governor.h"
#include "opps.h"

static unsigned long table[ARRAY_SIZE(opps)];
static struct devfreq_dev_profile profile = { .freq_table = table };
static struct devfreq gpu = { .profile = &profile };
static int failures;

static void check(bool ok, const char *what)
{
	printf("%s %s\n", ok ? "OK   " : "FALHA", what);
	failures += !ok;
}

static void load_bin(int bin)
{
	profile.max_state = 0;
	for (unsigned int i = 0; i < ARRAY_SIZE(opps); i++)
		if (opps[i].bins & (1U << bin))
			table[profile.max_state++] = opps[i].hz;
}

// O menor degrau que deixa a carga em até o limite, ou o maior se nenhum deixa. A conta é
// em 128 bits, então um estouro de 64 bits na função do kernel aparece como diferença.
static bool lowest_that_fits(unsigned long got, unsigned long cur, u64 total, u64 busy)
{
	unsigned int i;

	for (i = 0; i < profile.max_state - 1; i++)
		if ((unsigned __int128)table[i] * total * busy_percent_max >= (unsigned __int128)cur * busy * 100)
			break;
	return got == table[i];
}

#define STEP_US 10
#define POLL_US 10000

// Frequência média, em MHz, e quadros perdidos de um jogo com o mesmo trabalho em todo quadro.
static double play(double cycles, int fps, double *missed)
{
	const int period = 1000000 / fps, seconds = 20;
	unsigned long cur = table[0];
	double left = 0, sum = 0;
	int busy = 0, late = 0, frames = 0;

	for (int t = 0; t < seconds * 1000000; t += STEP_US) {
		if (t / period != (t - STEP_US) / period || !t) {
			late += left > 0;
			frames++;
			left = cycles; // o quadro atrasado é descartado
		}
		if (left > 0) {
			left -= cur / 1e6 * STEP_US;
			busy += STEP_US;
		}
		sum += cur / 1e6;
		if ((t + STEP_US) % POLL_US == 0) {
			unsigned long floor = busy < 1000 ? table[0] : adreno_tz_min_freq(&gpu, cur, POLL_US, busy);

			cur = floor > table[0] ? floor : table[0];
			busy = 0;
		}
	}
	*missed = 100.0 * late / frames;
	return sum / (seconds * 1000000 / STEP_US);
}

int main(void)
{
	bool fits = true, listed = true, off = true;
	const unsigned int normal = busy_percent_max;

	for (int bin = 0; bin < 4; bin++) {
		load_bin(bin);
		for (unsigned int i = 0; i < profile.max_state; i++) {
			for (u64 total = 5000; total <= 60000000; total *= 7) {
				for (int percent = 1; percent <= 100; percent++) {
					u64 busy = total * percent / 100;
					unsigned long got = adreno_tz_min_freq(&gpu, table[i], total, busy);
					bool found = false;

					for (unsigned int k = 0; k < profile.max_state; k++)
						found |= table[k] == got;
					listed &= found;
					fits &= lowest_that_fits(got, table[i], total, busy);
				}
			}
		}
	}
	check(normal == 50, "o limite começa em 50%, como no fork");
	check(listed, "o piso é sempre um degrau que o chip desta classe tem");
	check(fits, "é o menor degrau que deixa a carga dentro do limite, ou o maior que existe");

	for (unsigned int i = 0; i < 3; i++) {
		busy_percent_max = (const unsigned int[]){ 0, 100, 4000000000U }[i];
		off &= adreno_tz_min_freq(&gpu, table[0], POLL_US, POLL_US) == 0;
	}
	check(off, "0, 100 e valores absurdos desligam o piso, sem divisão por zero");

	load_bin(0);
	printf("\nClasse 0: %lu a %lu MHz. Jogo com o mesmo trabalho em todo quadro:\n", table[0] / 1000000, table[profile.max_state - 1] / 1000000);
	printf("%-7s %-22s %-20s %s\n", "quadros", "carga no menor degrau", "relógio com o piso", "perdidos sem e com o piso");
	for (int fps = 60; fps <= 120; fps += 60) {
		for (int percent = 30; percent <= 90; percent += 10) {
			double cycles = table[0] / 1e6 * percent / 100 * (1000000 / fps), without, with, mhz;

			busy_percent_max = 100;
			play(cycles, fps, &without);
			busy_percent_max = normal;
			mhz = play(cycles, fps, &with);
			printf("%-7d %-22d %-20.0f %.0f%% e %.0f%%\n", fps, percent, mhz, without, with);
		}
	}
	return failures ? 1 : 0;
}

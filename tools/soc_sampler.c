// SPDX-License-Identifier: Apache-2.0
/*
 * Coletor de uma sessão longa no r8q. Quem chama é tools/bench_sustained.py.
 *
 * Lê só a lista abaixo, um nível de /sys/class/thermal e /sys/class/power_supply, e a saída do
 * dumpsys. Nunca percorre o debugfs. Muda só as opções da tabela "tunables", quando pedido com
 * --set, confere a escrita e devolve o valor anterior em qualquer saída, menos SIGKILL.
 *
 * Fica no aparelho, então o cabo pode sair. Escreve linhas na saída padrão, com o relógio
 * CLOCK_MONOTONIC em nanossegundos, o mesmo do SurfaceFlinger:
 *   C <nomes...>                colunas das amostras. gpu_real e gpu_on vêm do contador da GPU
 *   S <ns> <valores...>         amostra; "-" é leitura negada ou ausente
 *   F <pedido> <exibido>        quadro que chegou à tela
 *   G <de> <até>                quadros perdidos pela coleta neste intervalo
 *   L <camada>                  camada medida
 *   T <ns> <n>                  estado térmico do Android
 *   O <nome> <antes> <agora>    opção mudada
 *   A <ns> <motivo>             sessão interrompida
 *   R <us do coletor> <us dos filhos> <ticks do SurfaceFlinger> <us de duração>
 *   Z <ns>                      fim
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define NS 1000000000LL
#define CPU(n) "/sys/devices/system/cpu/cpufreq/policy" #n "/"
#define GPU "/sys/class/devfreq/3d00000.gpu/"
#define ROW(n) { "cpu" #n "_req", CPU(n) "scaling_cur_freq", NULL, 0, 1 }, \
	       { "cpu" #n "_hw", CPU(n) "cpuinfo_cur_freq", NULL, 0, 1 }, \
	       { "cpu" #n "_max", CPU(n) "scaling_max_freq", NULL, 0, 1 }

struct item {
	const char *name, *path;
	const char *key;	/* o número vem depois deste texto, em início de linha ou depois de espaço */
	int skip;		/* quantos números pular depois da chave */
	int every;		/* lê a cada tantas amostras */
	int fd;
	long long last;
	int valid;
};

static struct item items[128] = {
	ROW(0), ROW(4), ROW(7),
	{ "gpu_req", GPU "target_freq", NULL, 0, 1 },
	{ "gpu_cur", GPU "cur_freq", NULL, 0, 1 },
	{ "gpu_max", GPU "max_freq", NULL, 0, 1 },
	{ "gpu_load", GPU "gpu_load", NULL, 0, 1 },
	{ "psi_cpu_us", "/proc/pressure/cpu", "some avg10= avg60= avg300= total=", 0, 1 },
	{ "psi_mem_us", "/proc/pressure/memory", "full avg10= avg60= avg300= total=", 0, 1 },
	{ "psi_io_us", "/proc/pressure/io", "full avg10= avg60= avg300= total=", 0, 1 },
	{ "majfault", "/proc/vmstat", "pgmajfault", 0, 5 },
	{ "refault_file", "/proc/vmstat", "workingset_refault_file", 0, 5 },
	{ "refault_anon", "/proc/vmstat", "workingset_refault_anon", 0, 5 },
	{ "swap_in", "/proc/vmstat", "pswpin", 0, 5 },
	{ "swap_out", "/proc/vmstat", "pswpout", 0, 5 },
	{ "ddr_peak_kbps", "/sys/kernel/debug/interconnect/interconnect_summary", "ebi", 1, 5 },
	{ "l3_peak_kbps", "/sys/kernel/debug/interconnect/interconnect_summary", "epss_l3_slave", 1, 5 },
};
static int count, battery_temp = -1;

/* Os mesmos nomes de OPTIONS em tools/measure.py. Um teste compara as duas listas. */
static const struct { const char *name, *paths[3]; } tunables[] = {
	{ "cpu-rampup", { CPU(0) "schedutil/rampup_us", CPU(4) "schedutil/rampup_us", CPU(7) "schedutil/rampup_us" } },
	{ "cpu-shares", { "/dev/cpuctl/background/cpu.shares", "/dev/cpuctl/system-background/cpu.shares", "/dev/cpuctl/dex2oat/cpu.shares" } },
	{ "cpu-pelt", { "/proc/sys/kernel/sched_pelt_multiplier" } },
	{ "preempt", { "/sys/kernel/debug/sched/preempt" } },
	{ "sched-bore", { "/proc/sys/kernel/sched_bore" } },
	{ "gpu-load-limit", { "/sys/module/governor_adreno_tz/parameters/busy_percent_max" } },
	{ "gpu-bw-boost", { "/sys/module/msm/parameters/bw_boost" } },
	{ "gpu-turbo", { "/sys/bus/platform/devices/3d00000.gpu/turbo" } },
	{ "io-scheduler", { "/sys/block/sda/queue/scheduler" } },
};
static struct { char path[PATH_MAX], old[64]; } changed[32];
static int changes;

static const char *root = "", *package = "";
static volatile sig_atomic_t stop;

static void on_signal(int sig) { stop = sig; }

static long long now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * NS + t.tv_nsec;
}

static int slurp(const char *path, char *buf, size_t size)
{
	char full[PATH_MAX];
	int fd, n;

	snprintf(full, sizeof(full), "%s%s", root, path);
	fd = open(full, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -1;
	n = read(fd, buf, size - 1);
	close(fd);
	if (n < 0)
		return -1;
	while (n && (buf[n - 1] == '\n' || buf[n - 1] == ' '))
		n--;
	buf[n] = 0;
	return n;
}

/* Sem shell no meio: o nome da camada tem colchetes, espaços e cerquilha. */
static int capture(char *const argv[], char *buf, size_t size)
{
	int pipes[2], status, n;
	size_t used = 0;
	pid_t pid;

	if (pipe(pipes))
		return -1;
	pid = fork();
	if (!pid) {
		int null = open("/dev/null", O_RDWR);

		dup2(null, 0);
		dup2(pipes[1], 1);
		dup2(null, 2);
		close(pipes[0]);
		close(pipes[1]);
		execvp(argv[0], argv);
		_exit(127);
	}
	close(pipes[1]);
	while (pid > 0 && used < size - 1 && ((n = read(pipes[0], buf + used, size - 1 - used)) > 0 || (n < 0 && errno == EINTR)))
		used += n > 0 ? n : 0;
	buf[used] = 0;
	close(pipes[0]);
	if (pid < 0 || waitpid(pid, &status, 0) < 0 || !WIFEXITED(status) || WEXITSTATUS(status))
		return -1;
	return used;
}

/* Acha a chave no texto e devolve o número certo depois dela. */
static int parse(const char *text, const struct item *it, long long *value)
{
	const char *p = text;
	char *end;
	int skip = it->skip;

	if (it->key && strstr(it->key, "avg10=")) {	/* PSI: a linha some ou full, e o campo total */
		char word[8];

		snprintf(word, sizeof(word), "%.4s ", it->key);
		p = strstr(text, word);
		p = p ? strstr(p, "total=") : NULL;
		if (!p)
			return 0;
		p += 6;
	} else if (it->key) {
		size_t len = strlen(it->key);

		while ((p = strstr(p, it->key)) && ((p != text && p[-1] != '\n') || p[len] != ' '))
			p += len;
		if (!p)
			return 0;
		p += len;
	}
	do {
		*value = strtoll(p, &end, 10);
		if (end == p)
			return 0;
		p = end;
	} while (skip--);
	return 1;
}

/* ----------------------------------------------------- relógio real da GPU */

/*
 * O cur_freq repete o pedido do kernel, porque quem programa o PLL é o firmware da GMU. O contador
 * PERF_CP_ALWAYS_COUNT anda um a cada ciclo da GPU, e o kernel 7.4 o entrega em fluxo junto com um
 * relógio fixo de 19,2 MHz (DRM_MSM_PERFCNTR_CONFIG, em include/uapi/drm/msm_drm.h). A divisão dos
 * dois é a frequência que saiu de fato. Com a GPU desligada o fluxo para, e volta com seq 0.
 */
#define GPU_XO 19200000ULL
#define GPU_PERIOD_NS 50000000ULL
struct perfcntr_group { char name[16]; uint32_t nr, pad; uint64_t countables; };
struct perfcntr_config { uint32_t flags, nr_groups; uint64_t groups, period; uint32_t bufsz_shift, group_stride; };
struct perfcntr_sample { uint64_t stamp; uint32_t seq, zero; uint64_t cycles; };
#define PERFCNTR_STREAM 1
#define PERFCNTR_CONFIG _IOW('d', 0x40 + 0x0e, struct perfcntr_config)
static int gpu_fd = -1;

static void gpu_open(void)
{
	static const uint32_t always_count = 0;
	struct perfcntr_group group = { .name = "CP", .nr = 1, .countables = (uintptr_t)&always_count };
	struct perfcntr_config config = { .flags = PERFCNTR_STREAM, .nr_groups = 1, .groups = (uintptr_t)&group,
					  .period = GPU_PERIOD_NS, .bufsz_shift = 16, .group_stride = sizeof(group) };
	char full[PATH_MAX];
	int card;

	if (*root) {	/* no teste, um arquivo com o mesmo formato */
		snprintf(full, sizeof(full), "%s/gpu-stream", root);
		gpu_fd = open(full, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
		return;
	}
	card = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
	if (card >= 0)
		gpu_fd = ioctl(card, PERFCNTR_CONFIG, &config);
	if (gpu_fd >= 0)
		fcntl(gpu_fd, F_SETFL, O_NONBLOCK);
}

/* Média desde a última amostra, só com a GPU ligada, e a parte do tempo em que ela esteve ligada. */
static void gpu_sample(long long t)
{
	static struct perfcntr_sample hold, last;
	static size_t held;
	static long long before;
	uint64_t cycles = 0, ticks = 0;
	ssize_t n;

	while (gpu_fd >= 0 && (n = read(gpu_fd, (char *)&hold + held, sizeof(hold) - held)) > 0) {
		held += n;
		if (held < sizeof(hold))
			continue;
		held = 0;
		if (hold.seq && hold.seq == last.seq + 1 && hold.stamp > last.stamp && hold.cycles >= last.cycles) {
			cycles += hold.cycles - last.cycles;
			ticks += hold.stamp - last.stamp;
		}
		last = hold;
	}
	if (ticks)
		printf(" %llu", (unsigned long long)(cycles * GPU_XO / ticks));
	else
		printf(" -");
	if (gpu_fd >= 0 && before) {
		uint64_t share = ticks * 100 / ((t - before) * GPU_XO / NS + 1);

		printf(" %llu", (unsigned long long)(share > 100 ? 100 : share));
	} else {
		printf(" -");
	}
	before = t;
}

static void sample(int tick)
{
	static char buf[1 << 17];
	static int from = -1;
	int i, n = -1;

	long long t = now();

	printf("S %lld", t);
	for (i = 0; i < count; i++) {
		struct item *it = &items[i];

		if (tick % it->every == 0) {
			/* Colunas vizinhas do mesmo arquivo dividem a leitura. */
			if (from < 0 || strcmp(items[from].path, it->path)) {
				ssize_t got = 0;

				for (n = 0; it->fd >= 0 && n < (int)sizeof(buf) - 1; n += got) {
					got = pread(it->fd, buf + n, sizeof(buf) - 1 - n, n);
					if (got <= 0)
						break;
				}
				if (it->fd < 0 || got < 0)
					n = -1;
				buf[n > 0 ? n : 0] = 0;
				from = i;
			}
			it->valid = n > 0 && parse(buf, it, &it->last);
		}
		if (it->valid)
			printf(" %lld", it->last);
		else
			printf(" -");
	}
	from = -1;
	gpu_sample(t);
	putchar('\n');
}

static void add(const char *name, const char *path)
{
	if (count < (int)(sizeof(items) / sizeof(*items)))
		items[count++] = (struct item){ .name = strdup(name), .path = strdup(path), .every = 1 };
}

/* Um nível de uma classe do sysfs: cada entrada diz o próprio nome em "type". */
static void add_class(const char *dir, const char *prefix, const char *leaf, const char *tag)
{
	struct dirent **list = NULL;
	char full[PATH_MAX], path[PATH_MAX], type[64], name[80];
	int i, n;

	snprintf(full, sizeof(full), "%s%s", root, dir);
	n = scandir(full, &list, NULL, versionsort);
	for (i = 0; i < n; i++) {
		if (!strncmp(list[i]->d_name, prefix, strlen(prefix))) {
			snprintf(path, sizeof(path), "%s/%s/type", dir, list[i]->d_name);
			if (slurp(path, type, sizeof(type)) > 0) {
				char *c;

				for (c = type; *c; c++)
					if (*c == ' ')
						*c = '_';
				snprintf(name, sizeof(name), "%s%s", tag, type);
				snprintf(path, sizeof(path), "%s/%s/%s", dir, list[i]->d_name, leaf);
				add(name, path);
			}
		}
		free(list[i]);
	}
	free(list);
}

static void add_battery(void)
{
	static const char *const want[][2] = { { "batt_dc", "temp" }, { "batt_ua", "current_now" }, { "batt_uv", "voltage_now" }, { "batt_pct", "capacity" } };
	const char *dir = "/sys/class/power_supply";
	char full[PATH_MAX], path[PATH_MAX], type[64], scope[64];
	struct dirent *d;
	unsigned int i;
	DIR *open_dir;

	snprintf(full, sizeof(full), "%s%s", root, dir);
	open_dir = opendir(full);
	while (open_dir && battery_temp < 0 && (d = readdir(open_dir))) {
		snprintf(path, sizeof(path), "%s/%.200s/type", dir, d->d_name);
		if (d->d_name[0] == '.' || slurp(path, type, sizeof(type)) <= 0 || strcmp(type, "Battery"))
			continue;
		snprintf(path, sizeof(path), "%s/%.200s/scope", dir, d->d_name);	/* a bateria de um fone também aparece aqui */
		if (slurp(path, scope, sizeof(scope)) > 0 && !strcmp(scope, "Device"))
			continue;
		battery_temp = count;
		for (i = 0; i < sizeof(want) / sizeof(*want); i++) {
			snprintf(path, sizeof(path), "%s/%.200s/%s", dir, d->d_name, want[i][1]);
			add(want[i][0], path);
		}
	}
	if (open_dir)
		closedir(open_dir);
}

static void open_items(void)
{
	char full[PATH_MAX];
	int i, j;

	for (i = 0; i < count; i++) {
		for (j = 0; j < i && strcmp(items[i].path, items[j].path); j++)
			;
		snprintf(full, sizeof(full), "%s%s", root, items[i].path);
		items[i].fd = j < i ? items[j].fd : open(full, O_RDONLY | O_CLOEXEC);
	}
}

/* ------------------------------------------------------------------- opções */

static int write_text(const char *path, const char *text)
{
	char full[PATH_MAX];
	int fd, ok;

	snprintf(full, sizeof(full), "%s%s", root, path);
	fd = open(full, O_WRONLY | O_TRUNC | O_CLOEXEC);
	ok = fd >= 0 && write(fd, text, strlen(text)) == (ssize_t)strlen(text);
	if (fd >= 0)
		close(fd);
	return ok ? 0 : -1;
}

/* Alguns listam todas as escolhas e marcam a atual: "none [mq-deadline] kyber" ou "(full) lazy". */
static int read_option(const char *path, char *value, size_t size)
{
	char text[256], *a, *b;

	if (slurp(path, text, sizeof(text)) < 0)
		return -1;
	a = strpbrk(text, "[(");
	b = a ? strchr(a, *a == '[' ? ']' : ')') : NULL;
	if (b) {
		*b = 0;
		a++;
	} else {
		a = text;
	}
	if (strlen(a) >= size)
		return -1;
	strcpy(value, a);
	return 0;
}

static int same(const char *a, const char *b)
{
	/* O kernel mostra Y e N para o que recebeu como 1 e 0. */
	return !strcmp(a, b) || (!strcmp(a, "Y") && !strcmp(b, "1")) || (!strcmp(a, "N") && !strcmp(b, "0"));
}

static void restore(void)
{
	char value[64];

	while (changes) {
		changes--;
		if (write_text(changed[changes].path, changed[changes].old) || read_option(changed[changes].path, value, sizeof(value)) ||
		    !same(value, changed[changes].old))
			printf("O %s NÃO-RESTAURADO %s\n", changed[changes].path, changed[changes].old);
	}
}

static int set_option(char *arg)
{
	char *value = strchr(arg, '='), check[64];
	unsigned int i, j;

	if (!value)
		return -1;
	*value++ = 0;
	for (i = 0; i < sizeof(tunables) / sizeof(*tunables) && strcmp(tunables[i].name, arg); i++)
		;
	if (i == sizeof(tunables) / sizeof(*tunables) || strspn(value, "abcdefghijklmnopqrstuvwxyz0123456789-") != strlen(value) || !*value)
		return -1;
	for (j = 0; j < 3 && tunables[i].paths[j]; j++) {
		const char *path = tunables[i].paths[j];

		if (read_option(path, changed[changes].old, sizeof(changed[changes].old)))
			return -1;
		strcpy(changed[changes].path, path);
		changes++;
		if (write_text(path, value) || read_option(path, check, sizeof(check)) || !same(check, value))
			return -1;
		printf("O %s %s %s\n", arg, changed[changes - 1].old, check);
	}
	return 0;
}

/* ------------------------------------------------------------------- quadros */

static char layer[512];
static long long last_shown;

static void find_layer(void)
{
	static char buf[1 << 18];
	char *const argv[] = { "dumpsys", "SurfaceFlinger", "--list", NULL };
	char *line, *save = NULL, best[sizeof(layer)] = "";
	int score = 0;

	if (capture(argv, buf, sizeof(buf)) < 0)
		return;
	for (line = strtok_r(buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
		int s = !strstr(line, package) ? 0 : !strncmp(line, "SurfaceView[", 12) && strstr(line, "(BLAST)") ? 3 : strchr(line, '#') && !strchr(line, ' ') ? 2 : 0;

		if (s >= score && s && strlen(line) < sizeof(best)) {	/* no empate, a mais nova */
			score = s;
			strcpy(best, line);
		}
	}
	if (*best && strcmp(best, layer)) {
		strcpy(layer, best);
		printf("L %s\n", layer);
		last_shown = 0;
	}
}

static int poll_frames(void)
{
	static char buf[1 << 15];
	char *const argv[] = { "dumpsys", "SurfaceFlinger", "--latency", layer, NULL };
	long long wanted, shown, first = 0, edge = last_shown;
	char *line, *save = NULL;
	int fresh = 0;

	if (!*layer || capture(argv, buf, sizeof(buf)) < 0)
		return 0;
	for (line = strtok_r(buf, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
		if (sscanf(line, "%lld %lld", &wanted, &shown) != 2 || shown <= 0 || shown == INT64_MAX)
			continue;
		if (!first) {
			first = shown;
			/* A lista guarda 127. Sem um quadro já visto nela, alguns passaram sem registro. */
			if (edge && first > edge)
				printf("G %lld %lld\n", edge, first);
		}
		if (shown > last_shown) {
			printf("F %lld %lld\n", wanted, shown);
			last_shown = shown;
			fresh++;
		}
	}
	return fresh;
}

static int thermal_status(void)
{
	static char buf[1 << 16];
	char *const argv[] = { "dumpsys", "thermalservice", NULL }, *p;
	int status = -1;

	if (capture(argv, buf, sizeof(buf)) >= 0 && (p = strstr(buf, "Thermal Status: ")))
		status = atoi(p + 16);
	if (status >= 0)
		printf("T %lld %d\n", now(), status);
	return status;
}

static long sf_ticks(void)
{
	struct dirent *d;
	char path[300], text[512];
	long ticks = -1;
	DIR *dir;

	snprintf(path, sizeof(path), "%s/proc", root);
	dir = opendir(path);
	while (dir && ticks < 0 && (d = readdir(dir))) {
		long user, sys;
		char *p;

		if (d->d_name[0] < '0' || d->d_name[0] > '9')
			continue;
		snprintf(path, sizeof(path), "/proc/%.20s/stat", d->d_name);
		if (slurp(path, text, sizeof(text)) <= 0 || !strstr(text, "(surfaceflinger)"))
			continue;
		p = strrchr(text, ')');
		if (p && sscanf(p + 1, " %*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %ld %ld", &user, &sys) == 2)
			ticks = user + sys;
	}
	if (dir)
		closedir(dir);
	return ticks;
}

/* -------------------------------------------------------------------- limites */

/* Devolve o motivo para parar, ou NULL. Três leituras seguidas, para um valor solto não contar. */
static const char *unsafe(int battery_max, int soc_max)
{
	static int hot, blind;
	static char why[128];
	int i, over = 0, zones = 0;

	for (i = 0; i < count; i++) {
		if (strncmp(items[i].name, "tz_cpu", 6) && strncmp(items[i].name, "tz_gpu", 6))
			continue;
		zones += items[i].valid;
		if (items[i].valid && items[i].last >= soc_max) {
			over = 1;
			snprintf(why, sizeof(why), "%s em %.1f °C, limite %.1f", items[i].name, items[i].last / 1000.0, soc_max / 1000.0);
		}
	}
	if (battery_temp >= 0 && items[battery_temp].valid && items[battery_temp].last >= battery_max) {
		over = 1;
		snprintf(why, sizeof(why), "bateria em %.1f °C, limite %.1f", items[battery_temp].last / 10.0, battery_max / 10.0);
	}
	hot = over ? hot + 1 : 0;
	if (hot >= 3)
		return why;
	blind = !zones || battery_temp < 0 || !items[battery_temp].valid ? blind + 1 : 0;
	return blind >= 5 ? "sem leitura de temperatura da bateria ou do chip" : NULL;
}

int main(int argc, char **argv)
{
	long long begin, next, next_frames, next_status, end;
	int seconds = 0, interval = 1000, frames_ms = 500, battery_max = 450, soc_max = 105000, i, tick = 0, silent = 0, status = 0;
	const char *why = NULL;
	struct rusage self, kids;
	long ticks;

	setvbuf(stdout, NULL, _IOFBF, 1 << 16);
	for (i = 1; i < argc - 1; i += 2) {
		if (!strcmp(argv[i], "--root"))
			root = argv[i + 1];
		else if (!strcmp(argv[i], "--seconds"))
			seconds = atoi(argv[i + 1]);
		else if (!strcmp(argv[i], "--interval"))
			interval = atoi(argv[i + 1]);
		else if (!strcmp(argv[i], "--package"))
			package = argv[i + 1];
		else if (!strcmp(argv[i], "--frames-ms"))
			frames_ms = atoi(argv[i + 1]);
		else if (!strcmp(argv[i], "--battery-max"))
			battery_max = atoi(argv[i + 1]);
		else if (!strcmp(argv[i], "--soc-max"))
			soc_max = atoi(argv[i + 1]);
		else if (strcmp(argv[i], "--set"))
			break;
	}
	if (i < argc || seconds <= 0 || interval < 100 || frames_ms < 100 || battery_max > 500 || soc_max > 108000) {
		fprintf(stderr, "uso: soc_sampler --seconds N [--interval MS] [--package NOME] [--frames-ms MS] [--set OPÇÃO=VALOR]...\n"
				"     [--battery-max DÉCIMOS_DE_GRAU, até 500] [--soc-max MILIGRAUS, até 108000]\n");
		return 2;
	}
	signal(SIGINT, on_signal);
	signal(SIGTERM, on_signal);
	signal(SIGHUP, on_signal);
	signal(SIGPIPE, SIG_IGN);
	atexit(restore);

	while (items[count].name)
		count++;
	add_battery();
	add_class("/sys/class/thermal", "thermal_zone", "temp", "tz_");
	add_class("/sys/class/thermal", "cooling_device", "cur_state", "cool_");
	open_items();
	gpu_open();
	for (i = 1; i < argc - 1; i += 2) {
		if (!strcmp(argv[i], "--set") && set_option(argv[i + 1])) {
			printf("A %lld opção %s recusada\nZ %lld\n", now(), argv[i + 1], now());
			return 4;
		}
	}
	printf("C");
	for (i = 0; i < count; i++)
		printf(" %s", items[i].name);
	printf(" gpu_real gpu_on\n");

	ticks = sf_ticks();
	begin = next = next_frames = next_status = now();
	end = begin + seconds * NS;
	while (!stop && !why && now() < end) {
		long long t = now(), wake;

		if (t >= next) {
			sample(tick++);
			why = unsafe(battery_max, soc_max);
			next += interval * 1000000LL;
			next = next > t ? next : t + interval * 1000000LL;	/* o aparelho dormiu */
			if (tick % 5 == 0)
				fflush(stdout);
		}
		if (*package && t >= next_frames) {
			if (!*layer || silent >= 6)
				find_layer();
			silent = poll_frames() ? 0 : silent + 1;
			next_frames = t + frames_ms * 1000000LL;
		}
		if (t >= next_status) {
			status = thermal_status();
			if (status >= 4)
				why = "o Android declarou estado térmico crítico";
			next_status = t + 10 * NS;
		}
		wake = next < next_status ? next : next_status;
		if (*package && next_frames < wake)
			wake = next_frames;
		wake = wake < end ? wake : end;
		t = now();
		if (wake > t) {
			struct timespec pause = { (wake - t) / NS, (wake - t) % NS };

			nanosleep(&pause, NULL);
		}
	}
	if (*package)
		poll_frames();	/* os quadros desde a última leitura */
	if (stop)
		why = "coleta interrompida";
	if (why) {
		printf("A %lld %s\n", now(), why);
		if (*package) {
			char *const kill_app[] = { "am", "force-stop", (char *)package, NULL };
			char out[64];

			capture(kill_app, out, sizeof(out));
		}
	}
	getrusage(RUSAGE_SELF, &self);
	getrusage(RUSAGE_CHILDREN, &kids);
	printf("R %lld %lld %ld %lld\n",
	       (long long)(self.ru_utime.tv_sec + self.ru_stime.tv_sec) * 1000000 + self.ru_utime.tv_usec + self.ru_stime.tv_usec,
	       (long long)(kids.ru_utime.tv_sec + kids.ru_stime.tv_sec) * 1000000 + kids.ru_utime.tv_usec + kids.ru_stime.tv_usec,
	       ticks < 0 ? -1 : sf_ticks() - ticks, (now() - begin) / 1000);
	restore();
	printf("Z %lld\n", now());
	return why ? 3 : 0;
}
